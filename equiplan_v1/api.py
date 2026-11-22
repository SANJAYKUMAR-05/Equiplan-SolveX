"""Local synthetic-only FastAPI integration prototype. NOT a production auth/data layer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from hmac import compare_digest
from threading import RLock
from typing import Annotated
from uuid import uuid4
import os

from fastapi import Depends, FastAPI, HTTPException, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from . import VERSION
from .domain import Snapshot, Frozen, Policy, Identifier, audit
from .solver import solve


class UpdateRequest(Frozen):
    expected_revision: Annotated[int,Field(strict=True,ge=0)]
    snapshot: Snapshot


class RunRequest(Frozen):
    expected_revision: Annotated[int,Field(strict=True,ge=1)]
    policy: Policy='balanced'
    time_budget_s: Annotated[float,Field(ge=0,le=30,allow_inf_nan=False)]=10.0


class ApprovalRequest(Frozen):
    expected_revision: Annotated[int,Field(strict=True,ge=1)]
    expected_snapshot_hash: Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]


def now():return datetime.now(timezone.utc).isoformat()


class OfficeStore:
    """Single-process bounded queue; immutable snapshots and guarded approval."""
    def __init__(self,workers=1,pending_limit=3):
        self.lock=RLock();self.requests={};self.jobs={};self.pool=ThreadPoolExecutor(max_workers=workers)
        self.max_inflight=workers+pending_limit;self.events=[]

    def event(self,action,**data):self.events.append({'sequence':len(self.events)+1,'action':action,'at':now(),**data})

    def plan(self,request_id):
        if request_id not in self.requests:raise HTTPException(404,'planning request not found')
        return self.requests[request_id]

    def job(self,job_id):
        if job_id not in self.jobs:raise HTTPException(404,'job not found')
        return self.jobs[job_id]

    def update(self,request_id,body):
        with self.lock:
            old=self.requests.get(request_id);revision=old['revision'] if old else 0
            if body.expected_revision!=revision:raise HTTPException(409,'stale revision')
            if old and old['approval'] is not None:raise HTTPException(409,'already approved; create a separate explicit planning request for changes')
            if not old and len(self.requests)>=100:raise HTTPException(429,'prototype planning request limit reached')
            snapshot_hash=body.snapshot.digest();record={'revision':revision+1,'snapshot':body.snapshot,'snapshot_hash':snapshot_hash,'approval':None}
            self.requests[request_id]=record;self.event('snapshot_saved',request_id=request_id,revision=record['revision'],snapshot_hash=snapshot_hash)
            return {k:v for k,v in record.items() if k!='snapshot'}|{'request_id':request_id}

    def submit(self,request_id,body):
        with self.lock:
            record=self.plan(request_id)
            if record['revision']!=body.expected_revision:raise HTTPException(409,'stale revision')
            if record['approval'] is not None:raise HTTPException(409,'planning request already approved')
            if len(self.jobs)>=256 or sum(j['state'] in ('QUEUED','RUNNING') for j in self.jobs.values())>=self.max_inflight:raise HTTPException(429,'prototype optimization queue is full')
            job_id=str(uuid4());job={'job_id':job_id,'request_id':request_id,'revision':record['revision'],'snapshot_hash':record['snapshot_hash'],'policy':body.policy,'state':'QUEUED','result':None,'created_at':now()}
            self.jobs[job_id]=job;self.event('job_queued',job_id=job_id,request_id=request_id,revision=record['revision'])
            snapshot=record['snapshot']
            try:self.pool.submit(self.run_job,job_id,snapshot,body.policy,body.time_budget_s)
            except RuntimeError:
                job['state']='ERROR';self.event('job_error',job_id=job_id);raise HTTPException(503,'optimizer unavailable')
            return {'job_id':job_id,'state':'QUEUED','revision':record['revision'],'snapshot_hash':record['snapshot_hash']}

    def run_job(self,job_id,snapshot,policy,budget):
        with self.lock:
            job=self.jobs[job_id];job['state']='RUNNING';job['started_at']=now();self.event('job_started',job_id=job_id)
        try:
            result=solve(snapshot,policy,budget)
        except Exception:
            with self.lock:
                job['state']='ERROR';job['finished_at']=now();self.event('job_error',job_id=job_id)
            return
        with self.lock:
            job['state']='COMPLETED';job['result']=result;job['finished_at']=now();self.event('job_completed',job_id=job_id,solver_status=result['status'])

    def approve(self,job_id,body):
        with self.lock:
            job=self.job(job_id);plan=self.plan(job['request_id'])
            if plan['revision']!=body.expected_revision or job['revision']!=body.expected_revision or plan['snapshot_hash']!=body.expected_snapshot_hash or job['snapshot_hash']!=body.expected_snapshot_hash:raise HTTPException(409,'stale or mismatched snapshot')
            if plan['approval']:
                if plan['approval']['job_id']==job_id:return plan['approval']
                raise HTTPException(409,'another recommendation was already approved')
            result=job['result']
            if job['state']!='COMPLETED' or not result or result['status']!='PROVEN' or not result['optimality_proven'] or result['forced_option'] is not None:raise HTTPException(409,'recommendation is not proven and approvable')
            if result['snapshot_hash']!=plan['snapshot_hash']:raise HTTPException(409,'result snapshot mismatch')
            if audit(plan['snapshot'],result['chosen_options'],[tuple(p) for p in result['allocations']]):raise HTTPException(409,'recommendation failed revalidation')
            if result['metrics']['allocations']<result['participation_floor']:raise HTTPException(409,'participation floor violated')
            approval={'approval_id':str(uuid4()),'job_id':job_id,'request_id':job['request_id'],'revision':plan['revision'],'snapshot_hash':plan['snapshot_hash'],'approved_at':now(),'status':'APPROVED','invites_sent':False}
            plan['approval']=approval;self.event('approved',job_id=job_id,request_id=job['request_id'],revision=plan['revision'],approval_id=approval['approval_id'])
            return approval


def create_app(tokens=None,*,workers=1,pending_limit=3):
    # Only configured prototype tokens accepted. No client-supplied role headers.
    # A real deployment must replace this with verified Supabase JWT/RBAC and DB.
    if tokens is None:
        token=os.environ.get('EQUIPLAN_OFFICE_DEV_TOKEN');tokens={token:'office'} if token else {}
    tokens=dict(tokens);bearer=HTTPBearer(auto_error=False);store=OfficeStore(workers,pending_limit)

    @asynccontextmanager
    async def lifespan(app):
        yield
        store.pool.shutdown(wait=True,cancel_futures=True)

    app=FastAPI(title='EquiPlan local integration prototype',version=VERSION,lifespan=lifespan)

    def office(credentials:Annotated[HTTPAuthorizationCredentials|None,Depends(bearer)]):
        if credentials is None:raise HTTPException(401,'office credentials required',headers={'WWW-Authenticate':'Bearer'})
        role=next((r for token,r in tokens.items() if compare_digest(credentials.credentials.encode(),token.encode())),None)
        if role is None:raise HTTPException(401,'invalid credentials')
        if role!='office':raise HTTPException(403,'office role required')

    auth=[Depends(office)]
    @app.get('/health')
    def health():return {'status':'ok','version':VERSION,'environment':'local synthetic prototype'}

    @app.put('/v1/planning-requests/{request_id}',dependencies=auth)
    def update(request_id:Identifier,body:UpdateRequest):return store.update(request_id,body)

    @app.get('/v1/planning-requests/{request_id}',dependencies=auth)
    def request_state(request_id:Identifier):
        with store.lock:return {k:v for k,v in store.plan(request_id).items() if k!='snapshot'}|{'request_id':request_id}

    @app.post('/v1/planning-requests/{request_id}/jobs',status_code=202,dependencies=auth)
    def submit(request_id:Identifier,body:RunRequest):return store.submit(request_id,body)

    @app.get('/v1/jobs/{job_id}',dependencies=auth)
    def job_state(job_id:Identifier):
        with store.lock:
            j=store.job(job_id);plan=store.plan(j['request_id'])
            return dict(j)|{'stale':j['revision']!=plan['revision']}

    @app.post('/v1/jobs/{job_id}/approve',dependencies=auth)
    def approve(job_id:Identifier,body:ApprovalRequest):return store.approve(job_id,body)

    @app.get('/v1/audit',dependencies=auth)
    def events():
        with store.lock:return {'events':list(store.events)}

    app.state.office_store=store
    return app


app=create_app()
