"""Full-size live HTTP acceptance, independent of browser restrictions."""
import json, os, subprocess, sys, tempfile, time, socket
from pathlib import Path
import httpx

def smoke():
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base=f'http://127.0.0.1:{port}';steps=[]
    with tempfile.TemporaryDirectory() as tmp:
        env=os.environ|{'EQUIPLAN_DEMO':'1','EQUIPLAN_DATABASE_URL':os.environ.get('EQUIPLAN_SMOKE_DATABASE_URL','sqlite:///'+tmp+'/demo.db')}
        with open(Path(tmp)/'server.log','w+') as server_log:
            process=subprocess.Popen([sys.executable,'-m','uvicorn','equiplan_app.api:create_app','--factory','--host','127.0.0.1','--port',str(port)],env=env,stdout=server_log,stderr=server_log)
            try:
                with httpx.Client(base_url=base,timeout=10,trust_env=False) as client:
                    for _ in range(150):
                        try:
                            if client.get('/api/v1/health').status_code==200:break
                        except httpx.ConnectError:time.sleep(.2)
                    else:raise RuntimeError('server not started')
                    html=client.get('/');assert html.status_code==200 and 'EquiPlan' in html.text
                    import re
                    for asset in re.findall(r'(?:src|href)="(/assets/[^\"]+)"',html.text):assert client.get(asset).status_code==200
                    steps.append('Built frontend and static assets served over HTTP')
                    def call(method,path,headers=None,body=None,code=200):
                        r=client.request(method,'/api/v1'+path,headers=headers,json=body);assert r.status_code==code,(path,r.status_code,r.text[:700]);return r.json()
                    def login(id):return {'Authorization':'Bearer '+call('POST','/demo/login',body={'account':id})['access_token']}
                    office=login('office-demo');student=login('s00-000');admin=login('admin-demo')
                    overview=call('GET','/office/overview',office);assert overview['student_count']==1000 and overview['institution_count']==50
                    call('GET','/office/plans',student,code=403);call('GET','/admin/users',office,code=403);steps.append('Three roles: backend authorization verified')
                    a=call('GET','/student/availability',student);weekly=[x for x in a['profile']['weekly'] if x['weekday']!=5]+[{'weekday':5,'windows':[{'start':480,'end':1080}]}]
                    call('PUT','/student/availability',student,{'expected_revision':a['revision'],'weekly':weekly,'exceptions':a['profile']['exceptions']});steps.append('Student availability persisted')
                    plan=call('GET','/office/plans',office)[0];job=call('POST',f'/office/plans/{plan["id"]}/jobs',office,{'expected_revision':plan['revision'],'policy':'balanced','time_budget_s':10},202)
                    start=time.monotonic()
                    for _ in range(120):
                        j=call('GET',f'/office/jobs/{job["id"]}',office)
                        if j['state'] in ('COMPLETED','ERROR'):break
                        time.sleep(.25)
                    r=j['result'];assert j['state']=='COMPLETED' and r['status']=='PROVEN' and not r['violations'],j['state'];assert r['metrics']['allocations']>=r['participation_floor'];steps.append('Durable background CP-SAT job, all objectives proven')
                    assert call('GET',f'/office/plans/{plan["id"]}/invitations',office)==[]
                    request={'expected_revision':plan['revision'],'expected_snapshot_hash':j['snapshot_hash']};a=call('POST',f'/office/jobs/{job["id"]}/approve',office,request);count=a['invites_created'];assert count==r['metrics']['allocations'] and a['external_messages_sent']==0
                    assert call('POST',f'/office/jobs/{job["id"]}/approve',office,request)['idempotent'];steps.append('Office approval creates invitations atomically; duplicate approval idempotent')
                    records=call('GET',f'/office/plans/{plan["id"]}/invitations',office);assert len(records)==count;i=records[0];owner=login(i['student_id']);assert all(x['student_id']==i['student_id'] for x in call('GET','/student/invitations',owner));call('PATCH',f'/student/invitations/{i["id"]}/rsvp',owner,{'expected_revision':1,'rsvp':'ACCEPTED'});call('PATCH',f'/office/invitations/{i["id"]}/attendance',office,{'expected_revision':2,'attendance':'PRESENT'});steps.append('Own invitation visibility, RSVP and attendance separately persisted')
                    assert call('POST',f'/office/plans/{plan["id"]}/reminders',office)['queued']==count-1;assert call('POST',f'/office/plans/{plan["id"]}/reminders',office)['queued']==0
                    queued={x['kind']:x['count'] for x in call('GET','/admin/outbox',admin)['counts']};assert queued=={'INVITATION':count,'REMINDER':count-1};assert any(x['action']=='plan_confirmed' for x in call('GET','/admin/audit',admin));steps.append('Persistent outbox and administrator audit verified; zero external sends')
                    print(json.dumps({'status':'PASS','database':env['EQUIPLAN_DATABASE_URL'].split(':')[0],'students':overview['student_count'],'institutions':overview['institution_count'],'solver_seconds':r['seconds'],'solver_status':r['status'],'maximum_allocations':r['maximum_feasible_allocations'],'participation_floor':r['participation_floor'],'allocations':r['metrics']['allocations'],'unique_students':r['metrics']['unique_students'],'min_coverage_bp':r['metrics']['min_coverage_bp'],'institutions_reached':r['metrics']['institutions_reached'],'violations':r['violations'],'confirmed_invitations':count,'outbox':queued,'external_messages_sent':0,'steps':steps},indent=2))
            except Exception:
                server_log.flush();server_log.seek(0);print(server_log.read()[-15000:],file=sys.stderr);raise
            finally:process.terminate();process.wait(timeout=40)

if __name__=='__main__':smoke()
