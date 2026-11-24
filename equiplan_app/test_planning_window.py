"""Time-jump regression: rolling date window must never rebase persisted records."""
from datetime import date, datetime
from unittest import TestCase
from zoneinfo import ZoneInfo
from unittest.mock import patch
import tempfile

from fastapi.testclient import TestClient
from sqlalchemy import select

from equiplan_app.api import create_app
from equiplan_app import db
from equiplan_app.service import run_one
from equiplan_app.planning_window import planning_window
from equiplan_v1.domain import Student, Option, Snapshot


class MovingWindow(TestCase):
    def setUp(self):
        self._scheduling_clock=patch('equiplan_app.scheduling_safety.ist_now',return_value=datetime(2026,11,25,12,0,tzinfo=ZoneInfo('Asia/Kolkata')))
        self._scheduling_clock.start();self.addCleanup(self._scheduling_clock.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app("sqlite:///" + self.tmp.name + "/window.db",
                              demo=True, start_worker=False, student_count=40, institution_count=5)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.student = self.login("s00-000")
        self.office = self.login("office-demo")

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def login(self, user):
        r = self.client.post("/api/v1/demo/login", json={"account": user})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": "Bearer " + r.json()["access_token"]}

    def call(self, method, path, auth, body=None, code=200):
        r = self.client.request(method, "/api/v1" + path, headers=auth, json=body)
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    def test_ist_boundary_and_same_anchor(self):
        anchor = "2026-11-23"
        self.assertEqual(planning_window(anchor, date(2026,11,24))["window_start_day"], 0)
        self.assertEqual(planning_window(anchor, date(2026,11,29))["window_start_day"], 0)
        new = planning_window(anchor, date(2026,11,30))
        self.assertEqual((new["week_start"],new["planning_week_start"],new["window_start_day"]),
                         (anchor,"2026-11-30",7))
        self.assertEqual(new["window_end_exclusive"], "2026-12-28")

    def test_week_rollover_rejects_stale_reminder_preview(self):
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,11,29)):
            preview=self.call("GET","/office/availability/completeness",self.office)
            self.assertEqual(preview["week_start"],"2026-11-23")
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,11,30)):
            self.call("POST","/office/availability/nudges",self.office,{
                "week_offset":0,
                "expected_dataset_revision":preview["dataset_revision"],
                "expected_week_start":preview["week_start"]},code=409)
            current=self.call("GET","/office/availability/completeness",self.office)
            self.assertEqual(current["week_start"],"2026-11-30")
            self.assertEqual(current["already_queued"],0)

    def test_old_and_future_overrides_survive_rollover(self):
        p = self.call("GET", "/student/availability", self.student)
        original_exceptions = p["profile"]["exceptions"]
        updated = original_exceptions + [{"day":40,"windows":[{"start":600,"end":900}]}]
        self.call("PUT", "/student/availability", self.student,
                  {"expected_revision":p["revision"],"weekly":p["profile"]["weekly"],
                   "exceptions":updated})
        with patch("equiplan_app.planning_window.today_ist", return_value=date(2026,12,29)):
            me = self.call("GET", "/me", self.student)
            self.assertEqual(me["week_start"],"2026-11-23")
            self.assertEqual(me["planning_week_start"],"2026-12-28")
            self.assertEqual(me["window_start_day"],35)
            self.assertEqual(me["window_end_day"],63)
            self.assertEqual(me["window_end_exclusive"],"2027-01-25")
            live = self.call("GET", "/student/availability", self.student)["profile"]
            self.assertEqual(live["exceptions"],updated)
            heatmap = self.call("GET", "/office/heatmap", self.office)
            self.assertEqual(heatmap["slots"][0]["date"],"2026-12-28")
            future = next(x for x in heatmap["slots"] if x["date"]=="2027-01-02" and x["start"]==540)
            self.assertGreaterEqual(future["available"],1)
            coverage = self.call("GET","/office/availability/completeness",self.office)
            self.assertEqual(coverage["week_start"],"2026-12-28")
        with self.app.state.engine.connect() as c:
            state=db.one(c,db.control,db.control.c.id==1)
            self.assertEqual(state["week_start"],"2026-11-23")

    def test_confirmed_event_remains_on_original_date_after_rollover(self):
        plan = self.call("GET","/office/plans",self.office)[0]
        job = self.call("POST",f"/office/plans/{plan['id']}/jobs",self.office,
                        {"expected_revision":1,"policy":"balanced","time_budget_s":10},202)
        self.assertTrue(run_one(self.app.state.engine,"test-date-rollback"))
        result=self.call("GET",f"/office/jobs/{job['id']}",self.office)
        self.assertEqual(result["result"]["status"],"PROVEN")
        self.call("POST",f"/office/jobs/{job['id']}/approve",self.office,
                  {"expected_revision":1,"expected_snapshot_hash":job["snapshot_hash"]})
        original=self.call("GET",f"/office/plans/{plan['id']}/invitations",self.office)
        self.assertTrue(original)
        saved_sessions=[(r["id"],r["session"],r["footprint"]) for r in original]
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,12,29)):
            me=self.call("GET","/me",self.student)
            self.assertEqual(me["window_start_day"],35)
            after=self.call("GET",f"/office/plans/{plan['id']}/invitations",self.office)
            self.assertEqual([(r["id"],r["session"],r["footprint"]) for r in after],saved_sessions)
            self.assertEqual(self.call("GET","/office/plans",self.office)[0]["state"],"CONFIRMED")
        # The existing confirmed booking continues to block overlapping future allocations.
        with self.app.state.engine.connect() as c:
            row=db.one(c,db.control,db.control.c.id==1)
            self.assertEqual(row["week_start"],"2026-11-23")

    def test_future_option_and_future_nudge(self):
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,12,29)), patch("equiplan_app.scheduling_safety.ist_now",return_value=datetime(2026,12,29,8,0,tzinfo=ZoneInfo("Asia/Kolkata"))):
            p=self.call("GET","/student/availability",self.student)
            self.call("PUT","/student/availability",self.student,
                      {"expected_revision":p["revision"],"weekly":[],
                       "exceptions":[{"day":5,"windows":[]},{"day":40,"windows":[]}]})
            future=self.call("POST","/office/plans",self.office,{
                "title":"Future rolling event",
                "options":[{"id":"future-a","event":"future","day":40,"start":600,
                            "end":720,"mode":"online","city":None,"capacity":20,
                            "resources":[],"institutions":[],"years":[],"groups":[],"enabled":True}]},201)
            self.assertEqual(future["options"][0]["day"],40)
            job=self.call("POST",f"/office/plans/{future['id']}/jobs",self.office,
                          {"expected_revision":1,"policy":"balanced","time_budget_s":10},202)
            self.assertTrue(run_one(self.app.state.engine,"test-future-worker"))
            computed=self.call("GET",f"/office/jobs/{job['id']}",self.office)
            self.assertEqual(computed["state"],"COMPLETED")
            self.assertEqual(computed["result"]["status"],"PROVEN")
            preview=self.call("GET","/office/availability/completeness",self.office)
            self.assertEqual(preview["week_start"],"2026-12-28")
            self.assertEqual(next(x for x in preview["students_needing_response"] if x["id"]=="s00-000")["missing_days"],["Sunday"])
            out=self.call("POST","/office/availability/nudges",self.office,{
                "week_offset":0,"expected_dataset_revision":preview["dataset_revision"],
                "expected_week_start":preview["week_start"]})
            self.assertEqual(out["external_messages_sent"],0)
            self.assertTrue(out["queued"])
            nudges=self.call("GET","/student/availability/nudges",self.student)
            self.assertEqual(nudges[0]["week_start"],"2026-12-28")
            self.assertEqual(nudges[0]["missing_days"],["Sunday"])

if __name__=="__main__":
    import unittest
    unittest.main()
