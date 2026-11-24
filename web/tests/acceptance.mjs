import assert from "node:assert/strict";
import { chromium } from "playwright";

// This workflow deliberately writes synthetic records; only run against a disposable database.
const base=process.env.EQUIPLAN_ACCEPTANCE_URL;
if (!base || process.env.EQUIPLAN_ACCEPTANCE_DISPOSABLE!=="1") {
  throw new Error("Use an isolated synthetic demo database and set EQUIPLAN_ACCEPTANCE_URL and EQUIPLAN_ACCEPTANCE_DISPOSABLE=1");
}
const browser=await chromium.launch({headless:true,executablePath:"/usr/bin/google-chrome",args:["--no-sandbox","--disable-dev-shm-usage"]});
const page=await browser.newPage({viewport:{width:1360,height:900}});
page.setDefaultTimeout(15000);
const student="demo-acceptance-001";
const title="Acceptance cohort workshop";
let planId;
async function step(name,fn){await fn();console.log("PASS",name)}
async function get(path){
 return await page.evaluate(async(path)=>{
   const token=sessionStorage.getItem("equiplan_demo_token");
   const r=await fetch("/api/v1"+path,{headers:{Authorization:"Bearer "+token}});
   if(!r.ok)throw new Error(await r.text());return await r.json();
 },path);
}
async function signOut(){await page.getByRole("button",{name:"Sign out",exact:true}).click()}
async function login(role){
 await page.getByRole("button",{name:role}).click();
 await page.getByRole("button",{name:"Sign out",exact:true}).waitFor();
}
async function loginStudent(){
 await page.getByLabel("Synthetic student ID").fill(student);
 await page.getByRole("button",{name:"Open student",exact:true}).click();
 await page.getByRole("heading",{name:"Welcome, Demo Acceptance Student"}).waitFor();
}
try{
 await page.goto(base+"/login");
 await step("admin creates a synthetic student through CSV import",async()=>{
   await login(/System administrator/);
   await page.getByRole("button",{name:"Students",exact:true}).click();
   await page.getByRole("heading",{name:"Student management"}).waitFor();
   const health=await get("/health");assert.equal(health.demo,true);
   assert.equal((await get("/admin/students?search="+student)).total,0);
   await page.locator('input[type="file"]').setInputFiles({
      name:"acceptance.csv",mimeType:"text/csv",
      buffer:Buffer.from("id,name,institution_id,city,year,groups\n"+student+",Demo Acceptance Student,i00,zone-0,1,acceptance-cohort\n")
   });
   await page.getByRole("button",{name:"Confirm import of 1 synthetic students"}).click();
   await page.getByText("1 fictional students imported.").waitFor();
   assert.equal((await get("/admin/students?search="+student)).total,1);
 });
 await step("imported student signs in and saves weekend availability on mobile",async()=>{
   await signOut();await page.setViewportSize({width:390,height:844});await loginStudent();
   await page.getByRole("button",{name:"Availability",exact:true}).click();
   await page.getByRole("heading",{name:"Weekend quick fill"}).waitFor();
   await page.getByRole("button",{name:/Both available/}).click();
   await page.getByRole("button",{name:"Save availability"}).click();
   await page.getByText("Availability saved. Future recommendations will use this revision.").waitFor();
   const saved=await get("/student/availability");
   assert.equal(saved.profile.weekly.filter(x=>[5,6].includes(x.weekday)&&x.windows.some(w=>w.start===540&&w.end===1080)).length,2);
 });
 await step("office filters availability by institution, year and group",async()=>{
   await signOut();await page.setViewportSize({width:1360,height:900});await login(/Office planner/);
   await page.getByRole("button",{name:"Heatmap",exact:true}).click();
   await page.getByRole("heading",{name:"Availability intelligence"}).waitFor();
   await page.getByLabel(/Institution filter/).selectOption("i00");
   await page.getByLabel(/Academic year/).selectOption("1");
   await page.getByLabel(/Student group/).selectOption("acceptance-cohort");
   const metric=page.locator(".metric").filter({hasText:"Targeted students"});
   await metric.getByText("1",{exact:true}).waitFor();
   const heat=await get("/office/heatmap?institution=i00&year=1&group=acceptance-cohort");
   assert.equal(heat.total_students,1);
   assert(heat.slots.some(x=>x.available===1));
 });
 await step("office creates a targeted request and proves an optimal schedule",async()=>{
   await page.getByRole("button",{name:"Planner",exact:true}).click();
   await page.getByRole("button",{name:"+ New request",exact:true}).click();
   await page.getByLabel("Request title",{exact:true}).fill(title);
   await page.getByLabel("Target institutions",{exact:true}).fill("i00");
   await page.getByLabel("Years",{exact:true}).fill("1");
   await page.getByLabel("Groups",{exact:true}).fill("acceptance-cohort");
   await page.getByLabel("Capacity",{exact:true}).fill("1");
   await page.getByRole("button",{name:"Save request",exact:true}).click();
   await page.getByText("Planning request saved.").waitFor();
   planId=(await get("/office/plans")).find(x=>x.title===title).id;
   await page.getByRole("button",{name:"Run optimization",exact:true}).click();
   await page.getByRole("button",{name:"Confirm & create invitations",exact:true}).waitFor({timeout:45000});
   const plans=await get("/office/plans");
   const plan=plans.find(x=>x.id===planId);
   const job=await get("/office/jobs/"+plan.latest_job.id);
   assert.equal(job.result.status,"PROVEN");
   assert.equal(job.result.metrics.allocations,1);
   assert.equal(job.result.violations.length,0);
   assert.equal((await get("/office/plans/"+planId+"/invitations")).length,0);
   await page.getByRole("button",{name:"Confirm & create invitations",exact:true}).click();
   await page.getByRole("heading",{name:"Invitations and attendance"}).waitFor();
   const rows=await get("/office/plans/"+planId+"/invitations");
   assert.equal(rows.length,1);assert.equal(rows[0].student_id,student);assert.equal(rows[0].rsvp,"PENDING");
 });
 await step("student accepts only their own confirmed invitation",async()=>{
   await signOut();await loginStudent();
   await page.getByRole("button",{name:"Invitations",exact:true}).click();
   await page.getByRole("heading",{name:title,exact:true}).waitFor();
   await page.getByRole("button",{name:"Accept",exact:true}).click();
   await page.getByText("Response recorded.").waitFor();
   const rows=await get("/student/invitations");
   assert.equal(rows.length,1);assert.equal(rows[0].rsvp,"ACCEPTED");assert.equal(rows[0].attendance,"UNRECORDED");
 });
 await step("office views the confirmed RSVP roster and records attendance separately",async()=>{
   await signOut();await login(/Office planner/);
   await page.getByRole("button",{name:"Planner",exact:true}).click();
   await page.getByRole("button",{name:new RegExp(title)}).click();
   await page.getByRole("heading",{name:"Invitations and attendance"}).waitFor();
   await page.getByLabel(/RSVP filter/).selectOption("ACCEPTED");
   await page.getByText("1 matching invitations",{exact:true}).waitFor();
   const rows=await get("/office/plans/"+planId+"/invitations?rsvp=ACCEPTED");
   assert.equal(rows.length,1);assert.equal(rows[0].student_id,student);
   const attendance=page.getByLabel("Attendance "+student+" "+rows[0].session.id,{exact:true});
   await Promise.all([page.waitForResponse(r=>r.url().includes("/office/invitations/")&&r.request().method()==="PATCH"&&r.ok()),attendance.selectOption("PRESENT")]);
   const after=await get("/office/plans/"+planId+"/invitations?rsvp=ACCEPTED");
   assert.equal(after[0].attendance,"PRESENT");
 });
 await step("admin verifies activity log and local-only invitation delivery",async()=>{
   await signOut();await login(/System administrator/);
   await page.getByRole("heading",{name:"System administration"}).waitFor();
   const audit=await get("/admin/audit");
   for(const action of ["student_import","availability_updated","plan_confirmed","rsvp_recorded","attendance_recorded"])assert(audit.some(x=>x.action===action),action);
   const outbox=await get("/admin/outbox");assert.equal(outbox.delivery,"local_only");
   console.log("EVIDENCE",JSON.stringify({students:1,allocations:1,accepted:1,present:1,external_delivery:outbox.delivery,actions:audit.length}));
 });
 console.log("FULL JOURNEY PASS");
}finally{await browser.close()}
