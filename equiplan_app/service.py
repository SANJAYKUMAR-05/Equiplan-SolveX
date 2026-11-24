"""Transactional domain operations; integrated V1 solver uses immutable snapshots."""
from collections import Counter
from datetime import datetime, timezone, timedelta
from uuid import uuid4
from sqlalchemy import select, insert, update, func
from fastapi import HTTPException
from equiplan_v1.domain import Snapshot, Student, Option, Commitment, audit, metrics, check, route_table, resource_conflict
from equiplan_v1.solver import solve
from .scheduling_safety import ensure_schedulable
from .db import control, institutions, users, students, plans, jobs, invites, outbox, one, many, write, bump, log, now

def uid():return str(uuid4())
def fail(code,message):raise HTTPException(code,message)
def require(c,actor,roles):
    row=one(c,users,users.c.id==actor['id'])
    if not row or not row['active'] or row['role'] not in roles:fail(403,'Access denied')
    return row

def get_plan(c,pid):
    p=one(c,plans,plans.c.id==pid)
    if not p:fail(404,'Planning request not found')
    return dict(p)

def get_job(c,jid):
    j=one(c,jobs,jobs.c.id==jid)
    if not j:fail(404,'Optimization job not found')
    return dict(j)

def active_snap(c,options):
    state=one(c,control,control.c.id==1)
    profiles=many(c,select(students.c.profile,users.c.active.label('user_active'),institutions.c.active.label('institution_active')).select_from(students.join(users,students.c.id==users.c.id).join(institutions,students.c.institution_id==institutions.c.id)))
    booked=many(c,select(invites.c.student_id,invites.c.footprint,invites.c.session).select_from(invites.join(plans,invites.c.plan_id==plans.c.id)).where(plans.c.state=='CONFIRMED'))
    commitments={};used={}
    for inv in booked:
        commitments.setdefault(inv['student_id'],[]).append(Commitment(start=inv['footprint'][0],end=inv['footprint'][1]))
        # Options are scoped to a plan. Session bodies are immutable after approval.
        option=Option.model_validate(inv['session']); used[(option.day,option.start,option.end,option.resources)]=option
    people=[]
    for row in profiles:
        s=Student.model_validate(row['profile'])
        if not row['user_active'] or not row['institution_active'] or not s.active:continue
        extra=tuple(commitments.get(s.id,[]))
        # Never truncate existing bookings; the engine contract allows 32.
        if len(s.commitments)+len(extra)>32:fail(409,'A student exceeds the current horizon commitment limit')
        people.append(Student.model_validate(s.model_dump()|{'commitments':s.commitments+extra}))
    candidates=[]
    institution_ids={r['id'] for r in many(c,select(institutions.c.id))}
    for raw in options:
        o=Option.model_validate(raw)
        if set(o.institutions)-institution_ids:fail(422,'Unknown institution in target filters')
        candidates.append(o.model_copy(update={'enabled':False}) if any(resource_conflict(o,b) for b in used.values()) else o)
    return Snapshot(week_start=state['week_start'],students=tuple(people),options=tuple(candidates),routes=tuple(state['routes'])),state['dataset_revision']

def plan_summary(c,p):
    latest=c.execute(select(jobs.c.id,jobs.c.state,jobs.c.plan_revision,jobs.c.dataset_revision).where(jobs.c.plan_id==p['id']).order_by(jobs.c.created_at.desc()).limit(1)).mappings().first()
    revision=one(c,control,control.c.id==1)['dataset_revision']
    count=c.execute(select(func.count()).select_from(invites).where(invites.c.plan_id==p['id'])).scalar_one()
    stage=p['state']
    if stage=='DRAFT' and latest and latest['plan_revision']==p['revision'] and latest['dataset_revision']==revision:
        stage='EVALUATING' if latest['state'] in ('QUEUED','RUNNING') else 'RECOMMENDED' if latest['state']=='COMPLETED' else stage
    return p|{'display_state':stage,'latest_job':dict(latest) if latest else None,'dataset_revision':revision,'invite_count':count}

def enqueue(engine,actor,pid,revision,policy,budget):
    with write(engine) as c:
        require(c,actor,('office','admin'));p=get_plan(c,pid)
        if p['state']!='DRAFT' or p['revision']!=revision:fail(409,'Request changed or is no longer a draft')
        ensure_schedulable(p['options'],one(c,control,control.c.id==1)['week_start'],stage='queue')
        if c.execute(select(func.count()).select_from(jobs).where(jobs.c.state.in_(['QUEUED','RUNNING']))).scalar_one()>=4:fail(429,'Optimization queue full')
        snap,data_rev=active_snap(c,p['options']);jid=uid();h=snap.digest()
        c.execute(insert(jobs).values(id=jid,plan_id=pid,plan_revision=revision,dataset_revision=data_rev,snapshot=snap.model_dump(mode='json'),snapshot_hash=h,policy=policy,budget=budget,state='QUEUED',result=None,created_at=now(),lease_until=None,worker=None))
        log(c,actor['id'],'optimization_queued',jid,plan_id=pid,plan_revision=revision,dataset_revision=data_rev,snapshot_hash=h)
        return {'id':jid,'state':'QUEUED','snapshot_hash':h,'dataset_revision':data_rev}

def run_one(engine,worker):
    with write(engine) as c:
        # Expired lease cannot be resurrected; stale results never overwrite it.
        expired=many(c,select(jobs.c.id).where(jobs.c.state=='RUNNING',jobs.c.lease_until<now()))
        for old in expired:
            c.execute(update(jobs).where(jobs.c.id==old['id']).values(state='ERROR',result={'status':'WORKER_LEASE_EXPIRED'}))
            log(c,'system','optimization_expired',old['id'])
        if c.execute(select(func.count()).select_from(jobs).where(jobs.c.state=='RUNNING')).scalar_one():return False
        row=c.execute(select(jobs).where(jobs.c.state=='QUEUED').order_by(jobs.c.created_at).limit(1)).mappings().first()
        if not row:return False
        j=dict(row);lease=(datetime.now(timezone.utc)+timedelta(seconds=j['budget']+120)).isoformat(timespec='microseconds')
        c.execute(update(jobs).where(jobs.c.id==j['id']).values(state='RUNNING',worker=worker,lease_until=lease));log(c,'system','optimization_started',j['id'])
    try:
        snapshot=Snapshot.model_validate(j['snapshot']);result=solve(snapshot,j['policy'],j['budget']);state='COMPLETED'
    except Exception:
        result={'status':'OPTIMIZER_ERROR'};state='ERROR'
    with write(engine) as c:
        current=get_job(c,j['id'])
        if current['state']=='RUNNING' and current['worker']==worker:
            c.execute(update(jobs).where(jobs.c.id==j['id']).values(state=state,result=result,lease_until=None));log(c,'system','optimization_finished',j['id'],status=result['status'])
    return True

def outbox_add(c,invite_id,kind):
    if one(c,outbox,(outbox.c.invite_id==invite_id)&(outbox.c.kind==kind)):return False
    c.execute(insert(outbox).values(id=uid(),invite_id=invite_id,kind=kind,state='QUEUED_LOCAL',created_at=now()));return True

def approve(engine,actor,jid,revision,snapshot_hash):
    with write(engine) as c:
        require(c,actor,('office','admin'));j=get_job(c,jid);p=get_plan(c,j['plan_id'])
        if p['state']=='CONFIRMED' and p['approved_job']==jid and revision==p['revision'] and snapshot_hash==j['snapshot_hash']:
            return {'plan_id':p['id'],'state':'CONFIRMED','idempotent':True,'invites_created':c.execute(select(func.count()).select_from(invites).where(invites.c.plan_id==p['id'])).scalar_one()}
        if p['state']!='DRAFT' or p['revision']!=revision or j['plan_revision']!=revision or j['snapshot_hash']!=snapshot_hash:fail(409,'Stale or mismatched recommendation')
        # Recheck the selected sessions at approval time; a running job may cross an event start.
        selected=(j['result'] or {}).get('chosen_options',[])
        ensure_schedulable([o for o in p['options'] if o['id'] in selected],one(c,control,control.c.id==1)['week_start'],stage='approval')
        fresh,data_rev=active_snap(c,p['options'])
        if data_rev!=j['dataset_revision'] or fresh.digest()!=j['snapshot_hash']:fail(409,'Availability, resources or data changed. Re-run optimization.')
        result=j['result'] or {}
        if j['state']!='COMPLETED' or result.get('status')!='PROVEN' or not result.get('optimality_proven') or result.get('snapshot_hash')!=snapshot_hash:fail(409,'Only proven current recommendations can be confirmed')
        chosen=result['chosen_options'];alloc=[tuple(a) for a in result['allocations']]
        if not alloc or audit(fresh,chosen,alloc) or len(alloc)<result['participation_floor']:fail(409,'Recommendation failed approval validation')
        sm={s.id:s for s in fresh.students};om={o.id:o for o in fresh.options};routes=route_table(fresh)
        for sid,oid in alloc:
            option=om[oid];_,fp=check(sm[sid],option,routes);iid=uid()
            c.execute(insert(invites).values(id=iid,plan_id=p['id'],student_id=sid,option_id=oid,session=option.model_dump(mode='json'),footprint=list(fp[1:3]),rsvp='PENDING',attendance='UNRECORDED',revision=1));outbox_add(c,iid,'INVITATION')
        c.execute(update(plans).where(plans.c.id==p['id']).values(state='CONFIRMED',approved_job=jid));bump(c)
        log(c,actor['id'],'plan_confirmed',p['id'],job_id=jid,allocations=len(alloc),snapshot_hash=snapshot_hash)
        return {'plan_id':p['id'],'state':'CONFIRMED','idempotent':False,'invites_created':len(alloc),'external_messages_sent':0}
