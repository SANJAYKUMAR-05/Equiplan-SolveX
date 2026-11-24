"""Housekeeping operations use an isolated synthetic database."""
import tempfile
import unittest
from datetime import date
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from equiplan_app.api import create_app
from equiplan_app import db


class Housekeeping(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app("sqlite:///"+self.tmp.name+"/test.db", demo=True,
                              start_worker=False, student_count=40, institution_count=5)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.admin = self.login("admin-demo")
        self.office = self.login("office-demo")
        self.student = self.login("s00-000")

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def login(self, account):
        r = self.client.post("/api/v1/demo/login", json={"account": account})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": "Bearer "+r.json()["access_token"]}

    def call(self, method, path, auth, body=None, status=200):
        r = self.client.request(method, "/api/v1"+path, headers=auth, json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def test_quoted_institution_import_and_atomic_duplicates(self):
        good = 'id,name\ndemo-new,"Demo College, North"\n'
        bad = good + 'demo-new,Demo Duplicate\n'
        path = "/admin/institutions"
        self.assertEqual(self.call("POST", path+"/preview", self.admin, {"csv_text":bad})["rejected"], 1)
        self.call("POST", path+"/import", self.admin, {"csv_text":bad,"confirmation":"IMPORT_SYNTHETIC"}, 422)
        self.assertFalse(any(x["id"]=="demo-new" for x in self.call("GET","/office/institutions",self.office)))
        self.call("POST",path+"/import",self.admin,{"csv_text":good},400)
        self.assertEqual(self.call("POST",path+"/import",self.admin,{"csv_text":good,"confirmation":"IMPORT_SYNTHETIC"})["imported"],1)
        row = next(x for x in self.call("GET","/office/institutions",self.office) if x["id"]=="demo-new")
        self.assertEqual(row["name"],"Demo College, North")
        self.call("POST",path+"/import",self.admin,{"csv_text":good,"confirmation":"IMPORT_SYNTHETIC"},422)

    def test_invalid_csv_and_role_permissions(self):
        self.call("POST","/admin/institutions/preview",self.office,{"csv_text":"id,name\ndemo-x,Demo X"},403)
        self.call("POST","/admin/institutions/preview",self.admin,{"csv_text":"wrong,header\na,b"},422)
        for auth in (self.student,self.office):
            self.call("GET","/admin/staff",auth,status=403)
            self.call("GET","/admin/cleanup/preview",auth,status=403)

    def test_staff_roles_protected_accounts_and_stale_request(self):
        self.call("POST","/admin/staff",self.admin,{"id":"demo-staff-a","name":"Demo Staff A","role":"office"},201)
        auth = self.login("demo-staff-a")
        body = {"role":"admin","active":True,"expected_role":"office","expected_active":True}
        self.call("PATCH","/admin/staff/demo-staff-a",self.office,body,403)
        self.call("PATCH","/admin/staff/office-demo",self.admin,body,409)
        self.call("PATCH","/admin/staff/demo-staff-a",self.admin,body)
        self.assertEqual(self.call("GET","/me",auth)["role"],"admin")
        self.call("PATCH","/admin/staff/demo-staff-a",self.admin,body,409)
        disable = {"role":"admin","active":False,"expected_role":"admin","expected_active":True}
        self.call("PATCH","/admin/staff/demo-staff-a",auth,disable,409)
        self.call("PATCH","/admin/staff/demo-staff-a",self.admin,disable)
        self.call("GET","/me",auth,status=403)
        rows = self.call("GET","/admin/staff",self.admin)
        self.assertFalse(next(x for x in rows if x["id"]=="admin-demo")["editable"])

    def test_cleanup_only_old_exceptions_and_rejects_stale_preview(self):
        with db.write(self.app.state.engine) as c:
            row = db.one(c,db.students,db.students.c.id=="s00-000")
            profile = row["profile"]
            profile["exceptions"] = [{"day":5,"windows":[]},{"day":12,"windows":[]}]
            c.execute(update(db.students).where(db.students.c.id=="s00-000").values(profile=profile))
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,11,30)):
            preview=self.call("GET","/admin/cleanup/preview",self.admin)
            self.assertGreater(preview["exceptions_to_remove"],0)
            body={"expected_dataset_revision":preview["dataset_revision"],"expected_cutoff":preview["cutoff"],"confirmation":"REMOVE_OLD_EXCEPTIONS"}
            self.call("POST","/admin/cleanup",self.office,body,403)
            with db.write(self.app.state.engine) as c: db.bump(c)
            self.call("POST","/admin/cleanup",self.admin,body,409)
            before=self.call("GET","/student/availability",self.student)
            with self.app.state.engine.connect() as c:
                saved={t.name:db.many(c,select(t)) for t in (db.plans,db.jobs,db.invites,db.outbox)}
            preview=self.call("GET","/admin/cleanup/preview",self.admin)
            body["expected_dataset_revision"]=preview["dataset_revision"]
            result=self.call("POST","/admin/cleanup",self.admin,body)
            self.assertEqual(result["removed"],preview["exceptions_to_remove"])
            after=self.call("GET","/student/availability",self.student)
            self.assertEqual(after["profile"]["exceptions"],[{"day":12,"windows":[]}])
            self.assertEqual(after["profile"]["weekly"],before["profile"]["weekly"])
            self.assertEqual(after["revision"],before["revision"]+1)
            self.assertEqual(self.call("GET","/admin/cleanup/preview",self.admin)["exceptions_to_remove"],0)
            with self.app.state.engine.connect() as c:
                self.assertEqual(saved,{t.name:db.many(c,select(t)) for t in (db.plans,db.jobs,db.invites,db.outbox)})
            self.assertTrue(any(x["action"]=="old_availability_exceptions_removed" for x in self.call("GET","/admin/audit",self.admin)))

    def test_cleanup_preview_invalid_after_week_rollover(self):
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,11,29)):
            prev=self.call("GET","/admin/cleanup/preview",self.admin)
        with patch("equiplan_app.planning_window.today_ist",return_value=date(2026,11,30)):
            self.call("POST","/admin/cleanup",self.admin,{"expected_dataset_revision":prev["dataset_revision"],
                      "expected_cutoff":prev["cutoff"],"confirmation":"REMOVE_OLD_EXCEPTIONS"},409)
