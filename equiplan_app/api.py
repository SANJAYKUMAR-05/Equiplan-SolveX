"""Synthetic-only full stack. No live messages; demo login is opt-in."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Annotated, Literal
import os, secrets, jwt
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, update, insert, func
from equiplan_v1.domain import Student, Option, Weekly, ExceptionDay, Snapshot, Policy, Identifier
from . import db as d
from .planning_window import planning_window
from .scheduling_safety import ensure_schedulable
from .service import require, get_plan, get_job, active_snap, plan_summary, enqueue, run_one, approve, outbox_add, uid, fail

class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class Login(Strict):account:Identifier
class Availability(Strict):
    expected_revision:int=Field(ge=1,strict=True)
    weekly:tuple[Weekly,...]=Field(max_length=7)
    exceptions:tuple[ExceptionDay,...]=Field(max_length=256)
class PlanInput(Strict):
    title:str=Field(min_length=1,max_length=160)
    options:tuple[Option,...]=Field(min_length=1,max_length=24)
class PlanUpdate(PlanInput):expected_revision:int=Field(ge=1,strict=True)
class RunInput(Strict):
    expected_revision:int=Field(ge=1,strict=True)
    policy:Policy='balanced'
    time_budget_s:int=Field(default=10,ge=1,le=30,strict=True)
class Approval(Strict):
    expected_revision:int=Field(ge=1,strict=True)
    expected_snapshot_hash:str=Field(pattern=r'^[0-9a-f]{64}$')
class Revision(Strict):expected_revision:int=Field(ge=1,strict=True)
class RSVP(Revision):rsvp:Literal['ACCEPTED','DECLINED']
class Attendance(Revision):attendance:Literal['PRESENT','ABSENT','UNRECORDED']
class Toggle(Strict):active:bool=Field(strict=True)
class InstitutionInput(Strict):
    id:Identifier
    name:str=Field(min_length=1,max_length=160)

def public_user(u):return {k:u[k] for k in ('id','name','role','active')}
def create_app(database_url=None,demo=None,start_worker=True,student_count=1000,institution_count=50,static_dir=None):
    demo=(os.getenv('EQUIPLAN_DEMO')=='1') if demo is None else demo
    issuer=os.getenv('EQUIPLAN_SUPABASE_ISSUER','').rstrip('/')
    if not demo and not issuer:raise RuntimeError('Set EQUIPLAN_SUPABASE_ISSUER or opt in to local synthetic demo (EQUIPLAN_DEMO=1)')
    if issuer and not issuer.startswith('https://'):raise RuntimeError('Supabase issuer must be HTTPS')
    engine=d.engine_for(database_url or os.getenv('EQUIPLAN_DATABASE_URL','sqlite:///equiplan_demo.db'))
    secret=secrets.token_urlsafe(48);jwks=jwt.PyJWKClient(issuer+'/.well-known/jwks.json',timeout=5) if issuer else None
    bearer=HTTPBearer(auto_error=False)
    stop=Event();worker=uid()
    def loop():
        while not stop.is_set():
            try:
                if not run_one(engine,worker):stop.wait(.35)
            except Exception:stop.wait(1)
    @asynccontextmanager
    async def lifespan(app):
        d.seed(engine,student_count,institution_count);stop.clear()
        thread=Thread(target=loop,daemon=True) if start_worker else None
        if thread:thread.start()
        yield
        stop.set()
        if thread:thread.join(timeout=35)
        engine.dispose()
    app=FastAPI(title='EquiPlan · Phase III',version='3.0.0-demo',lifespan=lifespan)
    app.state.engine=engine
    @app.middleware('http')
    async def security_headers(request,call_next):
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff';response.headers['Referrer-Policy']='no-referrer';response.headers['X-Frame-Options']='DENY'
        if request.url.path.startswith('/api/'):response.headers['Cache-Control']='no-store'
        return response

    def actor(credentials:Annotated[HTTPAuthorizationCredentials|None,Depends(bearer)]):
        if not credentials:fail(401,'Authentication required')
        token=credentials.credentials
        try:
            if demo:
                claims=jwt.decode(token,secret,algorithms=['HS256'],issuer='equiplan-local-demo',audience='equiplan-demo',options={'require':['exp','sub','iss','aud']});column=d.users.c.id
            else:
                algorithm=jwt.get_unverified_header(token).get('alg')
                if algorithm not in ('ES256','RS256'):fail(401,'Unsupported token signing algorithm')
                key=jwks.get_signing_key_from_jwt(token).key
                claims=jwt.decode(token,key,algorithms=[algorithm],issuer=issuer,audience='authenticated',options={'require':['exp','sub','iss','aud']});column=d.users.c.external_subject
        except (jwt.PyJWTError,ValueError,TypeError):fail(401,'Invalid or expired session')
        with engine.connect() as c:u=d.one(c,d.users,column==claims['sub'])
        if not u or not u['active']:fail(403,'Account inactive or not provisioned')
        return public_user(u)
    Actor=Annotated[dict,Depends(actor)]
    def role(a,allowed):
        if a['role'] not in allowed:fail(403,'Access denied')
    def student_record(c,a):
        role(a,('student',));s=d.one(c,d.students,d.students.c.id==a['id'])
        if not s:fail(404,'Student profile not found')
        return dict(s)
    def validate_plan(c,body):
        try:active_snap(c,[o.model_dump(mode='json') for o in body.options])
        except ValidationError:fail(422,'Invalid option IDs, targeting, or planning constraints')
        if not body.title.strip():fail(422,'Title required')
        with_anchor=d.one(c,d.control,d.control.c.id==1)['week_start']
        ensure_schedulable(body.options,with_anchor,stage='draft')
        return [o.model_dump(mode='json') for o in body.options]

    @app.get('/api/v1/health')
    def health():return {'status':'ok','demo':demo,'data_classification':'synthetic','notification_delivery':'local_outbox_only'}
    @app.get('/api/v1/demo/accounts')
    def demo_accounts():
        if not demo:fail(404,'Not found')
        with engine.connect() as c:
            staff=d.many(c,select(d.users).where(d.users.c.role!='student',d.users.c.active==True));sample=d.many(c,select(d.users).where(d.users.c.role=='student',d.users.c.active==True).order_by(d.users.c.id).limit(4))
            return [public_user(u) for u in staff+sample]
    @app.post('/api/v1/demo/login')
    def login(body:Login):
        if not demo:fail(404,'Not found')
        with engine.connect() as c:u=d.one(c,d.users,d.users.c.id==body.account)
        if not u or not u['active']:fail(403,'Account not available')
        now=datetime.now(timezone.utc)
        return {'access_token':jwt.encode({'sub':u['id'],'iss':'equiplan-local-demo','aud':'equiplan-demo','iat':now,'exp':now+timedelta(hours=2)},secret,algorithm='HS256'),'user':public_user(u)}
    @app.get('/api/v1/me')
    def me(a:Actor):
        with engine.connect() as c:state=d.one(c,d.control,d.control.c.id==1)
        return a|planning_window(state['week_start'])|{'dataset_revision':state['dataset_revision']}
    @app.get('/api/v1/student/availability')
    def availability(a:Actor):
        with engine.connect() as c:return student_record(c,a)
    @app.put('/api/v1/student/availability')
    def update_availability(body:Availability,a:Actor):
        with d.write(engine) as c:
            require(c,a,('student',));s=student_record(c,a)
            if s['revision']!=body.expected_revision:fail(409,'Availability changed; reload before saving')
            try:profile=Student.model_validate(s['profile']|{'weekly':[x.model_dump() for x in body.weekly],'exceptions':[x.model_dump() for x in body.exceptions]})
            except ValidationError:fail(422,'Duplicate or invalid availability days')
            revision=s['revision']+1;c.execute(update(d.students).where(d.students.c.id==a['id']).values(profile=profile.model_dump(mode='json'),revision=revision));d.bump(c);d.log(c,a['id'],'availability_updated',a['id'],revision=revision)
            return {'revision':revision,'status':'SAVED'}
    @app.get('/api/v1/student/invitations')
    def student_invitations(a:Actor):
        role(a,('student',))
        with engine.connect() as c:return d.many(c,select(d.invites,d.plans.c.title.label('plan_title'),d.plans.c.state.label('plan_state')).select_from(d.invites.join(d.plans)).where(d.invites.c.student_id==a['id']).order_by(d.invites.c.id))
    @app.patch('/api/v1/student/invitations/{iid}/rsvp')
    def rsvp(iid:Identifier,body:RSVP,a:Actor):
        with d.write(engine) as c:
            require(c,a,('student',));i=d.one(c,d.invites,(d.invites.c.id==iid)&(d.invites.c.student_id==a['id']))
            if not i:fail(404,'Invitation not found')
            if get_plan(c,i['plan_id'])['state']!='CONFIRMED' or i['revision']!=body.expected_revision or i['attendance']!='UNRECORDED':fail(409,'Invitation changed or no longer open')
            c.execute(update(d.invites).where(d.invites.c.id==iid).values(rsvp=body.rsvp,revision=i['revision']+1));c.execute(update(d.outbox).where(d.outbox.c.invite_id==iid,d.outbox.c.kind=='REMINDER',d.outbox.c.state=='QUEUED_LOCAL').values(state='SUPERSEDED'));d.log(c,a['id'],'rsvp_recorded',iid,rsvp=body.rsvp)
            return {'rsvp':body.rsvp,'revision':i['revision']+1}
    @app.get('/api/v1/office/overview')
    def overview(a:Actor):
        role(a,('office','admin'))
        with engine.connect() as c:
            state=d.one(c,d.control,d.control.c.id==1)
            count=lambda t: c.execute(select(func.count()).select_from(t)).scalar_one()
            return {'student_count':count(d.students),'institution_count':count(d.institutions),'plan_count':count(d.plans),'invitation_count':count(d.invites),'dataset_revision':state['dataset_revision'],'week_start':state['week_start'],'planning_week_start':planning_window(state['week_start'])['planning_week_start'],'notification_count':count(d.outbox)}
    @app.get('/api/v1/office/institutions')
    def office_institutions(a:Actor):
        role(a,('office','admin'))
        with engine.connect() as c:return d.many(c,select(d.institutions).order_by(d.institutions.c.id))
    @app.get('/api/v1/office/availability')
    def office_availability(a:Actor,institution:Identifier|None=None):
        role(a,('office','admin'))
        with engine.connect() as c:
            q=select(d.students.c.id,d.students.c.institution_id,d.students.c.profile,d.students.c.revision,d.users.c.name).select_from(d.students.join(d.users).join(d.institutions)).where(d.users.c.active==True,d.institutions.c.active==True)
            if institution:q=q.where(d.students.c.institution_id==institution)
            return d.many(c,q.order_by(d.students.c.id).limit(2000))
    @app.get('/api/v1/office/plans')
    def list_plans(a:Actor):
        role(a,('office','admin'))
        with engine.connect() as c:return [plan_summary(c,p) for p in d.many(c,select(d.plans).order_by(d.plans.c.created_at.desc()))]
    @app.post('/api/v1/office/plans',status_code=201)
    def create_plan(body:PlanInput,a:Actor):
        with d.write(engine) as c:
            require(c,a,('office','admin'));options=validate_plan(c,body);pid=uid()
            c.execute(insert(d.plans).values(id=pid,title=body.title.strip(),revision=1,options=options,state='DRAFT',approved_job=None,created_by=a['id'],created_at=d.now()));d.log(c,a['id'],'plan_created',pid)
            return plan_summary(c,get_plan(c,pid))
    @app.put('/api/v1/office/plans/{pid}')
    def update_plan(pid:Identifier,body:PlanUpdate,a:Actor):
        with d.write(engine) as c:
            require(c,a,('office','admin'));p=get_plan(c,pid)
            if p['state']!='DRAFT' or p['revision']!=body.expected_revision:fail(409,'Plan is stale or immutable')
            options=validate_plan(c,body);c.execute(update(d.plans).where(d.plans.c.id==pid).values(title=body.title.strip(),options=options,revision=p['revision']+1));d.log(c,a['id'],'plan_revised',pid,revision=p['revision']+1)
            return plan_summary(c,get_plan(c,pid))
    @app.post('/api/v1/office/plans/{pid}/jobs',status_code=202)
    def submit_job(pid:Identifier,body:RunInput,a:Actor):return enqueue(engine,a,pid,body.expected_revision,body.policy,body.time_budget_s)
    @app.get('/api/v1/office/jobs/{jid}')
    def read_job(jid:Identifier,a:Actor):
        role(a,('office','admin'))
        with engine.connect() as c:
            j=get_job(c,jid);p=get_plan(c,j['plan_id']);rev=d.one(c,d.control,d.control.c.id==1)['dataset_revision']
            return {k:v for k,v in j.items() if k not in ('snapshot','worker','lease_until')}|{'stale':p['state']=='DRAFT' and (p['revision']!=j['plan_revision'] or rev!=j['dataset_revision'])}
    @app.post('/api/v1/office/jobs/{jid}/approve')
    def approve_job(jid:Identifier,body:Approval,a:Actor):return approve(engine,a,jid,body.expected_revision,body.expected_snapshot_hash)
    @app.post('/api/v1/office/plans/{pid}/cancel')
    def cancel_plan(pid:Identifier,body:Revision,a:Actor):
        with d.write(engine) as c:
            require(c,a,('office','admin'));p=get_plan(c,pid)
            if p['state']=='CANCELLED' or p['revision']!=body.expected_revision:fail(409,'Plan changed')
            c.execute(update(d.plans).where(d.plans.c.id==pid).values(state='CANCELLED',revision=p['revision']+1))
            if p['state']=='CONFIRMED':
                c.execute(update(d.outbox).where(d.outbox.c.invite_id.in_(select(d.invites.c.id).where(d.invites.c.plan_id==pid)),d.outbox.c.kind.in_(('INVITATION','REMINDER')),d.outbox.c.state=='QUEUED_LOCAL').values(state='SUPERSEDED'))
                for i in d.many(c,select(d.invites.c.id).where(d.invites.c.plan_id==pid)):outbox_add(c,i['id'],'CANCELLATION')
                d.bump(c)
            d.log(c,a['id'],'plan_cancelled',pid);return {'state':'CANCELLED'}
    @app.get('/api/v1/office/plans/{pid}/invitations')
    def office_invites(pid:Identifier,a:Actor,rsvp:Literal["PENDING","ACCEPTED","DECLINED"]|None=None):
        role(a,('office','admin'))
        with engine.connect() as c:
            get_plan(c,pid)
            query=select(d.invites,d.users.c.name.label('student_name')).select_from(d.invites.join(d.users,d.invites.c.student_id==d.users.c.id)).where(d.invites.c.plan_id==pid)
            if rsvp:query=query.where(d.invites.c.rsvp==rsvp)
            return d.many(c,query.order_by(d.invites.c.student_id,d.invites.c.option_id))
    @app.patch('/api/v1/office/invitations/{iid}/attendance')
    def attendance(iid:Identifier,body:Attendance,a:Actor):
        with d.write(engine) as c:
            require(c,a,('office','admin'));i=d.one(c,d.invites,d.invites.c.id==iid)
            if not i:fail(404,'Invitation not found')
            if get_plan(c,i['plan_id'])['state']!='CONFIRMED' or i['revision']!=body.expected_revision:fail(409,'Invitation changed')
            c.execute(update(d.invites).where(d.invites.c.id==iid).values(attendance=body.attendance,revision=i['revision']+1));d.log(c,a['id'],'attendance_recorded',iid,attendance=body.attendance);return {'attendance':body.attendance,'revision':i['revision']+1}
    @app.post('/api/v1/office/plans/{pid}/reminders')
    def remind(pid:Identifier,a:Actor):
        with d.write(engine) as c:
            require(c,a,('office','admin'));p=get_plan(c,pid)
            if p['state']!='CONFIRMED':fail(409,'Plan must be confirmed')
            rows=d.many(c,select(d.invites.c.id).where(d.invites.c.plan_id==pid,d.invites.c.rsvp=='PENDING'))
            count=sum(outbox_add(c,i['id'],'REMINDER') for i in rows);d.log(c,a['id'],'reminders_queued',pid,count=count)
            return {'queued':count,'external_messages_sent':0}
    @app.get('/api/v1/admin/users')
    def admin_users(a:Actor):
        role(a,('admin',))
        with engine.connect() as c:return [public_user(u) for u in d.many(c,select(d.users).order_by(d.users.c.id))]
    @app.patch('/api/v1/admin/users/{uid_}')
    def toggle_user(uid_:Identifier,body:Toggle,a:Actor):
        with d.write(engine) as c:
            require(c,a,('admin',));u=d.one(c,d.users,d.users.c.id==uid_)
            if not u:fail(404,'User not found')
            if u['role']!='student':fail(409,'Staff account lifecycle is reserved for trusted provisioning')
            c.execute(update(d.users).where(d.users.c.id==uid_).values(active=body.active));d.bump(c);d.log(c,a['id'],'student_account_toggled',uid_,active=body.active);return {'active':body.active}
    @app.post('/api/v1/admin/institutions',status_code=201)
    def create_institution(body:InstitutionInput,a:Actor):
        with d.write(engine) as c:
            require(c,a,('admin',))
            if d.one(c,d.institutions,d.institutions.c.id==body.id):fail(409,'Institution already exists')
            c.execute(insert(d.institutions).values(id=body.id,name=body.name,active=True));d.bump(c);d.log(c,a['id'],'institution_created',body.id);return body.model_dump()|{'active':True}
    @app.patch('/api/v1/admin/institutions/{iid}')
    def toggle_institution(iid:Identifier,body:Toggle,a:Actor):
        with d.write(engine) as c:
            require(c,a,('admin',))
            if not d.one(c,d.institutions,d.institutions.c.id==iid):fail(404,'Institution not found')
            c.execute(update(d.institutions).where(d.institutions.c.id==iid).values(active=body.active));d.bump(c);d.log(c,a['id'],'institution_toggled',iid,active=body.active);return {'active':body.active}
    @app.get('/api/v1/admin/audit')
    def logs(a:Actor):
        role(a,('admin',))
        with engine.connect() as c:return d.many(c,select(d.audit_log).order_by(d.audit_log.c.sequence.desc()).limit(500))
    @app.get('/api/v1/admin/outbox')
    def notifications(a:Actor):
        role(a,('admin',))
        with engine.connect() as c:return {'counts':d.many(c,select(d.outbox.c.kind,d.outbox.c.state,func.count().label('count')).group_by(d.outbox.c.kind,d.outbox.c.state)),'delivery':'local_only'}
    from .extended import register as register_extended_routes
    register_extended_routes(app,engine,Actor)
    from .availability_operations import register as register_availability_routes
    register_availability_routes(app,engine,Actor)
    from .housekeeping import register as register_housekeeping_routes
    register_housekeeping_routes(app,engine,Actor,demo)
    static=Path(static_dir or Path(__file__).parent.parent/'frontend'/'dist')
    if static.is_dir():app.mount('/',StaticFiles(directory=static,html=True),name='web')
    return app
