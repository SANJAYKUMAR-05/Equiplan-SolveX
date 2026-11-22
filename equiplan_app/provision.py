"""Trusted operator CLI: bind a synthetic application account to a real test Auth subject.

Does not create Supabase users, store passwords, change roles, or accept real student data.
"""
import argparse, os
from uuid import UUID
from sqlalchemy import update
from . import db

def main():
    p=argparse.ArgumentParser();p.add_argument('account');p.add_argument('subject',type=UUID);args=p.parse_args()
    url=os.environ.get('EQUIPLAN_DATABASE_URL')
    if not url:raise SystemExit('EQUIPLAN_DATABASE_URL must identify the intended test database')
    engine=db.engine_for(url)
    with db.write(engine) as c:
        u=db.one(c,db.users,db.users.c.id==args.account)
        if not u or not u['active']:raise SystemExit('Unknown or disabled synthetic account')
        sub=str(args.subject)
        if u['external_subject'] and u['external_subject']!=sub:raise SystemExit('Account already mapped; explicit operator reconciliation required')
        existing=db.one(c,db.users,db.users.c.external_subject==sub)
        if existing and existing['id']!=args.account:raise SystemExit('Subject belongs to another account')
        c.execute(update(db.users).where(db.users.c.id==args.account).values(external_subject=sub));db.log(c,'operator','test_auth_subject_bound',args.account)
    engine.dispose();print('Test subject bound. Role unchanged.')

if __name__=='__main__':main()
