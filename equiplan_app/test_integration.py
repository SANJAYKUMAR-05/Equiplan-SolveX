import tempfile, unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
from sqlalchemy import select, func
from fastapi.testclient import TestClient
from equiplan_app.api import create_app
from equiplan_app import db
from equiplan_app.service import run_one

class Integration(unittest.TestCase):
    def setUp(self):
        # The synthetic 2026 fixture is independent of the wall clock.
        self._scheduling_clock=patch('equiplan_app.scheduling_safety.ist_now',return_value=datetime(2026,11,25,12,0,tzinfo=ZoneInfo('Asia/Kolkata')))
        self._scheduling_clock.start();self.addCleanup(self._scheduling_clock.stop)
        self.tmp=tempfile.TemporaryDirectory();self.url='sqlite:///'+self.tmp.name+'/test.db';self.start()
    def start(self):
        self.app=create_app(self.url,demo=True,start_worker=False,student_count=40,institution_count=5);self.client=TestClient(self.app);self.client.__enter__()
        self.office=self.login('office-demo');self.admin=self.login('admin-demo');self.student=self.login('s00-000')
    def tearDown(self):self.client.__exit__(None,None,None);self.tmp.cleanup()
    def login(self,id):
        r=self.client.post('/api/v1/demo/login',json={'account':id});self.assertEqual(r.status_code,200,r.text);return {'Authorization':'Bearer '+r.json()['access_token']}
    def call(self,method,path,role,body=None,status=200):
        r=self.client.request(method,'/api/v1'+path,headers=role or {},json=body);self.assertEqual(r.status_code,status,r.text);return r.json()
    def plan(self):return self.call('GET','/office/plans',self.office)[0]
    def optimize(self,pid='demo-plan',revision=1):
        job=self.call('POST',f'/office/plans/{pid}/jobs',self.office,{'expected_revision':revision,'policy':'balanced','time_budget_s':10},202)
        self.assertTrue(run_one(self.app.state.engine,'test-worker'))
        result=self.call('GET',f'/office/jobs/{job["id"]}',self.office);self.assertEqual(result['state'],'COMPLETED');self.assertEqual(result['result']['status'],'PROVEN',result['result']);self.assertFalse(result['result']['violations']);return result
    def approval(self,j,status=200):return self.call('POST',f'/office/jobs/{j["id"]}/approve',self.office,{'expected_revision':j['plan_revision'],'expected_snapshot_hash':j['snapshot_hash']},status)
    def change_availability(self):
        a=self.call('GET','/student/availability',self.student)
        self.call('PUT','/student/availability',self.student,{'expected_revision':a['revision'],'weekly':[{'weekday':5,'windows':[{'start':480,'end':1080}]}],'exceptions':[]})
    def test_role_boundaries(self):
        self.call('GET','/me',None,status=401);self.call('GET','/office/plans',self.student,status=403);self.call('GET','/admin/users',self.office,status=403);self.call('GET','/student/availability',self.admin,status=403)
        self.call('POST','/office/plans/demo-plan/jobs',self.student,{'expected_revision':1},status=403)
        self.call('GET','/office/availability',self.office)
    def test_unknown_and_explicit_unavailable(self):
        a=self.call('GET','/student/availability',self.student);body={'expected_revision':a['revision'],'weekly':[{'weekday':5,'windows':[]}],'exceptions':[{'day':5,'windows':[{'start':540,'end':780}]}]}
        self.call('PUT','/student/availability',self.student,body);new=self.call('GET','/student/availability',self.student)
        self.assertEqual(new['profile']['weekly'],[{'weekday':5,'windows':[]}]);self.assertEqual(new['profile']['exceptions'][0]['day'],5)
        self.call('PUT','/student/availability',self.student,body,status=409)
    def test_end_to_end_approval_rsvp_attendance(self):
        self.change_availability();job=self.optimize();before=self.call('GET','/office/plans/demo-plan/invitations',self.office);self.assertEqual(before,[])
        a=self.approval(job);count=a['invites_created'];self.assertGreater(count,0);self.assertEqual(count,job['result']['metrics']['allocations']);self.assertEqual(a['external_messages_sent'],0)
        self.assertTrue(self.approval(job)['idempotent']);rows=self.call('GET','/office/plans/demo-plan/invitations',self.office);self.assertEqual(len(rows),count)
        i=rows[0];owner=self.login(i['student_id']);own=self.call('GET','/student/invitations',owner);self.assertTrue(all(x['student_id']==i['student_id'] for x in own))
        other=next(x for x in ['s00-000','s01-000','s02-000'] if x!=i['student_id']);other_auth=self.login(other)
        self.call('PATCH',f'/student/invitations/{i["id"]}/rsvp',other_auth,{'expected_revision':1,'rsvp':'ACCEPTED'},status=404)
        self.call('PATCH',f'/student/invitations/{i["id"]}/rsvp',owner,{'expected_revision':1,'rsvp':'ACCEPTED'})
        self.call('PATCH',f'/office/invitations/{i["id"]}/attendance',owner,{'expected_revision':2,'attendance':'PRESENT'},status=403)
        self.call('PATCH',f'/office/invitations/{i["id"]}/attendance',self.office,{'expected_revision':2,'attendance':'PRESENT'})
        updated=next(x for x in self.call('GET','/student/invitations',owner) if x['id']==i['id']);self.assertEqual((updated['rsvp'],updated['attendance']),('ACCEPTED','PRESENT'))
        notices=self.call('GET','/admin/outbox',self.admin);self.assertEqual(notices['counts'][0]['count'],count)
        self.assertEqual(self.call('POST','/office/plans/demo-plan/reminders',self.office)['queued'],count-1)
        self.assertEqual(self.call('POST','/office/plans/demo-plan/reminders',self.office)['queued'],0)
        self.assertEqual(self.call('GET','/office/plans',self.office)[0]['state'],'CONFIRMED')
    def test_confirmed_attendance_list_filters_rsvp_not_actual_attendance(self):
        job=self.optimize();self.approval(job)
        rows=self.call('GET','/office/plans/demo-plan/invitations',self.office)
        first,second=rows[:2]
        self.call('PATCH',f"/student/invitations/{first['id']}/rsvp",self.login(first['student_id']),{'expected_revision':first['revision'],'rsvp':'ACCEPTED'})
        self.call('PATCH',f"/student/invitations/{second['id']}/rsvp",self.login(second['student_id']),{'expected_revision':second['revision'],'rsvp':'DECLINED'})
        accepted=self.call('GET','/office/plans/demo-plan/invitations?rsvp=ACCEPTED',self.office)
        self.assertEqual([i['id'] for i in accepted],[first['id']])
        self.assertEqual(accepted[0]['attendance'],'UNRECORDED')
        declined=self.call('GET','/office/plans/demo-plan/invitations?rsvp=DECLINED',self.office)
        self.assertEqual([i['id'] for i in declined],[second['id']])
        self.assertEqual(len(self.call('GET','/office/plans/demo-plan/invitations?rsvp=PENDING',self.office)),len(rows)-2)
        self.call('GET','/office/plans/demo-plan/invitations?rsvp=ACCEPTED',self.student,status=403)
        self.call('GET','/office/plans/demo-plan/invitations?rsvp=UNKNOWN',self.office,status=422)

    def test_stale_on_student_edit(self):
        j=self.optimize();self.change_availability();self.approval(j,409);self.assertTrue(self.call('GET',f'/office/jobs/{j["id"]}',self.office)['stale'])
        self.assertEqual(self.call('GET','/office/plans/demo-plan/invitations',self.office),[])
    def test_stale_on_plan_edit(self):
        j=self.optimize();p=self.plan();self.call('PUT','/office/plans/demo-plan',self.office,{'expected_revision':1,'title':'Revised','options':p['options']});self.approval(j,409)
    def test_cross_plan_resources_and_approval_race(self):
        p=self.plan();p2=self.call('POST','/office/plans',self.office,{'title':'Competing plan','options':p['options']},201)
        a=self.optimize();b=self.optimize(p2['id']);self.approval(a);self.approval(b,409)
        fresh=self.call('POST',f'/office/plans/{p2["id"]}/jobs',self.office,{'expected_revision':1},202);self.assertTrue(run_one(self.app.state.engine,'test-worker'))
        with self.app.state.engine.connect() as c:
            row=db.one(c,db.jobs,db.jobs.c.id==fresh['id']);snap=row['snapshot'];used={o['id'] for o in p['options'] if o['id'] in a['result']['chosen_options']}
            self.assertTrue(all(not o['enabled'] for o in snap['options'] if o['id'] in used and o['resources']))
            self.assertTrue(any(len(s['commitments'])>len(db.one(c,db.students,db.students.c.id==s['id'])['profile']['commitments']) for s in snap['students']))
    def test_cancel_releases_resources_and_retains_audit(self):
        j=self.optimize();count=self.approval(j)['invites_created'];self.call('POST','/office/plans/demo-plan/cancel',self.office,{'expected_revision':1});p=self.plan();self.assertEqual(p['state'],'CANCELLED');self.assertEqual(p['invite_count'],count)
        kinds={x['kind']:x['count'] for x in self.call('GET','/admin/outbox',self.admin)['counts']};self.assertEqual(kinds['CANCELLATION'],count)
    def test_persistent_restart(self):
        j=self.optimize();self.approval(j);self.client.__exit__(None,None,None);self.start();p=self.plan();self.assertEqual(p['state'],'CONFIRMED');self.assertGreater(p['invite_count'],0);self.assertEqual(self.call('GET',f'/office/jobs/{j["id"]}',self.office)['result']['status'],'PROVEN')
    def test_queue_limit_and_admin_deactivation(self):
        for _ in range(4):self.call('POST','/office/plans/demo-plan/jobs',self.office,{'expected_revision':1},202)
        self.call('POST','/office/plans/demo-plan/jobs',self.office,{'expected_revision':1},429)
        self.call('PATCH','/admin/users/s00-000',self.admin,{'active':False});self.call('GET','/me',self.student,status=403)
        self.call('PATCH','/admin/users/admin-demo',self.admin,{'active':False},status=409)
    def test_draft_validation(self):
        p=self.plan();options=p['options'];options[0]['institutions']=['missing'];self.call('POST','/office/plans',self.office,{'title':'Bad target','options':options},422)

if __name__=='__main__':unittest.main()
