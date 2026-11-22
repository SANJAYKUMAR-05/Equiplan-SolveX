"""EquiPlan research POC v0.1: synthetic only, Python 3 + scipy MILP.

Run: python equiplan_poc.py
The output is a reproducible benchmark, not actual attendance evidence.
"""
from dataclasses import dataclass
from collections import defaultdict, Counter
from itertools import combinations
from time import perf_counter
import json
import random
import sys
import unittest

import numpy as np
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix

VERSION = 'equiplan-poc/0.1'
DAY = 1440


@dataclass(frozen=True)
class Student:
    id: str
    institution: str
    city: str
    year: int
    weekly: dict  # weekday -> explicit available intervals (minutes)
    exceptions: dict  # day index -> replacement intervals (empty = unavailable)
    travel_limit: int = 90
    commitments: tuple = ()  # absolute minutes
    active: bool = True
    groups: tuple = ()


@dataclass(frozen=True)
class Option:
    id: str
    event: str
    day: int
    start: int
    end: int
    city: str
    mode: str
    capacity: int
    resources: tuple
    institutions: tuple = ()
    years: tuple = ()
    enabled: bool = True
    groups: tuple = ()


def travel(s, o, matrix):
    if o.mode == 'online' or s.city == o.city:
        return 0
    return matrix.get((s.city, o.city))  # unknown route is not feasible


def eligible(s, o):
    return s.active and (not o.institutions or s.institution in o.institutions) and (not o.years or s.year in o.years) and (not o.groups or bool(set(s.groups)&set(o.groups)))


def interval(s, o, matrix):
    t = travel(s, o, matrix)
    if t is None:
        raise ValueError('Unknown travel')
    return (o.day * DAY + o.start - t, o.day * DAY + o.end + t)


def overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def covers(windows, begin, end):
    # Merge adjacent/overlapping intervals, never bridge a gap.
    cursor = begin
    for a, b in sorted(windows):
        if a <= cursor < b:
            cursor = b
        if cursor >= end:
            return True
    return False


def reason(s, o, matrix, level=2):
    if o.mode not in ('physical','online') or not (0<=o.start<o.end<=DAY):
        return 'invalid_option'
    if not o.enabled or o.capacity <= 0 or not eligible(s, o):
        return 'ineligible_or_disabled'
    windows = s.exceptions.get(o.day, s.weekly.get(o.day % 7))
    if windows is None:
        return 'availability_unknown'
    if level == 0:
        return 'ok' if any(overlap((o.start, o.end), w) for w in windows) else 'no_overlap'
    if not covers(windows, o.start, o.end):
        return 'not_full_duration'
    if level == 1:
        return 'ok'
    t = travel(s, o, matrix)
    if t is None:
        return 'route_unknown'
    if t > s.travel_limit:
        return 'travel_limit'
    if not covers(windows, o.start - t, o.end + t):
        return 'travel_window'
    if any(overlap(interval(s, o, matrix), c) for c in s.commitments):
        return 'existing_commitment'
    return 'ok'


def resource_conflict(a, b):
    return bool(set(a.resources) & set(b.resources)) and overlap((a.day*DAY+a.start, a.day*DAY+a.end), (b.day*DAY+b.start, b.day*DAY+b.end))


def audit(students, options, assignments, chosen, matrix):
    sm, om = {s.id:s for s in students}, {o.id:o for o in options}
    errors = []
    if len(chosen) != len(set(chosen)) or len({om[o].event for o in chosen}) != len(chosen):
        errors.append('multiple options per event')
    if any(not om[o].enabled or om[o].capacity <= 0 for o in chosen):
        errors.append('disabled option')
    if len(set(assignments)) != len(assignments):
        errors.append('duplicate allocation')
    for a, b in combinations(chosen, 2):
        if resource_conflict(om[a], om[b]): errors.append('resource overlap')
    by_s, by_o = defaultdict(list), Counter()
    for sid, oid in assignments:
        if oid not in chosen: errors.append('unselected option')
        if reason(sm[sid], om[oid], matrix) != 'ok': errors.append('infeasible allocation')
        by_s[sid].append(om[oid]); by_o[oid] += 1
    for oid, count in by_o.items():
        if count > om[oid].capacity: errors.append('capacity')
    for sid, opts in by_s.items():
        if any(overlap(interval(sm[sid], a, matrix), interval(sm[sid], b, matrix)) for a,b in combinations(opts,2)):
            errors.append('student conflict')
    return errors


def demographics(students, options):
    return Counter(s.institution for s in students if any(eligible(s,o) and o.enabled and o.capacity > 0 for o in options))


def metrics(students, options, chosen, assignments, matrix):
    sm, om = {s.id:s for s in students}, {o.id:o for o in options}
    reached = set(s for s,_ in assignments)
    denominator = demographics(students, options)
    counts = Counter(sm[s].institution for s in reached)
    coverage = {i:counts[i]/n for i,n in sorted(denominator.items())}
    return dict(chosen=chosen, allocations=len(assignments), unique_students=len(reached),
                min_institution_coverage=min(coverage.values(), default=0),
                mean_institution_coverage=sum(coverage.values())/max(1,len(coverage)),
                institutions_reached=sum(x>0 for x in coverage.values()),
                travel_minutes=sum(2*travel(sm[s],om[o],matrix) for s,o in assignments),
                local_physical_allocations=sum(om[o].mode!='online' and sm[s].city==om[o].city for s,o in assignments),
                violations=audit(students, options, assignments, chosen, matrix))


def baseline(students, options, matrix, level):
    """Provisional B0 overlap counts, B1 full duration, B2 feasible count.
    All use the same safe greedy allocator for comparable feasible outputs.
    """
    chosen, assignments, by_s = [], [], defaultdict(list)
    for event in sorted({o.event for o in options}):
        ranked = sorted((o for o in options if o.event==event and o.enabled and o.capacity>0),
                        key=lambda o:(-sum(reason(s,o,matrix,level)=='ok' for s in students),o.id))
        for o in ranked:
            if any(resource_conflict(o,x) for x in chosen): continue
            chosen.append(o)
            feasible = [s for s in students if reason(s,o,matrix)=='ok' and not any(overlap(interval(s,o,matrix),interval(s,x,matrix)) for x in by_s[s.id])]
            for s in sorted(feasible,key=lambda s:s.id)[:o.capacity]:
                assignments.append((s.id,o.id)); by_s[s.id].append(o)
            break
    return [o.id for o in chosen], assignments


class Model:
    def __init__(self, students, options, matrix):
        self.students=sorted(students,key=lambda s:s.id); self.options=sorted(options,key=lambda o:o.id); self.matrix=matrix
        self.names=[]; self.rows=[]; self.low=[]; self.high=[]; self.ub=[]
        self.y={o.id:self.var(('option',o.id),int(o.enabled and o.capacity>0)) for o in self.options}
        self.x={(s.id,o.id):self.var(('allocation',s.id,o.id)) for s in self.students for o in self.options if reason(s,o,matrix)=='ok'}
        self.u={s.id:self.var(('reached',s.id)) for s in self.students if any(eligible(s,o) and o.enabled and o.capacity>0 for o in self.options)}
        self.q=self.var(('fairness_basis_points',),10000)
        for event in sorted({o.event for o in self.options}):
            self.add({self.y[o.id]:1 for o in self.options if o.event==event},hi=1)
        for o in self.options:
            terms={idx:1 for (sid,oid),idx in self.x.items() if oid==o.id}
            # Individual linking remains needed even when capacity is large.
            for idx in terms: self.add({idx:1,self.y[o.id]:-1},hi=0)
            self.add(terms | {self.y[o.id]:-o.capacity},hi=0)
        for a,b in combinations(self.options,2):
            if resource_conflict(a,b): self.add({self.y[a.id]:1,self.y[b.id]:1},hi=1)
        for s in self.students:
            opts=[o for o in self.options if (s.id,o.id) in self.x]
            for a,b in combinations(opts,2):
                if overlap(interval(s,a,matrix),interval(s,b,matrix)):
                    self.add({self.x[s.id,a.id]:1,self.x[s.id,b.id]:1},hi=1)
            if s.id in self.u:
                u=self.u[s.id]; idxs=[self.x[s.id,o.id] for o in opts]
                self.add({i:-1 for i in idxs}|{u:1},hi=0)
                for i in idxs: self.add({i:1,u:-1},hi=0)
        for inst,n in demographics(self.students,self.options).items():
            self.add({self.u[s.id]:10000 for s in self.students if s.institution==inst and s.id in self.u}|{self.q:-n},lo=0)

    def var(self,name,upper=1):
        idx=len(self.names); self.names.append(name); self.ub.append(upper); return idx

    def add(self,terms,lo=-np.inf,hi=np.inf):
        self.rows.append(terms); self.low.append(lo); self.high.append(hi)

    def solve(self,obj):
        k=len(self.names); c=np.zeros(k)
        for idx,val in obj.items(): c[idx]=val
        ri,ci,values=[],[],[]
        for r,terms in enumerate(self.rows):
            for i,v in terms.items(): ri.append(r);ci.append(i);values.append(v)
        a=coo_matrix((values,(ri,ci)),shape=(len(self.rows),k)).tocsc()
        result=milp(c,integrality=np.ones(k),bounds=Bounds(np.zeros(k),self.ub),constraints=LinearConstraint(a,self.low,self.high),options={'time_limit':45,'mip_rel_gap':0})
        if result.status!=0: raise RuntimeError(f'Optimization not proven optimal: {result.message}')
        return np.rint(result.x).astype(int)

    def extract(self,v):
        return [o for o,i in self.y.items() if v[i]], [pair for pair,i in self.x.items() if v[i]]


def optimize(students, options, matrix, policy):
    m=Model(students,options,matrix)
    max_obj={i:-1 for i in m.x.values()}
    v=m.solve(max_obj); optimum=int(sum(v[i] for i in m.x.values()))
    floor=(95*optimum+99)//100 if policy=='balanced' else optimum
    m.add({i:1 for i in m.x.values()},lo=floor)
    if policy=='balanced':
        v=m.solve({m.q:-1}); fairness=int(v[m.q]);m.add({m.q:1},lo=fairness)
        v=m.solve(max_obj); m.add({i:1 for i in m.x.values()},lo=sum(v[i] for i in m.x.values()))
    sm={s.id:s for s in students};om={o.id:o for o in options}
    if policy=='local_first':
        # Local preference only applies to physical sessions, not remote attendance.
        local={i:-1 for (sid,oid),i in m.x.items() if om[oid].mode!='online' and sm[sid].city==om[oid].city}
        v=m.solve(local); m.add({i:-w for i,w in local.items()},lo=sum(v[i] for i in local))
    if policy in ('balanced','local_first','min_travel'):
        v=m.solve({i:2*travel(sm[sid],om[oid],matrix) for (sid,oid),i in m.x.items()})
    chosen, assignments=m.extract(v)
    # Drop unused suggestions; no pending recommendation needs an empty session.
    used={oid for _,oid in assignments}
    return [o for o in chosen if o in used], assignments, optimum, floor


def synthetic(seed=42):
    rng=random.Random(seed); cities=['Chennai','Coimbatore','Madurai','Salem','Tiruchirappalli']
    matrix={(a,b):180 for a in cities for b in cities if a!=b}
    students=[]
    # Unequal availability by institution, and IDs grouped to expose greedy bias.
    for i in range(50):
        for j in range(20):
            city=cities[i%5]; weekly={}; exceptions={}
            for d in (5,6):
                p=rng.random()
                if p<.08: continue
                weekly[d]=[(540,780)] if p<.35 else [(540,1080)] if p<.82 else [(780,1080)]
            if rng.random()<.10: exceptions[5]=[]
            students.append(Student(f'S{i:02d}-{j:02d}',f'I{i:02d}',city,1+j%4,weekly,exceptions))
    opts=[Option('A1','A',5,600,720,'Chennai','physical',120,('hall-C',)),
          Option('A2','A',6,840,960,'Coimbatore','physical',120,('hall-K',)),
          Option('B1','B',5,600,720,'','online',220,('mentor-1',)),
          Option('B2','B',6,840,960,'','online',220,('mentor-1',)),
          Option('C1','C',5,600,720,'','online',180,('mentor-1',)),
          Option('C2','C',6,600,720,'','online',180,('mentor-1',))]
    return students,opts,matrix


class Checks(unittest.TestCase):
    def setUp(self):
        self.s=Student('s','i','A',2,{5:[(540,900)]},{})
        self.o=Option('a','e',5,600,720,'A','physical',1,('room',))
        self.m={('A','B'):120}
    def test_unknown(self): self.assertEqual(reason(Student('s','i','A',2,{},{}),self.o,self.m),'availability_unknown')
    def test_override(self): self.assertNotEqual(reason(Student('s','i','A',2,{5:[(540,900)]},{5:[]}),self.o,self.m),'ok')
    def test_partial(self): self.assertEqual(reason(Student('s','i','A',2,{5:[(600,660)]},{}),self.o,self.m),'not_full_duration')
    def test_adjacent_windows(self): self.assertTrue(covers([(600,660),(660,720)],600,720))
    def test_gap(self): self.assertFalse(covers([(600,660),(661,720)],600,720))
    def test_travel_limit(self): self.assertEqual(reason(self.s,Option('b','e',5,600,720,'B','physical',1,()),self.m),'travel_limit')
    def test_unknown_route(self): self.assertEqual(reason(self.s,Option('b','e',5,600,720,'C','physical',1,()),self.m),'route_unknown')
    def test_online_neutrality(self): self.assertEqual(reason(self.s,Option('b','e',5,600,720,'C','online',1,()),self.m),'ok')
    def test_travel_window(self): self.assertEqual(reason(self.s,Option('b','e',5,600,720,'C','physical',1,()),{('A','C'):75}),'travel_window')
    def test_eligibility(self): self.assertEqual(reason(self.s,Option('b','e',5,600,720,'A','physical',1,(),years=(1,)),self.m),'ineligible_or_disabled')
    def test_group_eligibility(self): self.assertEqual(reason(self.s,Option('b','e',5,600,720,'A','physical',1,(),groups=('g',)),self.m),'ineligible_or_disabled')
    def test_commitment(self): self.assertEqual(reason(Student('s','i','A',2,self.s.weekly,{},commitments=((5*DAY+650,5*DAY+700),)),self.o,self.m),'existing_commitment')
    def test_capacity(self):
        s2=Student('t','i','A',2,self.s.weekly,{})
        self.assertIn('capacity',audit([self.s,s2],[self.o],[('s','a'),('t','a')],['a'],self.m))
    def test_conflicts(self):
        o2=Option('b','f',5,650,750,'A','physical',1,('room',))
        e=audit([self.s],[self.o,o2],[('s','a'),('s','b')],['a','b'],self.m)
        self.assertIn('resource overlap',e); self.assertIn('student conflict',e)
    def test_fairness(self):
        ss=[Student(f's{i}', 'large' if i<4 else 'small','A',2,self.s.weekly,{}) for i in range(6)]
        o=Option('a','e',5,600,720,'A','physical',4,())
        chosen, assignments, optimum, floor=optimize(ss,[o],self.m,'balanced')
        self.assertEqual(optimum,4); self.assertEqual(floor,4)
        self.assertEqual(metrics(ss,[o],chosen,assignments,self.m)['min_institution_coverage'],.5)
    def test_no_feasible(self):
        s=Student('s','i','A',2,{},{}); ch,a,opt,f=optimize([s],[self.o],self.m,'balanced')
        self.assertEqual((ch,a,opt,f),([],[],0,0))
    def test_fairness_floor_tradeoff(self):
        ss=[Student(f'a{i}','A','A',2,{5:[(540,900)], **({6:[(540,900)]} if i<17 else {})},{}) for i in range(20)]
        ss += [Student(f'b{i}','B','B',2,{6:[(540,900)]},{}) for i in range(2)]
        os=[Option('sat','event',5,600,720,'','online',20,()),Option('sun','event',6,600,720,'','online',20,())]
        ch,a,opt,f=optimize(ss,os,{},'balanced')
        self.assertEqual((ch,len(a),opt,f),(['sun'],19,20,19))
        self.assertEqual(metrics(ss,os,ch,a,{})['min_institution_coverage'],.85)
    def test_local_priority(self):
        ss=[Student('a','i','B',2,{5:[(480,900)]},{}),Student('z','i','A',2,self.s.weekly,{})]
        ch,a,opt,f=optimize(ss,[self.o],{('B','A'):30},'local_first')
        self.assertEqual(a,[('z','a')]); self.assertEqual(opt,1)
    def test_solver_resource_and_student_conflicts(self):
        o2=Option('b','f',5,650,750,'A','physical',1,('room',))
        ch,a,opt,f=optimize([self.s],[self.o,o2],{},'max_participation')
        self.assertEqual(opt,1);self.assertFalse(audit([self.s],[self.o,o2],a,ch,{}))
    def test_baseline_ranking_counterexample(self):
        ss=[Student(f'p{i}','I','A',2,{5:[(600,630)]},{}) for i in range(8)]
        ss += [Student(f'r{i}','I','A',2,{5:[(720,840)]},{}) for i in range(6)]
        ss += [Student(f'f{i}','I','A',2,{5:[(840,960)]},{}) for i in range(4)]
        os=[Option('partial','e',5,600,720,'','online',20,()),Option('remote','e',5,720,840,'B','physical',20,()),Option('feasible','e',5,840,960,'','online',20,())]
        self.assertEqual([baseline(ss,os,self.m,l)[0] for l in range(3)],[['partial'],['remote'],['feasible']])
        self.assertEqual([len(baseline(ss,os,self.m,l)[1]) for l in range(3)],[0,0,4])


def main():
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    if not result.wasSuccessful(): raise SystemExit(1)
    ss,oo,matrix=synthetic(); rows=[]
    for level in range(3):
        start=perf_counter(); ch,a=baseline(ss,oo,matrix,level); row=metrics(ss,oo,ch,a,matrix); row.update(method=f'B{level}',seconds=round(perf_counter()-start,3));rows.append(row); print(json.dumps(row),file=sys.stderr,flush=True)
    for policy in ('max_participation','local_first','balanced','min_travel'):
        start=perf_counter();ch,a,opt,floor=optimize(ss,oo,matrix,policy); row=metrics(ss,oo,ch,a,matrix); row.update(method=policy,seconds=round(perf_counter()-start,3),maximum=opt,floor=floor);rows.append(row); print(json.dumps(row),file=sys.stderr,flush=True)
    assert all(not r['violations'] for r in rows)
    assert rows[5]['allocations']>=rows[5]['floor']
    print(json.dumps(dict(version=VERSION,seed=42,students=len(ss),institutions=50,events=3,options=len(oo),unit_tests=result.testsRun,results=rows),indent=2))


if __name__=='__main__': main()
