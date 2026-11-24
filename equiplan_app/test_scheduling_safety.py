"""Scheduling safety checks with a deterministic Asia/Kolkata clock.

These tests cover API validation, midnight rollover, queued optimization, stale
approval and read-only access to confirmed historical events.
"""
import tempfile
import unittest
from datetime import datetime, date, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import select, func
from equiplan_app.api import create_app
from equiplan_app import db
from equiplan_app.service import run_one

IST = ZoneInfo("Asia/Kolkata")
def clock(day=25,hour=12,minute=0,month=11):
    return datetime(2026,month,day,hour,minute,tzinfo=IST)


class SchedulingSafety(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app("sqlite:///"+self.tmp.name+"/safety.db",
                            demo=True,start_worker=False,student_count=40,institution_count=5)
        self.client=TestClient(self.app)
        self.client.__enter__()
        self.office=self.login("office-demo")
        self.student=self.login("s00-000")
        self.admin=self.login("admin-demo")
        self.freeze=patch("equiplan_app.scheduling_safety.ist_now",return_value=clock())
        self.freeze.start();self.addCleanup(self.freeze.stop)

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.tmp.cleanup()

    def login(self,user):
        r=self.client.post("/api/v1/demo/login",json={"account":user})
        self.assertEqual(r.status_code,200,r.text)
        return {"Authorization":"Bearer "+r.json()["access_token"]}

    def call(self,method,path,auth=None,payload=None,status=200):
        response=self.client.request(method,"/api/v1"+path,headers=auth or {},json=payload)
        self.assertEqual(response.status_code,status,response.text)
        return response.json()

    @staticmethod
    def option(day=5,start=600,end=720,enabled=True):
        return {"id":"safety-option","event":"safety-event","day":day,
                "start":start,"end":end,"city":None,"mode":"online",
                "capacity":20,"resources":[],"institutions":[],"years":[],
                "groups":[],"enabled":enabled}

    def create(self,options,code=201):
        return self.call("POST","/office/plans",self.office,
                         {"title":"Safety schedule","options":options},status=code)

    def jobs(self):
        with self.app.state.engine.connect() as c:
            return c.execute(select(func.count()).select_from(db.jobs)).scalar_one()

    def test_reject_yesterday_and_today_past_time(self):
        for option in (self.option(day=1),self.option(day=2,start=600,end=720)):
            error=self.create([option],422)
            self.assertIn(option["id"],error["detail"])
        self.assertEqual(self.jobs(),0)

    def test_today_future_and_last_day_permitted(self):
        self.assertEqual(self.create([self.option(day=2,start=840,end=960)])["state"],"DRAFT")
        self.assertEqual(self.create([self.option(day=27)])["state"],"DRAFT")

    def test_outside_rolling_window_rejected(self):
        error=self.create([self.option(day=28)],422)
        self.assertIn("outside the active 28-day",error["detail"])
        with patch("equiplan_app.scheduling_safety.ist_now",return_value=clock(day=30,hour=9)):
            self.assertEqual(self.create([self.option(day=33)])["state"],"DRAFT")
            self.create([self.option(day=5)],422)

    def test_ist_midnight_not_utc_date(self):
        with patch("equiplan_app.scheduling_safety.ist_now",
                   return_value=clock(day=26,hour=0,minute=15)):
            self.create([self.option(day=2,start=1430,end=1440)],422)
            self.assertEqual(self.create([self.option(day=3,start=30,end=90)])["state"],"DRAFT")

    def test_server_checks_edits_and_retains_old_draft(self):
        original=self.call("GET","/office/plans",self.office)[0]
        bad=[self.option(day=1)]
        self.call("PUT","/office/plans/demo-plan",self.office,
                  {"expected_revision":1,"title":"Invalid change","options":bad},422)
        still=self.call("GET","/office/plans",self.office)[0]
        self.assertEqual(still["title"],original["title"])
        self.assertEqual(still["revision"],original["revision"])

    def test_disabled_legacy_candidate_can_remain_in_draft(self):
        active=self.option(day=5);active["id"]="future-option"
        p=self.create([self.option(day=1,enabled=False),active])
        self.assertEqual(p["state"],"DRAFT")
        self.call("POST",f"/office/plans/{p['id']}/jobs",self.office,
                  {"expected_revision":1,"policy":"balanced","time_budget_s":10},202)

    def test_reject_optimization_after_event_started(self):
        with patch("equiplan_app.scheduling_safety.ist_now",return_value=clock(day=29,hour=19)):
            before=self.jobs()
            response=self.call("POST","/office/plans/demo-plan/jobs",self.office,
                               {"expected_revision":1,"policy":"balanced"},409)
            self.assertIn("has passed",response["detail"])
            self.assertEqual(self.jobs(),before)

    def test_reject_approval_after_selected_session_expired(self):
        job=self.call("POST","/office/plans/demo-plan/jobs",self.office,
                      {"expected_revision":1,"policy":"balanced","time_budget_s":10},202)
        self.assertTrue(run_one(self.app.state.engine,"worker-safety"))
        finished=self.call("GET",f"/office/jobs/{job['id']}",self.office)
        self.assertEqual(finished["result"]["status"],"PROVEN")
        plan=self.call("GET","/office/plans",self.office)[0]
        by_id={x["id"]:x for x in plan["options"]}
        latest=max(by_id[x]["day"]*1440+by_id[x]["start"] for x in finished["result"]["chosen_options"])
        expired=date(2026,11,23)+timedelta(days=latest//1440)
        moment=datetime.combine(expired,datetime.min.time(),IST)+timedelta(minutes=latest%1440+1)
        with patch("equiplan_app.scheduling_safety.ist_now",return_value=moment):
            response=self.call("POST",f"/office/jobs/{job['id']}/approve",self.office,
                               {"expected_revision":1,
                                "expected_snapshot_hash":job["snapshot_hash"]},409)
            self.assertIn("has passed",response["detail"])
            self.assertEqual(self.call("GET","/office/plans",self.office)[0]["state"],"DRAFT")
            self.assertEqual(self.call("GET","/office/plans/demo-plan/invitations",self.office),[])

    def test_historical_approval_idempotence_and_readability(self):
        job=self.call("POST","/office/plans/demo-plan/jobs",self.office,
                      {"expected_revision":1,"policy":"balanced","time_budget_s":10},202)
        self.assertTrue(run_one(self.app.state.engine,"worker-history"))
        original=self.call("POST",f"/office/jobs/{job['id']}/approve",self.office,
                           {"expected_revision":1,"expected_snapshot_hash":job["snapshot_hash"]})
        self.assertGreater(original["invites_created"],0)
        invitations=self.call("GET","/office/plans/demo-plan/invitations",self.office)
        with patch("equiplan_app.scheduling_safety.ist_now",return_value=clock(day=30,hour=14)):
            repeat=self.call("POST",f"/office/jobs/{job['id']}/approve",self.office,
                             {"expected_revision":1,"expected_snapshot_hash":job["snapshot_hash"]})
            self.assertTrue(repeat["idempotent"])
            self.assertEqual(self.call("GET","/office/plans/demo-plan/invitations",self.office),invitations)

    def test_role_permissions_still_enforced(self):
        self.call("POST","/office/plans",self.student,{"title":"Forbidden",
                  "options":[self.option(day=5)]},403)
        self.call("POST","/office/plans/demo-plan/jobs",self.student,
                  {"expected_revision":1},403)


if __name__=="__main__":
    unittest.main()
