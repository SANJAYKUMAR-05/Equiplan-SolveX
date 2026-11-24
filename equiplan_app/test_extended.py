"""End-to-end validation for the additional Maatram application workflows."""
import tempfile
import unittest
from fastapi.testclient import TestClient
from equiplan_app.api import create_app

class ExtendedAPI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app("sqlite:///"+self.tmp.name+"/extended.db",demo=True,start_worker=False,student_count=40,institution_count=5)
        self.client=TestClient(self.app)
        self.client.__enter__()
        self.student=self.auth("s00-000")
        self.office=self.auth("office-demo")
        self.admin=self.auth("admin-demo")
    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.tmp.cleanup()
    def auth(self,account):
        r=self.client.post("/api/v1/demo/login",json={"account":account})
        self.assertEqual(r.status_code,200,r.text)
        return {"Authorization":"Bearer "+r.json()["access_token"]}
    def request(self,method,path,headers=None,body=None,code=200):
        r=self.client.request(method,"/api/v1"+path,headers=headers or {},json=body)
        self.assertEqual(r.status_code,code,r.text)
        return r.json()
    def test_profile_and_revision(self):
        original=self.request("GET","/student/profile",self.student)
        self.assertEqual(original["profile"]["id"],"s00-000")
        body={"expected_revision":original["revision"],"city":"zone-2","travel_limit_minutes":120}
        changed=self.request("PATCH","/student/travel",self.student,body)
        self.assertEqual(changed["revision"],original["revision"]+1)
        self.assertEqual(changed["profile"]["city"],"zone-2")
        self.request("PATCH","/student/travel",self.student,body,409)
        self.request("GET","/student/profile",self.office,code=403)
    def test_heatmap(self):
        x=self.request("GET","/office/heatmap",self.office)
        self.assertEqual(len(x["slots"]),112)
        self.assertEqual(x["total_students"],40)
        for row in x["slots"]:
            self.assertEqual(row["available"]+row["unavailable"]+row["unknown"],40)
        self.request("GET","/office/heatmap",self.student,code=403)
        self.assertEqual(self.request("GET","/office/heatmap?institution=i00",self.office)["total_students"],len(self.request("GET","/office/availability?institution=i00",self.office)))
    def test_heatmap_combines_institution_year_group(self):
        roster=self.request("GET","/office/availability",self.office)
        first=roster[0]["profile"]
        group=first["groups"][0]
        year=first["year"]
        institution=first["institution"]
        targeted=[r["profile"] for r in roster if r["profile"]["institution"]==institution and r["profile"]["year"]==year and group in r["profile"]["groups"]]
        heat=self.request("GET",f"/office/heatmap?institution={institution}&year={year}&group={group}",self.office)
        self.assertEqual(heat["total_students"],len(targeted))
        self.assertIn(year,heat["filter_options"]["years"])
        self.assertIn(group,heat["filter_options"]["groups"])
        for row in heat["slots"]:
            self.assertEqual(row["available"]+row["unknown"]+row["unavailable"],len(targeted))
        self.assertEqual(self.request("GET","/office/heatmap?group=none-existent",self.office)["total_students"],0)
        self.request("GET","/office/heatmap?year=0",self.office,code=422)
        self.request("GET","/office/heatmap?year=1&group=g0",self.student,code=403)

    def test_heatmap_adjacent_windows_match_solver(self):
        from datetime import date
        from unittest.mock import patch
        from sqlalchemy import update
        from equiplan_app import db
        with db.write(self.app.state.engine) as c:
            student=db.one(c,db.students,db.students.c.id=="s00-000")
            profile=student["profile"]
            profile["weekly"]=[{"weekday":5,"windows":[{"start":540,"end":630},{"start":630,"end":720}]}]
            profile["exceptions"]=[]
            c.execute(update(db.students).where(db.students.c.id=="s00-000").values(profile=profile))
            c.execute(update(db.users).where(db.users.c.role=="student",db.users.c.id!="s00-000").values(active=False))
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,11,25)):
            heat=self.request("GET","/office/heatmap",self.office)
        first=next(row for row in heat["slots"] if row["date"]=="2026-11-28" and row["start"]==540)
        self.assertEqual(first["available"],1)
        self.assertEqual(first["total"],1)

    def test_admin_students_pagination(self):
        page=self.request("GET","/admin/students?limit=10",self.admin)
        self.assertEqual(page["total"],40)
        self.assertEqual(len(page["items"]),10)
        self.assertNotIn("profile",page["items"][0])
        self.request("GET","/admin/students",self.office,code=403)
    def test_import_preview_and_transaction(self):
        rows=[{"id":"demo-001","name":"Demo Student One","institution_id":"i00","city":"zone-0","year":2,"groups":["g0"]},
              {"id":"demo-002","name":"Demo Student Two","institution_id":"bad","city":"zone-0","year":2,"groups":[]}]
        prev=self.request("POST","/admin/students/preview",self.admin,{"rows":rows})
        self.assertEqual(prev["valid"],1)
        self.assertEqual(prev["rejected"],1)
        self.request("POST","/admin/students/import",self.admin,{"rows":rows,"confirmation":"IMPORT_SYNTHETIC"},422)
        self.assertEqual(self.request("GET","/admin/students",self.admin)["total"],40)
        rows.pop()
        self.request("POST","/admin/students/import",self.office,{"rows":rows,"confirmation":"IMPORT_SYNTHETIC"},403)
        success=self.request("POST","/admin/students/import",self.admin,{"rows":rows,"confirmation":"IMPORT_SYNTHETIC"})
        self.assertEqual(success["imported"],1)
        self.assertEqual(self.request("GET","/admin/students",self.admin)["total"],41)
        self.request("POST","/admin/students/import",self.admin,{"rows":rows,"confirmation":"IMPORT_SYNTHETIC"},422)
    def test_admin_metrics_and_staff(self):
        self.request("GET","/admin/metrics",self.student,code=403)
        metrics=self.request("GET","/admin/metrics",self.admin)
        self.assertEqual(metrics["students"],40)
        staff=self.request("POST","/admin/staff",self.admin,{"id":"demo-office-2","name":"Demo Office Two","role":"office"},201)
        self.assertEqual(staff["authentication"],"synthetic_demo_only")
        self.request("POST","/admin/staff",self.admin,{"id":"demo-office-2","name":"Demo Office Two","role":"office"},409)
        self.request("POST","/admin/staff",self.office,{"id":"demo-office-3","name":"Demo Office Three","role":"office"},403)

if __name__=="__main__":
    unittest.main()
