"""Test real JWT signatures/claims and DB role mapping with a local JWKS stand-in."""
from datetime import datetime, timezone, timedelta
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import update
from .api import create_app
from . import db

class SupabaseJWT(TestCase):
    def test_signature_audience_issuer_expiry_and_database_role(self):
        issuer='https://synthetic-test.supabase.co/auth/v1';key=rsa.generate_private_key(public_exponent=65537,key_size=2048);other=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        with TemporaryDirectory() as tmp,patch.dict('os.environ',{'EQUIPLAN_SUPABASE_ISSUER':issuer}),patch('equiplan_app.api.jwt.PyJWKClient') as jwks:
            jwks.return_value.get_signing_key_from_jwt.return_value=SimpleNamespace(key=key.public_key())
            app=create_app('sqlite:///'+tmp+'/auth.db',demo=False,start_worker=False,student_count=10,institution_count=5)
            with TestClient(app) as c:
                with db.write(app.state.engine) as conn:conn.execute(update(db.users).where(db.users.c.id=='s00-000').values(external_subject='test-student-subject'))
                now=datetime.now(timezone.utc)
                payload={'sub':'test-student-subject','iss':issuer,'aud':'authenticated','exp':now+timedelta(minutes=10),'iat':now,'role':'admin'}
                def get(path,changes=None,signer=key):
                    token=jwt.encode(payload|(changes or {}),signer,algorithm='RS256',headers={'kid':'test'})
                    return c.get('/api/v1'+path,headers={'Authorization':'Bearer '+token})
                self.assertEqual(get('/me').json()['role'],'student');self.assertEqual(get('/admin/users').status_code,403)
                self.assertEqual(get('/me',{'aud':'anonymous'}).status_code,401);self.assertEqual(get('/me',{'iss':'https://other.example/auth/v1'}).status_code,401);self.assertEqual(get('/me',{'exp':now-timedelta(seconds=1)}).status_code,401);self.assertEqual(get('/me',signer=other).status_code,401)
                self.assertEqual(get('/me',{'sub':'unprovisioned'}).status_code,403);self.assertEqual(c.post('/api/v1/demo/login',json={'account':'office-demo'}).status_code,404)
