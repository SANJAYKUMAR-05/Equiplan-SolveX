"""Weekend availability coverage and synthetic in-app reminder workflow.

Recurring weekly records and date-specific exceptions both count as student
responses. A blank window is an explicit UNAVAILABLE response, not UNKNOWN.
No external SMS, email or WhatsApp messages are sent.
"""
from datetime import date, timedelta
from typing import Annotated
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (Column, ForeignKey, Integer, String, Table, UniqueConstraint,
                        select, insert)
from equiplan_v1.domain import Identifier, Student
from . import db as d
from .service import require, fail, uid
from .planning_window import planning_window


availability_nudges = Table(
    "availability_nudges", d.M,
    Column("id", String(64), primary_key=True),
    Column("student_id", String(64), ForeignKey("students.id"), nullable=False),
    Column("week_start", String(10), nullable=False),
    Column("requested_by", String(64), ForeignKey("users.id"), nullable=False),
    Column("delivery", String(16), nullable=False),
    Column("state", String(24), nullable=False),
    Column("created_at", String(40), nullable=False),
    UniqueConstraint("student_id", "week_start", "delivery"),
)


class ReminderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    week_offset: int = Field(ge=0, le=3, strict=True)
    institution: Identifier | None = None
    expected_dataset_revision: int = Field(ge=1, strict=True)
    expected_week_start: date


def weekend_status(student: Student, week_offset: int, base_offset: int = 0):
    """Return missing Saturday/Sunday days. Date exceptions override recurring data."""
    exceptions = {x.day for x in student.exceptions}
    weekly = {x.weekday for x in student.weekly}
    missing = []
    for weekday in (5, 6):
        day_index = base_offset + week_offset * 7 + weekday
        if day_index not in exceptions and weekday not in weekly:
            missing.append("Saturday" if weekday == 5 else "Sunday")
    return missing


def roster(conn, institution=None):
    query = (select(d.students.c.id, d.students.c.institution_id,
                    d.students.c.profile, d.users.c.name)
             .select_from(d.students.join(d.users).join(d.institutions))
             .where(d.users.c.active == True, d.institutions.c.active == True))
    if institution:
        query = query.where(d.students.c.institution_id == institution)
    return d.many(conn, query.order_by(d.students.c.id))


def week_start(conn, offset):
    state = d.one(conn, d.control, d.control.c.id == 1)
    window = planning_window(state["week_start"])
    return ((date.fromisoformat(window["planning_week_start"]) + timedelta(days=7 * offset)).isoformat(),
            state["dataset_revision"], window["window_start_day"])


def coverage(conn, offset, institution):
    start, revision, base_offset = week_start(conn, offset)
    people = roster(conn, institution)
    nudged = {r["student_id"] for r in d.many(
        conn, select(availability_nudges.c.student_id).where(
            availability_nudges.c.week_start == start,
            availability_nudges.c.delivery == "IN_APP"))}
    counts = {"complete": 0, "partial": 0, "missing": 0}
    cohorts = {}
    needs = []
    for row in people:
        student = Student.model_validate(row["profile"])
        missed = weekend_status(student, offset, base_offset)
        label = "complete" if not missed else "missing" if len(missed) == 2 else "partial"
        counts[label] += 1
        cohort = cohorts.setdefault(row["institution_id"], {"total": 0, "complete": 0, "partial": 0, "missing": 0})
        cohort["total"] += 1
        cohort[label] += 1
        if missed:
            needs.append({"id": row["id"], "institution": row["institution_id"],
                          "name": row["name"], "missing_days": missed,
                          "already_queued": row["id"] in nudged})
    return {
        "week_start": start, "week_offset": offset, "dataset_revision": revision,
        "institution": institution, "total": len(people), **counts,
        "needs_response": len(needs), "already_queued": sum(x["already_queued"] for x in needs),
        "pending_queue": sum(not x["already_queued"] for x in needs),
        "institutions": cohorts, "students_needing_response": needs,
        "delivery_mode": "IN_APP_ONLY",
    }


def register(app, engine, Actor):
    @app.get("/api/v1/office/availability/completeness")
    def completeness(a: Actor, week_offset: int = 0, institution: Identifier | None = None):
        if not 0 <= week_offset <= 3:
            fail(422, "week_offset must be between 0 and 3")
        with engine.connect() as conn:
            require(conn, a, ("office", "admin"))
            if institution and not d.one(conn, d.institutions, d.institutions.c.id == institution):
                fail(404, "Institution not found")
            return coverage(conn, week_offset, institution)

    @app.post("/api/v1/office/availability/nudges")
    def queue_nudges(body: ReminderRequest, a: Actor):
        with d.write(engine) as conn:
            require(conn, a, ("office", "admin"))
            if body.institution and not d.one(conn, d.institutions, d.institutions.c.id == body.institution):
                fail(404, "Institution not found")
            status = coverage(conn, body.week_offset, body.institution)
            if status["dataset_revision"] != body.expected_dataset_revision or status["week_start"] != body.expected_week_start.isoformat():
                fail(409, "Planning week or availability changed; refresh reminder preview before queuing")
            targets = [x for x in status["students_needing_response"] if not x["already_queued"]]
            for target in targets:
                conn.execute(insert(availability_nudges).values(
                    id=uid(), student_id=target["id"], week_start=status["week_start"],
                    requested_by=a["id"], delivery="IN_APP",
                    state="QUEUED_LOCAL", created_at=d.now()))
            d.log(conn, a["id"], "availability_nudges_queued", status["week_start"],
                  count=len(targets), institution=body.institution, delivery="IN_APP_ONLY")
            return {"week_start": status["week_start"], "queued": len(targets),
                    "already_queued": status["already_queued"],
                    "external_messages_sent": 0, "delivery_mode": "IN_APP_ONLY"}

    @app.get("/api/v1/student/availability/nudges")
    def own_nudges(a: Actor):
        with engine.connect() as conn:
            require(conn, a, ("student",))
            row = d.one(conn, d.students, d.students.c.id == a["id"])
            if row is None:
                fail(404, "Student profile missing")
            student = Student.model_validate(row["profile"])
            state = d.one(conn, d.control, d.control.c.id == 1)
            start = date.fromisoformat(state["week_start"])
            entries = d.many(conn, select(availability_nudges).where(
                availability_nudges.c.student_id == a["id"]).order_by(availability_nudges.c.created_at.desc()))
            result = []
            for entry in entries:
                days = (date.fromisoformat(entry["week_start"]) - start).days
                window = planning_window(state["week_start"])
                if days < window["window_start_day"] or days % 7 or days >= window["window_end_day"]:
                    continue
                missing = weekend_status(student, days // 7)
                result.append({"id": entry["id"], "week_start": entry["week_start"],
                               "missing_days": missing, "resolved": not bool(missing),
                               "delivery": "IN_APP", "created_at": entry["created_at"]})
            return result
