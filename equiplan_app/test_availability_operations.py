"""Regression tests for availability completeness and synthetic-only reminders."""
import tempfile
import unittest
from fastapi.testclient import TestClient
from equiplan_app.api import create_app

class AvailabilityOperations(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app("sqlite:///"+self.tmp.name+"/availability.db",
                            demo=True,start_worker=False,student_count=40,institution_count=5)
        self.client=TestClient(self.app)
        self.client.__enter__()
        self.office=self.auth("office-demo")
        self.admin=self.auth("admin-demo")
        self.student=self.auth("s00-000")
    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.tmp.cleanup()
    def auth(self,account):
        response=self.client.post("/api/v1/demo/login",json={"account":account})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["access_token"]}
    def call(self,method,path,headers=None,body=None,status=200):
        response=self.client.request(method,"/api/v1"+path,headers=headers or {},json=body)
        self.assertEqual(response.status_code,status,response.text)
        return response.json()
    def set_weekly(self,weekly,exceptions=None):
        old=self.call("GET","/student/availability",self.student)
        return self.call("PUT","/student/availability",self.student,{
            "expected_revision":old["revision"],"weekly":weekly,"exceptions":exceptions or []})
    def preview(self,week=0,institution=None):
        path=f"/office/availability/completeness?week_offset={week}"
        if institution:path+=f"&institution={institution}"
        return self.call("GET",path,self.office)
    def queue(self,preview,headers=None,institution=None):
        return self.call("POST","/office/availability/nudges",headers or self.office,{
            "week_offset":preview["week_offset"],"institution":institution,
            "expected_dataset_revision":preview["dataset_revision"],
            "expected_week_start":preview["week_start"]})
    def test_missing_weekend_is_not_explicit_unavailable(self):
        self.set_weekly([{"weekday":5,"windows":[]}])
        x=self.preview()
        target=next(p for p in x["students_needing_response"] if p["id"]=="s00-000")
        self.assertEqual(target["missing_days"],["Sunday"])
        self.set_weekly([{"weekday":5,"windows":[]},{"weekday":6,"windows":[]}])
        x=self.preview()
        self.assertFalse(any(p["id"]=="s00-000" for p in x["students_needing_response"]))
        self.assertEqual(x["total"],x["complete"]+x["partial"]+x["missing"])
        self.assertEqual(x["needs_response"],x["partial"]+x["missing"])
    def test_nudge_flow_idempotency_and_resolution(self):
        self.set_weekly([])
        before=self.preview()
        self.assertEqual(next(x for x in before["students_needing_response"] if x["id"]=="s00-000")["missing_days"],["Saturday","Sunday"])
        self.call("POST","/office/availability/nudges",self.student,{
            "week_offset":0,"expected_dataset_revision":before["dataset_revision"],
            "expected_week_start":before["week_start"]},403)
        first=self.queue(before)
        self.assertEqual(first["queued"],before["needs_response"])
        self.assertEqual(first["external_messages_sent"],0)
        second=self.queue(self.preview())
        self.assertEqual(second["queued"],0)
        self.assertEqual(second["already_queued"],before["needs_response"])
        msgs=self.call("GET","/student/availability/nudges",self.student)
        self.assertEqual(len(msgs),1)
        self.assertFalse(msgs[0]["resolved"])
        self.set_weekly([{"weekday":5,"windows":[]},{"weekday":6,"windows":[{"start":540,"end":780}]}])
        msgs=self.call("GET","/student/availability/nudges",self.student)
        self.assertTrue(msgs[0]["resolved"])
        self.assertEqual(msgs[0]["missing_days"],[])
        fresh=self.preview()
        self.assertFalse(any(x["id"]=="s00-000" for x in fresh["students_needing_response"]))
    def test_stale_preview_rejected_without_queuing(self):
        x=self.preview()
        self.set_weekly([])
        self.call("POST","/office/availability/nudges",self.office,{
            "week_offset":0,"expected_dataset_revision":x["dataset_revision"],
            "expected_week_start":x["week_start"]},409)
        self.assertEqual(self.call("GET","/student/availability/nudges",self.student),[])
    def test_week_filter_role_boundaries(self):
        self.call("GET","/office/availability/completeness",self.student,status=403)
        self.call("GET","/office/availability/completeness?week_offset=4",self.office,status=422)
        self.call("GET","/office/availability/completeness?institution=missing",self.office,status=404)
        self.call("GET","/student/availability/nudges",self.office,status=403)
        x=self.preview(1,"i00")
        self.assertEqual(x["total"],len(self.call("GET","/office/availability?institution=i00",self.office)))
        self.assertTrue(all(p["institution"]=="i00" for p in x["students_needing_response"]))
        result=self.queue(x,self.admin,"i00")
        self.assertEqual(result["queued"],x["needs_response"])
        self.assertEqual(self.preview(1,"i00")["already_queued"],x["needs_response"])
        self.assertEqual(self.preview(0,"i00")["already_queued"],0)

if __name__=="__main__":
    unittest.main()
