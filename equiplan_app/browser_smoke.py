"""Real Chromium end-to-end smoke test for the built frontend and API.

Requires playwright and a Chromium installation. Starts an isolated SQLite demo.
"""
import os, json, subprocess, sys, tempfile, time, socket
from pathlib import Path
from urllib.request import urlopen, Request
from playwright.sync_api import sync_playwright, expect

def smoke():
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    with tempfile.TemporaryDirectory() as tmp:
        env=os.environ|{'EQUIPLAN_DEMO':'1','EQUIPLAN_DATABASE_URL':'sqlite:///'+tmp+'/demo.db'}
        with open(Path(tmp)/'server.log','w+') as server_log:
            proc=subprocess.Popen([sys.executable,'-m','uvicorn','equiplan_app.api:create_app','--factory','--host','127.0.0.1','--port',str(port)],env=env,stdout=server_log,stderr=server_log)
            try:
                for _ in range(150):
                    try:
                        with urlopen(base+'/api/v1/health',timeout=1) as r:
                            if r.status==200:break
                    except OSError:time.sleep(.2)
                else:raise RuntimeError('API failed to start')
                errors=[]
                with sync_playwright() as p:
                    executable=os.environ.get('CHROMIUM_EXECUTABLE')
                    if not executable and Path('/usr/bin/chromium').exists():executable='/usr/bin/chromium'
                    browser=p.chromium.launch(headless=True,executable_path=executable,args=['--no-sandbox'])
                    page=browser.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(base);expect(page.get_by_role('heading',name='Welcome to EquiPlan')).to_be_visible();expect(page.get_by_role('button',name='Office planner',exact=False)).to_be_visible()
                    qa=os.environ.get('EQUIPLAN_QA_SCREENSHOTS')
                    if qa:Path(qa).mkdir(parents=True,exist_ok=True);page.screenshot(path=str(Path(qa)/'login.png'),full_page=True)
                    page.get_by_role('button',name='Open student').is_disabled()
                    page.get_by_label('Synthetic student ID').fill('s00-000');page.get_by_role('button',name='Open student').click();expect(page.get_by_role('heading',name='My availability')).to_be_visible()
                    page.get_by_label('Saturday status').select_option('available');page.get_by_role('button',name='Save availability').click();expect(page.get_by_text('Availability saved.',exact=False)).to_be_visible()
                    if qa:page.screenshot(path=str(Path(qa)/'student.png'),full_page=True)
                    page.get_by_role('button',name='Sign out').click();page.get_by_role('button',name='Office planner',exact=False).click();expect(page.get_by_role('heading',name='Community at a glance')).to_be_visible();expect(page.get_by_text('1,000',exact=True).or_(page.get_by_text('1000',exact=True))).to_be_visible()
                    page.get_by_role('button',name='Open planner').click();expect(page.get_by_role('heading',name='Weekend community programme')).to_be_visible()
                    page.get_by_role('button',name='+ New request').click();expect(page.get_by_role('heading',name='New planning request')).to_be_visible();page.get_by_label('Request title').fill('Browser test draft');page.get_by_role('button',name='Save request').click();expect(page.get_by_role('heading',name='Browser test draft',exact=True)).to_be_visible()
                    page.get_by_role('button',name='Weekend community programme',exact=False).click();page.get_by_role('button',name='Run optimization').click();expect(page.get_by_role('button',name='Confirm & create invitations')).to_be_enabled(timeout=30000)
                    expect(page.get_by_text('0 violations',exact=True)).to_be_visible();page.get_by_text('Option explanations',exact=True).click();expect(page.get_by_text('individually feasible',exact=False).first).to_be_visible()
                    if qa:page.screenshot(path=str(Path(qa)/'recommendation.png'),full_page=True)
                    page.get_by_role('button',name='Confirm & create invitations').click();expect(page.get_by_text('in-app invitations created.',exact=False)).to_be_visible(timeout=30000);expect(page.get_by_role('heading',name='Invitations and attendance')).to_be_visible()
                    results=page.locator('table').last.locator('tbody tr');expect(results.first).to_be_visible();student_id=results.first.locator('td').first.inner_text();row_count=results.count();assert row_count>0
                    page.get_by_role('button',name='Queue pending RSVP reminders').click();expect(page.get_by_text('local reminders queued.',exact=False)).to_be_visible()
                    page.get_by_role('button',name='Sign out').click();page.get_by_label('Synthetic student ID').fill(student_id);page.get_by_role('button',name='Open student').click();page.get_by_role('button',name='Invitations').click();expect(page.get_by_role('heading',name='My invitations')).to_be_visible();page.get_by_role('button',name='Accept',exact=True).first.click();expect(page.get_by_text('Response recorded.')).to_be_visible();expect(page.get_by_text('Accepted',exact=True).first).to_be_visible()
                    page.get_by_role('button',name='Sign out').click();page.get_by_role('button',name='Office planner',exact=False).click();page.get_by_role('button',name='Open planner').click();expect(page.get_by_role('heading',name='Invitations and attendance')).to_be_visible();page.get_by_label(f'Attendance {student_id}').first.select_option('PRESENT');expect(page.get_by_label(f'Attendance {student_id}').first).to_have_value('PRESENT')
                    page.get_by_role('button',name='Sign out').click();page.get_by_role('button',name='System administrator',exact=False).click();expect(page.get_by_role('heading',name='System administration')).to_be_visible();expect(page.get_by_text('Plan confirmed',exact=True)).to_be_visible();expect(page.get_by_role('heading',name='Notification outbox')).to_be_visible()
                    if qa:page.screenshot(path=str(Path(qa)/'admin.png'),full_page=True)
                    page.get_by_role('button',name='Sign out').click();page.set_viewport_size({'width':390,'height':844});page.get_by_label('Synthetic student ID').fill(student_id);page.get_by_role('button',name='Open student').click();expect(page.get_by_role('heading',name='My availability')).to_be_visible();expect(page.get_by_role('button',name='Save availability')).to_be_visible();assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+2')
                    if qa:page.screenshot(path=str(Path(qa)/'mobile.png'),full_page=True)
                    browser.close()
                assert not errors,errors
                print(json.dumps({'result':'PASS','students':1000,'institutions':50,'confirmed_invitations':row_count,'browser_errors':errors,'flows':['student availability','create draft','office optimization and explanations','approval and notifications','student RSVP','office attendance','admin audit/outbox','mobile layout']},indent=2))
            except Exception:
                server_log.flush();server_log.seek(0);print(server_log.read()[-12000:],file=sys.stderr);raise
            finally:proc.terminate();proc.wait(timeout=40)

if __name__=='__main__':smoke()
