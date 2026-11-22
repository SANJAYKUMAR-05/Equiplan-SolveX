"""Reproducible synthetic fixtures. No actual institution or student identities."""
from datetime import date
import random

from .domain import Snapshot, Student, Option, Route, Weekly, ExceptionDay, Commitment, Window

EPOCH=date(2026,11,23)


def legacy_snapshot():
    # Reproduce the exact v0.1 fixture, retaining its synthetic travel assumption.
    from equiplan_poc import synthetic
    students,options,matrix=synthetic(42)
    cities=sorted({s.city for s in students}|{o.city for o in options if o.mode=='physical'})
    return Snapshot(week_start=EPOCH,
        students=tuple(Student(id=s.id,institution=s.institution,city=s.city,year=s.year,active=s.active,groups=s.groups,travel_limit_minutes=s.travel_limit,
            weekly=tuple(Weekly(weekday=d,windows=tuple(Window(start=a,end=b) for a,b in ws)) for d,ws in s.weekly.items()),
            exceptions=tuple(ExceptionDay(day=d,windows=tuple(Window(start=a,end=b) for a,b in ws)) for d,ws in s.exceptions.items()),
            commitments=tuple(Commitment(start=a,end=b) for a,b in s.commitments)) for s in students),
        options=tuple(Option(id=o.id,event=o.event,day=o.day,start=o.start,end=o.end,city=o.city if o.mode=='physical' else None,mode=o.mode,capacity=o.capacity,resources=o.resources,institutions=o.institutions,years=o.years,groups=o.groups,enabled=o.enabled) for o in options),
        routes=tuple(Route(origin=a,destination=b,outbound_minutes=0 if a==b else matrix[a,b],return_minutes=0 if a==b else matrix[a,b]) for a in cities for b in cities if a==b or (a,b) in matrix))


def scenario(seed,students_count=1000,institutions=50):
    """Skewed sizes, sparse/missing availability, realistic *synthetic* travel,
    asymmetric routes, multiple alternatives and shared-resource pressure.
    """
    rng=random.Random(seed);zones=[f'zone-{i}' for i in range(5)]
    sizes=[min(3,students_count//institutions)]*institutions
    for _ in range(students_count-sum(sizes)):sizes[rng.choices(range(institutions),weights=[1+i%9 for i in range(institutions)])[0]]+=1
    routes=[]
    for i,a in enumerate(zones):
        for j,b in enumerate(zones):
            if i!=j and rng.random()<.14:continue
            minutes=15 if i==j else 30+abs(i-j)*30
            routes.append(Route(origin=a,destination=b,outbound_minutes=minutes,return_minutes=minutes+(5 if (i+j)%2 else 0)))
    st=[]
    for i,n in enumerate(sizes):
        for j in range(n):
            weekly=[];exceptions=[];commitments=[]
            for day in (5,6):
                p=rng.random()
                if p<.06:continue
                wins=() if p<.10 else ((540,780),) if p<.26 else ((780,1080),) if p<.42 else ((480,1080),)
                weekly.append(Weekly(weekday=day,windows=tuple(Window(start=a,end=b) for a,b in wins)))
            if rng.random()<.09:exceptions.append(ExceptionDay(day=5,windows=()))
            if rng.random()<.08:commitments.append(Commitment(start=5*1440+640,end=5*1440+710))
            st.append(Student(id=f's{i:02d}-{j:03d}',institution=f'i{i:02d}',city=zones[i%5],year=1+j%4,weekly=tuple(weekly),exceptions=tuple(exceptions),commitments=tuple(commitments),travel_limit_minutes=rng.choice((45,90,150)),groups=(f'g{j%3}',)))
    # Four requested sessions, only one option per event, conflict in mentor resource.
    cap=lambda value:max(1,round(value*students_count/1000))
    opts=(Option(id='a1',event='a',day=5,start=600,end=720,mode='physical',city=zones[0],capacity=cap(100),resources=('hall0','mentor-a')),
          Option(id='a2',event='a',day=6,start=840,end=960,mode='physical',city=zones[1],capacity=cap(100),resources=('hall1','mentor-a')),
          Option(id='b1',event='b',day=5,start=600,end=720,mode='online',capacity=cap(180),resources=('mentor-b',)),
          Option(id='b2',event='b',day=6,start=840,end=960,mode='online',capacity=cap(180),resources=('mentor-b',)),
          Option(id='c1',event='c',day=5,start=600,end=720,mode='online',capacity=cap(130),resources=('mentor-b',)),
          Option(id='c2',event='c',day=6,start=600,end=720,mode='online',capacity=cap(130),resources=('mentor-b',)),
          Option(id='d1',event='d',day=5,start=840,end=960,mode='physical',city=zones[2],capacity=cap(65),resources=('hall2','mentor-a')),
          Option(id='d2',event='d',day=6,start=840,end=960,mode='physical',city=zones[1],capacity=cap(65),resources=('hall1','mentor-a')))
    return Snapshot(week_start=EPOCH,students=tuple(st),options=opts,routes=tuple(routes))


def tiny(seed):
    rng=random.Random(seed);st=[]
    for i in range(4):
        weekly=[]
        for day in (5,6):
            if rng.randrange(4)>0:weekly.append(Weekly(weekday=day,windows=(Window(start=480,end=900 if rng.randrange(3) else 690),)))
        st.append(Student(id=f's{i}',institution='i0' if i<3 else 'i1',city=f'z{i%2}',year=1,weekly=tuple(weekly),travel_limit_minutes=90))
    opts=(Option(id='a0',event='a',day=5,start=600,end=720,mode='physical',city='z0',capacity=2,resources=('room',)),
          Option(id='a1',event='a',day=6,start=600,end=720,mode='online',capacity=2,resources=('mentor',)),
          Option(id='b0',event='b',day=5,start=660,end=780,mode='online',capacity=2,resources=('room',)),
          Option(id='b1',event='b',day=6,start=730,end=790,mode='physical',city='z1',capacity=2,resources=('mentor',)))
    routes=tuple(Route(origin=a,destination=b,outbound_minutes=10 if a==b else 60,return_minutes=15 if a==b else 70) for a in ('z0','z1') for b in ('z0','z1'))
    return Snapshot(week_start=EPOCH,students=tuple(st),options=opts,routes=routes)
