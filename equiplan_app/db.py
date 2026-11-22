from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from sqlalchemy import (MetaData, Table, Column, Integer, String, Boolean, JSON,
    ForeignKey, UniqueConstraint, create_engine, event, select, insert, update)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from equiplan_v1.fixtures import scenario

M=MetaData()
control=Table('control',M,Column('id',Integer,primary_key=True),Column('dataset_revision',Integer,nullable=False),Column('lock_sequence',Integer,nullable=False),Column('week_start',String(10),nullable=False),Column('routes',JSON,nullable=False))
institutions=Table('institutions',M,Column('id',String(64),primary_key=True),Column('name',String(160),nullable=False),Column('active',Boolean,nullable=False))
users=Table('users',M,Column('id',String(64),primary_key=True),Column('name',String(160),nullable=False),Column('role',String(16),nullable=False),Column('active',Boolean,nullable=False),Column('external_subject',String(100),unique=True,nullable=True))
students=Table('students',M,Column('id',String(64),ForeignKey('users.id'),primary_key=True),Column('institution_id',String(64),ForeignKey('institutions.id'),nullable=False),Column('profile',JSON,nullable=False),Column('revision',Integer,nullable=False))
plans=Table('plans',M,Column('id',String(64),primary_key=True),Column('title',String(160),nullable=False),Column('revision',Integer,nullable=False),Column('options',JSON,nullable=False),Column('state',String(20),nullable=False),Column('approved_job',String(64),nullable=True),Column('created_by',String(64),ForeignKey('users.id'),nullable=False),Column('created_at',String(40),nullable=False))
jobs=Table('jobs',M,Column('id',String(64),primary_key=True),Column('plan_id',String(64),ForeignKey('plans.id'),nullable=False,index=True),Column('plan_revision',Integer,nullable=False),Column('dataset_revision',Integer,nullable=False),Column('snapshot',JSON,nullable=False),Column('snapshot_hash',String(64),nullable=False),Column('policy',String(32),nullable=False),Column('budget',Integer,nullable=False),Column('state',String(20),nullable=False,index=True),Column('result',JSON,nullable=True),Column('created_at',String(40),nullable=False),Column('lease_until',String(40),nullable=True),Column('worker',String(64),nullable=True))
invites=Table('invitations',M,Column('id',String(64),primary_key=True),Column('plan_id',String(64),ForeignKey('plans.id'),nullable=False),Column('student_id',String(64),ForeignKey('students.id'),nullable=False,index=True),Column('option_id',String(64),nullable=False),Column('session',JSON,nullable=False),Column('footprint',JSON,nullable=False),Column('rsvp',String(20),nullable=False),Column('attendance',String(20),nullable=False),Column('revision',Integer,nullable=False),UniqueConstraint('plan_id','student_id','option_id'))
outbox=Table('notification_outbox',M,Column('id',String(64),primary_key=True),Column('invite_id',String(64),ForeignKey('invitations.id'),nullable=False),Column('kind',String(20),nullable=False),Column('state',String(20),nullable=False),Column('created_at',String(40),nullable=False),UniqueConstraint('invite_id','kind'))
audit_log=Table('audit_log',M,Column('sequence',Integer,primary_key=True,autoincrement=True),Column('actor',String(64),nullable=False),Column('action',String(64),nullable=False),Column('target',String(64),nullable=False),Column('details',JSON,nullable=False),Column('created_at',String(40),nullable=False))

def now():return datetime.now(timezone.utc).isoformat(timespec='microseconds')

def engine_for(url):
    kwargs={'pool_pre_ping':True}
    if url.startswith('sqlite'):
        kwargs['connect_args']={'check_same_thread':False,'timeout':30}
        if ':memory:' in url:kwargs['poolclass']=StaticPool
    engine=create_engine(url,**kwargs)
    if engine.dialect.name=='sqlite':
        @event.listens_for(engine,'connect')
        def sqlite_config(dbapi, _):
            cursor=dbapi.cursor();cursor.execute('PRAGMA foreign_keys=ON');cursor.execute('PRAGMA journal_mode=WAL');cursor.close()
    return engine

def one(conn,table,condition):return conn.execute(select(table).where(condition)).mappings().first()
def many(conn,query):return [dict(r) for r in conn.execute(query).mappings()]

@contextmanager
def write(engine):
    # UPDATE on the single coordination row serializes writes across processes
    # in both supported dialects. Jobs solve outside this transaction.
    with engine.begin() as c:
        c.execute(update(control).where(control.c.id==1).values(lock_sequence=control.c.lock_sequence+1))
        yield c

def bump(c):c.execute(update(control).where(control.c.id==1).values(dataset_revision=control.c.dataset_revision+1))
def log(c,actor,action,target,**details):c.execute(insert(audit_log).values(actor=actor,action=action,target=target,details=details,created_at=now()))

def seed(engine,student_count=1000,institution_count=50):
    M.create_all(engine)
    with engine.begin() as c:
        if one(c,control,control.c.id==1):return
        snap=scenario(42,student_count,institution_count)
        c.execute(insert(control).values(id=1,dataset_revision=1,lock_sequence=0,week_start=snap.week_start.isoformat(),routes=[r.model_dump(mode='json') for r in snap.routes]))
        institution_ids=sorted({s.institution for s in snap.students})
        c.execute(insert(institutions),[{'id':i,'name':f'Demo institution {i[1:]}','active':True} for i in institution_ids])
        c.execute(insert(users),[{'id':'office-demo','name':'Office planner','role':'office','active':True,'external_subject':None},{'id':'admin-demo','name':'System administrator','role':'admin','active':True,'external_subject':None}]+[{'id':s.id,'name':f'Student {s.id[1:]}','role':'student','active':True,'external_subject':None} for s in snap.students])
        c.execute(insert(students),[{'id':s.id,'institution_id':s.institution,'profile':s.model_dump(mode='json'),'revision':1} for s in snap.students])
        c.execute(insert(plans).values(id='demo-plan',title='Weekend community programme',revision=1,options=[o.model_dump(mode='json') for o in snap.options],state='DRAFT',approved_job=None,created_by='office-demo',created_at=now()))
        log(c,'system','synthetic_seed','control',students=len(snap.students),institutions=len(institution_ids))
