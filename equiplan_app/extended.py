"""Additional database-backed workflows for the MH26-03 synthetic demonstration.

No actual Maatram personal data is accepted by the import endpoint.
"""
from collections import Counter
from datetime import date,timedelta
from typing import Annotated
from fastapi import Depends, Query
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select,insert,update,func
from equiplan_v1.domain import Student,Identifier,covers
from . import db as d
from .service import require,fail
from .planning_window import planning_window

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid")
class TravelPreference(Strict):
    expected_revision:int=Field(ge=1,strict=True)
    city:Identifier
    travel_limit_minutes:int=Field(ge=0,le=720,strict=True)
class DemoStudent(Strict):
    id:Identifier
    name:str=Field(min_length=3,max_length=120)
    institution_id:Identifier
    city:Identifier
    year:int=Field(ge=1,le=10,strict=True)
    groups:list[Identifier]=Field(default_factory=list,max_length=32)
class StudentBatch(Strict):
    rows:list[DemoStudent]=Field(min_length=1,max_length=250)
    confirmation: str = ""
class DemoStaff(Strict):
    id:Identifier
    name:str=Field(min_length=2,max_length=120)
    role:str=Field(pattern="^(office|admin)$")
class HeatmapQuery(Strict):
    institution:Identifier|None=None

def register(app,engine,Actor):
    @app.get("/api/v1/student/profile")
    def own_profile(a:Actor):
        with engine.connect() as c:
            require(c,a,("student",))
            row=d.one(c,d.students,d.students.c.id==a["id"])
            if row is None:fail(404,"Student profile missing")
            return {"revision":row["revision"],"profile":row["profile"]}
    @app.patch("/api/v1/student/travel")
    def update_travel(body:TravelPreference,a:Actor):
        with d.write(engine) as c:
            require(c,a,("student",))
            row=d.one(c,d.students,d.students.c.id==a["id"])
            if row is None:fail(404,"Student not found")
            if row["revision"]!=body.expected_revision:fail(409,"Student profile changed")
            data=Student.model_validate(row["profile"]|{"city":body.city,"travel_limit_minutes":body.travel_limit_minutes})
            revision=row["revision"]+1
            c.execute(update(d.students).where(d.students.c.id==a["id"]).values(profile=data.model_dump(mode="json"),revision=revision))
            d.bump(c);d.log(c,a["id"],"travel_updated",a["id"],city=body.city)
            return {"revision":revision,"profile":data.model_dump(mode="json")}
    @app.get("/api/v1/office/heatmap")
    def heatmap(a:Actor,institution:Identifier|None=None,year:Annotated[int|None,Query(ge=1,le=10)]=None,group:Identifier|None=None):
        with engine.connect() as c:
            require(c,a,("office","admin"))
            state=d.one(c,d.control,d.control.c.id==1)
            window=planning_window(state["week_start"])
            start=date.fromisoformat(window["planning_week_start"])
            start_day=window["window_start_day"]
            query=select(d.students.c.profile).select_from(d.students.join(d.users).join(d.institutions)).where(d.users.c.active==True,d.institutions.c.active==True)
            all_profiles=[Student.model_validate(row["profile"]) for row in d.many(c,query)]
            profiles=[student for student in all_profiles if
                      (not institution or student.institution==institution)
                      and (year is None or student.year==year)
                      and (not group or group in student.groups)]
            result=[]
            windows=((540,720),(720,900),(900,1080),(1080,1260))
            for offset in range(28):
                day=start_day+offset
                weekday=day%7
                current=start+timedelta(days=offset)
                for begin,end in windows:
                    counts=Counter()
                    for student in profiles:
                        ex=next((x for x in student.exceptions if x.day==day),None)
                        rec=next((x for x in student.weekly if x.weekday==weekday),None)
                        current_slot=ex if ex is not None else rec
                        if current_slot is None:counts["unknown"]+=1
                        elif covers(current_slot.windows,begin,end):counts["available"]+=1
                        else:counts["unavailable"]+=1
                    result.append({"date":current.isoformat(),"start":begin,"end":end,"total":len(profiles),"available":counts["available"],"unavailable":counts["unavailable"],"unknown":counts["unknown"],"tentative":0})
            return {"institution":institution,"year":year,"group":group,"filter_options":{"years":sorted({s.year for s in all_profiles}),"groups":sorted({g for s in all_profiles for g in s.groups})},"total_students":len(profiles),"timezone":"Asia/Kolkata","planning_week_start":window["planning_week_start"],"slots":result}
    @app.get("/api/v1/admin/students")
    def student_page(a:Actor,offset:int=0,limit:int=25,search:str=""):
        if offset<0 or not 1<=limit<=100:fail(422,"Invalid pagination")
        with engine.connect() as c:
            require(c,a,("admin",))
            q=select(d.users.c.id,d.users.c.name,d.users.c.active,d.students.c.institution_id,d.students.c.profile,d.students.c.revision).join(d.students,d.users.c.id==d.students.c.id)
            if search:q=q.where(d.users.c.id.ilike(f"%{search[:80]}%"))
            total=c.execute(select(func.count()).select_from(q.subquery())).scalar_one()
            records=d.many(c,q.order_by(d.users.c.id).offset(offset).limit(limit))
            return {"total":total,"offset":offset,"limit":limit,"items":[{"id":r["id"],"name":r["name"],"active":r["active"],"institution_id":r["institution_id"],"city":r["profile"].get("city"),"year":r["profile"].get("year"),"groups":r["profile"].get("groups",[]),"revision":r["revision"]} for r in records]}
    def validate_rows(c,rows):
        problems=[];valid=[];seen=set()
        institutes={r["id"] for r in d.many(c,select(d.institutions.c.id).where(d.institutions.c.active==True))}
        for i,r in enumerate(rows,1):
            errors=[]
            if not r.id.startswith("demo-") or not r.name.startswith("Demo "):errors.append("Only clearly fictional demo identities are accepted")
            if r.id in seen:errors.append("Duplicate ID in request")
            if r.institution_id not in institutes:errors.append("Unknown or inactive institution")
            if d.one(c,d.users,d.users.c.id==r.id):errors.append("ID already exists")
            if errors:problems.append({"row":i,"id":r.id,"errors":errors})
            else:valid.append(r)
            seen.add(r.id)
        return valid,problems
    @app.post("/api/v1/admin/students/preview")
    def preview_students(body:StudentBatch,a:Actor):
        with engine.connect() as c:
            require(c,a,("admin",))
            valid,errors=validate_rows(c,body.rows)
            return {"valid":len(valid),"rejected":len(errors),"errors":errors}
    @app.post("/api/v1/admin/students/import")
    def import_students(body:StudentBatch,a:Actor):
        if body.confirmation!="IMPORT_SYNTHETIC":fail(400,"Explicit import confirmation required")
        with d.write(engine) as c:
            require(c,a,("admin",))
            valid,errors=validate_rows(c,body.rows)
            if errors:fail(422,"Batch contains errors; preview and correct before import")
            current=c.execute(select(func.count()).select_from(d.students)).scalar_one()
            if current+len(valid)>2000:fail(409,"The validated V1 solver supports at most 2,000 active students")
            for row in valid:
                profile=Student(id=row.id,institution=row.institution_id,city=row.city,year=row.year,groups=tuple(row.groups))
                c.execute(insert(d.users).values(id=row.id,name=row.name,role="student",active=True,external_subject=None))
                c.execute(insert(d.students).values(id=row.id,institution_id=row.institution_id,profile=profile.model_dump(mode="json"),revision=1))
            d.bump(c);d.log(c,a["id"],"student_import",str(len(valid)),synthetic=True)
            return {"imported":len(valid),"errors":[],"synthetic":True}
    @app.post("/api/v1/admin/staff",status_code=201)
    def create_staff(body:DemoStaff,a:Actor):
        with d.write(engine) as c:
            require(c,a,("admin",))
            if not body.id.startswith("demo-"):fail(422,"Synthetic account ID must start with demo-")
            if d.one(c,d.users,d.users.c.id==body.id):fail(409,"Account already exists")
            c.execute(insert(d.users).values(id=body.id,name=body.name,role=body.role,active=True,external_subject=None))
            d.log(c,a["id"],"demo_staff_created",body.id,role=body.role)
            return {"id":body.id,"name":body.name,"role":body.role,"active":True,"authentication":"synthetic_demo_only"}
    @app.get("/api/v1/admin/metrics")
    def admin_metrics(a:Actor):
        with engine.connect() as c:
            require(c,a,("admin",))
            counts={}
            for name,table in (("students",d.students),("institutions",d.institutions),("plans",d.plans),("invitations",d.invites),("notification_jobs",d.outbox)):
                counts[name]=c.execute(select(func.count()).select_from(table)).scalar_one()
            counts["roles"]={r["role"]:r["n"] for r in d.many(c,select(d.users.c.role,func.count().label("n")).group_by(d.users.c.role))}
            counts["events_by_state"]={r["state"]:r["n"] for r in d.many(c,select(d.plans.c.state,func.count().label("n")).group_by(d.plans.c.state))}
            return counts
