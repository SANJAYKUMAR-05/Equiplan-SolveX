"""Executable regression, exhaustive tiny-case oracle, and API workflow tests."""
from collections import defaultdict
from itertools import combinations, product
from time import perf_counter, sleep
from unittest import TestCase, main
from unittest.mock import patch
from threading import Event

from fastapi.testclient import TestClient
from pydantic import ValidationError

from .api import create_app
from .domain import Snapshot, Student, Option, Route, Weekly, ExceptionDay, Window, Commitment, check, route_table, audit, metrics, POLICIES
from .fixtures import EPOCH, tiny, legacy_snapshot
from .solver import solve, compare_alternative


def student(id='s',institution='i',city='z',**kw):
    return Student(id=id,institution=institution,city=city,year=2,weekly=(Weekly(weekday=5,windows=(Window(start=480,end=1080),)),),**kw)


def option(id='o',event='e',mode='online',city=None,**kw):
    return Option(id=id,event=event,day=5,start=600,end=720,mode=mode,city=city,capacity=kw.pop('capacity',1),**kw)


def snapshot(ss,oo,rr=()):return Snapshot(week_start=EPOCH,students=tuple(ss),options=tuple(oo),routes=tuple(rr))


def score(m,policy):
    if policy=='balanced':return m['min_coverage_bp'],m['allocations'],-m['travel_minutes'],m['unique_students']
    if policy=='local_first':return m['local_count'],-m['travel_minutes'],m['unique_students']
    if policy=='min_travel':return -m['travel_minutes'],m['unique_students']
    return m['unique_students'],


def oracle(snap):
    """Brute force all subsets of feasible assignments, independent of CP-SAT.
    Uses the common domain auditor, not compression, bounds or solver objectives.
    """
    routes=route_table(snap);per_student=[]
    for s in snap.students:
        candidates=[o.id for o in snap.options if check(s,o,routes)[0]=='feasible']
        per_student.append([[(s.id,o) for o in opts] for n in range(len(candidates)+1) for opts in combinations(candidates,n)])
    rows=[]
    for combo in product(*per_student):
        alloc=[a for part in combo for a in part];chosen=sorted({o for _,o in alloc})
        if not audit(snap,chosen,alloc):rows.append(metrics(snap,chosen,alloc))
    return rows


class DomainTests(TestCase):
    def test_unknown(self):
        s=student().model_copy(update={'weekly':()});self.assertEqual(check(s,option(),{})[0],'availability_unknown')
    def test_override(self):
        s=student(exceptions=(ExceptionDay(day=5),));self.assertEqual(check(s,option(),{})[0],'not_full_duration')
    def test_gap_and_adjacent(self):
        s=student().model_copy(update={'weekly':(Weekly(weekday=5,windows=(Window(start=600,end=660),Window(start=661,end=720))),)})
        self.assertEqual(check(s,option(),{})[0],'not_full_duration')
        s=s.model_copy(update={'weekly':(Weekly(weekday=5,windows=(Window(start=600,end=660),Window(start=660,end=720))),)})
        self.assertEqual(check(s,option(),{})[0],'feasible')
    def test_same_city_route_required(self):self.assertEqual(check(student(),option(mode='physical',city='z'),{})[0],'route_unknown')
    def test_asymmetric_cost(self):
        self.assertEqual(check(student(),option(mode='physical',city='z'),{('z','z'):(15,25)})[1][3],40)
    def test_travel_limit(self):self.assertEqual(check(student(),option(mode='physical',city='w'),{('z','w'):(20,100)})[0],'travel_limit')
    def test_travel_window(self):
        s=student().model_copy(update={'weekly':(Weekly(weekday=5,windows=(Window(start=600,end=720),)),)})
        self.assertEqual(check(s,option(mode='physical',city='z'),{('z','z'):(1,0)})[0],'travel_window')
    def test_online_neutral(self):self.assertEqual(check(student(city='x'),option(),{})[0],'feasible')
    def test_commitments(self):self.assertEqual(check(student(commitments=(Commitment(start=5*1440+650,end=5*1440+690),)),option(),{})[0],'existing_commitment')
    def test_targeting(self):self.assertEqual(check(student(groups=('a',)),option(groups=('b',)),{})[0],'ineligible')
    def test_disabled_capacity(self):
        self.assertEqual(check(student(),option(enabled=False),{})[0],'option_disabled');self.assertEqual(check(student(),option(capacity=0),{})[0],'zero_capacity')
    def test_duplicate_student(self):
        with self.assertRaises(ValidationError):snapshot([student(),student()],[option()])
    def test_inconsistent_targeting(self):
        with self.assertRaises(ValidationError):snapshot([student()],[option('a','e',institutions=('i',)),option('b','e',institutions=('j',))])
    def test_canonical_hash(self):
        s=snapshot([student('b'),student('a')],[option('b','b'),option('a','a')]);r=snapshot(list(reversed(s.students)),list(reversed(s.options)))
        self.assertEqual(s.digest(),r.digest())
    def test_audit_unfeasible_and_duplicate(self):
        s=snapshot([student('a'),student('b')],[option()]);self.assertIn('capacity_violation',audit(s,['o'],[('a','o'),('b','o')]));self.assertIn('duplicate_allocation',audit(s,['o'],[('a','o'),('a','o')]))
    def test_unknown_and_invalid_snapshot(self):
        with self.assertRaises(ValidationError):Option(id='a',event='e',day=5,start=700,end=600,capacity=1,mode='online')
        with self.assertRaises(ValidationError):Snapshot(week_start=EPOCH,students=(),options=(),data_classification='real')


class SolverTests(TestCase):
    def test_tiny_oracle(self):
        for seed in range(10):
            snap=tiny(seed);rows=oracle(snap);M=max(m['allocations'] for m in rows)
            for policy in POLICIES:
                with self.subTest(seed=seed,policy=policy):
                    r=solve(snap,policy,5);floor=(95*M+99)//100 if policy=='balanced' else M
                    self.assertIn(r['status'],('PROVEN','NO_FEASIBLE'));self.assertEqual(r['maximum_feasible_allocations'],M);self.assertEqual(r['participation_floor'],floor);self.assertFalse(r['violations'])
                    if M:self.assertEqual(score(r['metrics'],policy),max(score(m,policy) for m in rows if m['allocations']>=floor))
    def test_v01_parity(self):
        s=legacy_snapshot();r=solve(s,'balanced',10)
        self.assertEqual(r['status'],'PROVEN');self.assertEqual(r['maximum_feasible_allocations'],520);self.assertEqual(r['participation_floor'],494)
        self.assertEqual(r['metrics']['min_coverage_bp'],4500);self.assertEqual(r['metrics']['allocations'],520);self.assertEqual(r['metrics']['institutions_reached'],50)
        self.assertGreaterEqual(r['metrics']['unique_students'],519);self.assertFalse(r['violations'])
    def test_fairness_tradeoff_and_counterfactual(self):
        full=(Weekly(weekday=5,windows=(Window(start=500,end=900),)),);sun=Weekly(weekday=6,windows=(Window(start=500,end=900),))
        ss=[Student(id=f'a{i}',institution='a',city='z',year=1,weekly=full+((sun,) if i<17 else ())) for i in range(20)]
        ss += [Student(id=f'b{i}',institution='b',city='z',year=1,weekly=(sun,)) for i in range(2)]
        oo=[option('sat','e',capacity=20),Option(id='sun',event='e',day=6,start=600,end=720,mode='online',capacity=20)]
        s=snapshot(ss,oo);r=solve(s,'balanced',5);self.assertEqual((r['maximum_feasible_allocations'],r['participation_floor'],r['metrics']['allocations'],r['metrics']['min_coverage_bp']),(20,19,19,8500))
        alt=compare_alternative(s,r,'sat');self.assertEqual(alt['reason'],'lower_lexicographic_objective');self.assertEqual(alt['decisive_difference']['objective'],'min_coverage_bp')
    def test_local_first(self):
        s=snapshot([student('a',city='w'),student('b',city='z')],[option(mode='physical',city='z')],[Route(origin='w',destination='z',outbound_minutes=30,return_minutes=35),Route(origin='z',destination='z',outbound_minutes=10,return_minutes=10)])
        r=solve(s,'local_first');self.assertEqual(r['allocations'],[['b','o']]);self.assertEqual(r['metrics']['travel_minutes'],20)
    def test_actual_travel_minimization(self):
        s=snapshot([student('a',city='w'),student('b',city='z')],[option(mode='physical',city='z')],[Route(origin='w',destination='z',outbound_minutes=20,return_minutes=30),Route(origin='z',destination='z',outbound_minutes=10,return_minutes=10)])
        r=solve(s,'min_travel');self.assertEqual(r['status'],'PROVEN');self.assertEqual(r['metrics']['travel_minutes'],20)
    def test_shared_resource_and_student_conflict(self):
        s=snapshot([student()],[option('a','a',resources=('r',)),option('b','b',resources=('r',))]);r=solve(s,'max_participation');self.assertEqual(r['metrics']['allocations'],1);self.assertFalse(r['violations'])
    def test_empty(self):
        s=snapshot([],[]);r=solve(s);self.assertEqual(r['status'],'NO_FEASIBLE');self.assertTrue(r['optimality_proven']);self.assertEqual(r['metrics']['allocations'],0)
    def test_timeout_no_fabrication(self):
        r=solve(tiny(1),time_budget_s=0);self.assertEqual(r['status'],'TIMED_OUT');self.assertFalse(r['optimality_proven']);self.assertIsNone(r['maximum_feasible_allocations']);self.assertEqual(r['allocations'],[])
    def test_individual_fallback(self):
        s=Student(id='s',institution='i',city='z',year=1,weekly=tuple(Weekly(weekday=d,windows=(Window(start=0,end=1440),)) for d in range(7)))
        oo=[Option(id=f'o{i}',event=f'e{i}',day=i,start=600,end=720,mode='online',capacity=1) for i in range(9)]
        r=solve(snapshot([s],oo),'balanced',5);self.assertEqual(r['model']['formulation'],'individual');self.assertEqual(r['metrics']['allocations'],9);self.assertEqual(r['metrics']['unique_students'],1)
    def test_explanations(self):
        s=snapshot([student()],[option('a','a'),option('b','b',enabled=False),option('c','c',capacity=0)]);r=solve(s)
        d={x['option_id']:x for x in r['option_explanations']};self.assertEqual(d['b']['reason'],'option_disabled');self.assertEqual(d['c']['reason'],'zero_capacity');self.assertEqual(d['a']['allocated'],1)


class ApiTests(TestCase):
    def setUp(self):
        self.app=create_app({'office-secret-test':'office','student-secret-test':'student'})
        self.client=TestClient(self.app);self.client.__enter__();self.addCleanup(lambda:self.client.__exit__(None,None,None))
        self.headers={'Authorization':'Bearer office-secret-test'};self.snap=snapshot([student()],[option()]).model_dump(mode='json')
    def put(self,request='plan',rev=0):return self.client.put('/v1/planning-requests/'+request,json={'expected_revision':rev,'snapshot':self.snap},headers=self.headers)
    def start(self,request='plan',rev=1,budget=4):return self.client.post('/v1/planning-requests/'+request+'/jobs',json={'expected_revision':rev,'policy':'balanced','time_budget_s':budget},headers=self.headers)
    def wait(self,j):
        deadline=perf_counter()+6
        while perf_counter()<deadline:
            r=self.client.get('/v1/jobs/'+j,headers=self.headers).json()
            if r['state'] in ('COMPLETED','ERROR'):return r
            sleep(.02)
        self.fail('job timed out in test')
    def approve(self,job,rev,digest):return self.client.post('/v1/jobs/'+job+'/approve',headers=self.headers,json={'expected_revision':rev,'expected_snapshot_hash':digest})
    def test_role_gate(self):
        url='/v1/planning-requests/plan';data={'expected_revision':0,'snapshot':self.snap}
        self.assertEqual(self.client.put(url,json=data).status_code,401)
        self.assertEqual(self.client.put(url,json=data,headers={'Authorization':'Bearer student-secret-test'}).status_code,403)
    def test_approve_and_no_silent_reschedule(self):
        p=self.put().json();j=self.start().json()['job_id'];r=self.wait(j);self.assertEqual(r['result']['status'],'PROVEN')
        self.assertEqual(self.approve(j,1,'0'*64).status_code,409)
        a=self.approve(j,1,p['snapshot_hash']);self.assertEqual(a.status_code,200);self.assertFalse(a.json()['invites_sent'])
        self.assertEqual(self.approve(j,1,p['snapshot_hash']).json()['approval_id'],a.json()['approval_id']);self.assertEqual(self.put(rev=1).status_code,409)
        self.assertEqual(self.start().status_code,409)
    def test_stale_revision(self):
        p=self.put().json();j=self.start().json()['job_id'];self.wait(j);self.assertEqual(self.put(rev=1).status_code,200)
        self.assertEqual(self.approve(j,1,p['snapshot_hash']).status_code,409);self.assertTrue(self.client.get('/v1/jobs/'+j,headers=self.headers).json()['stale'])
    def test_timeout_not_approved(self):
        p=self.put().json();j=self.start(budget=0).json()['job_id'];r=self.wait(j);self.assertEqual(r['result']['status'],'TIMED_OUT');self.assertEqual(self.approve(j,1,p['snapshot_hash']).status_code,409)
    def test_queue_limit(self):
        entered=Event();release=Event();app=create_app({'k':'office'},workers=1,pending_limit=0)
        def blocked(*args,**kw):entered.set();release.wait(3);return solve(*args,**kw)
        with patch('equiplan_v1.api.solve',blocked):
            with TestClient(app) as cli:
                h={'Authorization':'Bearer k'}
                try:
                    self.assertEqual(cli.put('/v1/planning-requests/plan',headers=h,json={'expected_revision':0,'snapshot':self.snap}).status_code,200)
                    self.assertEqual(cli.post('/v1/planning-requests/plan/jobs',headers=h,json={'expected_revision':1}).status_code,202);self.assertTrue(entered.wait(1))
                    self.assertEqual(cli.post('/v1/planning-requests/plan/jobs',headers=h,json={'expected_revision':1}).status_code,429)
                finally: release.set()


if __name__=='__main__':main()
