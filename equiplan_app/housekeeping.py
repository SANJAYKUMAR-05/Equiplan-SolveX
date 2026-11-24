"""Small, explicitly confirmed housekeeping operations for synthetic demo data."""
import csv
import io
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, insert, update
from equiplan_v1.domain import Identifier, Student
from . import db as d
from .service import require, fail
from .planning_window import planning_window


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InstitutionCSV(Strict):
    csv_text: str = Field(min_length=1, max_length=50000)
    confirmation: str = ""


class StaffChange(Strict):
    role: Literal["office", "admin"]
    active: bool = Field(strict=True)
    expected_role: Literal["office", "admin"]
    expected_active: bool = Field(strict=True)


class CleanupRequest(Strict):
    expected_dataset_revision: int = Field(ge=1, strict=True)
    expected_cutoff: str
    confirmation: Literal["REMOVE_OLD_EXCEPTIONS"]


def institution_rows(c, value):
    try:
        reader = csv.DictReader(io.StringIO(value.lstrip("\ufeff")), strict=True)
        if reader.fieldnames != ["id", "name"]:
            fail(422, "CSV must have exactly the headers id,name")
        rows = list(reader)
    except csv.Error:
        fail(422, "Invalid CSV quoting")
    if not 1 <= len(rows) <= 100:
        fail(422, "Supply 1 to 100 institution rows")
    existing = {r["id"] for r in d.many(c, select(d.institutions.c.id))}
    valid, errors, seen = [], [], set()
    for i, raw in enumerate(rows, 2):
        ident = (raw.get("id") or "").strip()
        name = (raw.get("name") or "").strip()
        reason = []
        if None in raw or any(v is None for v in raw.values()):
            reason.append("Expected exactly two columns")
        if not ident.startswith("demo-") or len(ident) > 64 or not all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in ident):
            reason.append("Use a fictional ID beginning demo- (letters, digits, hyphen or underscore)")
        if not name.startswith("Demo ") or len(name) > 160:
            reason.append("Use a fictional institution name beginning Demo")
        if ident in existing or ident in seen:
            reason.append("Duplicate institution ID")
        seen.add(ident)
        if reason:
            errors.append({"row": i, "id": ident, "errors": reason})
        else:
            valid.append({"id": ident, "name": name, "active": True})
    return valid, errors


def cleanup_preview(c):
    state = d.one(c, d.control, d.control.c.id == 1)
    window = planning_window(state["week_start"])
    cutoff = window["window_start_day"]
    changes = []
    for row in d.many(c, select(d.students)):
        profile = Student.model_validate(row["profile"])
        keep = tuple(x for x in profile.exceptions if x.day >= cutoff)
        removed = len(profile.exceptions) - len(keep)
        if removed:
            changes.append((row, profile.model_copy(update={"exceptions": keep}), removed))
    return {
        "cutoff": window["planning_week_start"],
        "dataset_revision": state["dataset_revision"],
        "students_affected": len(changes),
        "exceptions_to_remove": sum(x[2] for x in changes),
    }, changes


def register(app, engine, Actor, demo):
    def allowed(c, a):
        require(c, a, ("admin",))
        if not demo:
            fail(403, "Synthetic housekeeping is available only in local demo mode")

    @app.post("/api/v1/admin/institutions/preview")
    def preview_institutions(body: InstitutionCSV, a: Actor):
        with engine.connect() as c:
            allowed(c, a)
            valid, errors = institution_rows(c, body.csv_text)
            return {"valid": len(valid), "rejected": len(errors), "errors": errors}

    @app.post("/api/v1/admin/institutions/import")
    def import_institutions(body: InstitutionCSV, a: Actor):
        with d.write(engine) as c:
            allowed(c, a)
            if body.confirmation != "IMPORT_SYNTHETIC":
                fail(400, "Explicit import confirmation required")
            valid, errors = institution_rows(c, body.csv_text)
            if errors:
                fail(422, "Invalid batch; preview and correct before import")
            c.execute(insert(d.institutions), valid)
            d.bump(c)
            d.log(c, a["id"], "institutions_imported", str(len(valid)), synthetic=True)
            return {"imported": len(valid)}

    @app.get("/api/v1/admin/staff")
    def list_staff(a: Actor):
        with engine.connect() as c:
            allowed(c, a)
            rows = d.many(c, select(d.users).where(d.users.c.role.in_(("office", "admin"))).order_by(d.users.c.id))
            return [{"id": row["id"], "name": row["name"], "role": row["role"], "active": row["active"],
                     "editable": row["id"].startswith("demo-") and row["id"] != a["id"] and not row["external_subject"]} for row in rows]

    @app.patch("/api/v1/admin/staff/{account}")
    def change_staff(account: Identifier, body: StaffChange, a: Actor):
        with d.write(engine) as c:
            allowed(c, a)
            row = d.one(c, d.users, d.users.c.id == account)
            if not row:
                fail(404, "Account not found")
            if account == a["id"] or not account.startswith("demo-") or row["external_subject"] or row["role"] not in ("office", "admin"):
                fail(409, "Only unbound synthetic staff accounts other than your own may be changed")
            if row["role"] != body.expected_role or row["active"] != body.expected_active:
                fail(409, "Account changed; reload before saving")
            c.execute(update(d.users).where(d.users.c.id == account).values(role=body.role, active=body.active))
            d.log(c, a["id"], "demo_staff_updated", account, previous_role=row["role"], role=body.role, active=body.active)
            return {"id": account, "role": body.role, "active": body.active}

    @app.get("/api/v1/admin/cleanup/preview")
    def preview_cleanup(a: Actor):
        with engine.connect() as c:
            allowed(c, a)
            result, _ = cleanup_preview(c)
            return result

    @app.post("/api/v1/admin/cleanup")
    def cleanup(body: CleanupRequest, a: Actor):
        with d.write(engine) as c:
            allowed(c, a)
            result, changes = cleanup_preview(c)
            if result["dataset_revision"] != body.expected_dataset_revision or result["cutoff"] != body.expected_cutoff:
                fail(409, "Data or planning week changed; refresh cleanup preview")
            for row, profile, _ in changes:
                c.execute(update(d.students).where(d.students.c.id == row["id"]).values(profile=profile.model_dump(mode="json"), revision=row["revision"] + 1))
            if changes:
                d.bump(c)
                d.log(c, a["id"], "old_availability_exceptions_removed", result["cutoff"], students=result["students_affected"], exceptions=result["exceptions_to_remove"])
            return {"removed": result["exceptions_to_remove"], "students_affected": result["students_affected"], "cutoff": result["cutoff"]}
