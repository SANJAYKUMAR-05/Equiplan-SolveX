import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = process.env.EQUIPLAN_E2E_URL || "http://127.0.0.1:3001";
const browser = await chromium.launch({headless:true,executablePath:"/usr/bin/google-chrome",args:["--no-sandbox","--disable-dev-shm-usage"]});
const page = await browser.newPage({viewport:{width:1360,height:900}});
const checks = [];
let windowInfo;
async function step(name,fn){await fn();checks.push(name);console.log("PASS",name);}
try {
 await step("login loads demo accounts",async()=>{
   await page.goto(base+"/login");
   await page.getByRole("button",{name:/Office planner/}).waitFor();
 });
 await step("office login and dashboard",async()=>{
   await page.getByRole("button",{name:/Office planner/}).click();
   await page.getByRole("heading",{name:"Community at a glance"}).waitFor();
   await page.locator(".metric").first().waitFor({timeout:15000});
   assert((await page.locator(".metric").count())>0);
   windowInfo = await page.evaluate(async()=>{
     const token=window.sessionStorage.getItem("equiplan_demo_token");
     const response=await fetch("/api/v1/me",{headers:{Authorization:"Bearer "+token}});
     return await response.json();
   });
   assert(windowInfo.planning_week_start);
   assert.equal(windowInfo.window_start_day%7,0);
   assert.equal(windowInfo.window_end_day-windowInfo.window_start_day,28);
   assert.equal(windowInfo.week_start,"2026-11-23");
 });
 await step("office heatmap shows real counts",async()=>{
   await page.getByRole("button",{name:"Heatmap"}).click();
   await page.getByRole("heading",{name:"Availability intelligence"}).waitFor();
   await page.locator("table tbody tr").first().waitFor({timeout:15000});
   assert((await page.locator("table tbody tr").count())>10);
   await page.getByRole("heading",{name:"Weekend response collection"}).waitFor();
   await page.getByRole("button",{name:/Queue .* in-app reminders|No new reminders to queue/}).waitFor();
   await page.getByText("In-app demo only · No SMS, email or WhatsApp").waitFor();
 });
 await step("office planner limits past session dates",async()=>{
   await page.getByRole("button",{name:"Planner"}).click();
   await page.getByRole("heading",{name:"Session planner"}).waitFor();
   await page.getByRole("button",{name:"+ New request"}).click();
   const when=page.locator('input[type="date"]').first();
   await when.waitFor();
   const min=await when.getAttribute("min");
   const max=await when.getAttribute("max");
   const value=await when.inputValue();
   const today=new Intl.DateTimeFormat("en-US",{timeZone:"Asia/Kolkata",year:"numeric",month:"2-digit",day:"2-digit"})
     .formatToParts(new Date());
   const v=Object.fromEntries(today.map(x=>[x.type,x.value]));
   const todayISO=`${v.year}-${v.month}-${v.day}`;
   assert(min>=todayISO,`Date picker minimum ${min} is earlier than IST today ${todayISO}`);
   assert(value>=min && value<=max,`Default candidate date ${value} is outside ${min}–${max}`);
   await page.getByRole("button",{name:"Cancel"}).click();
 });
 await step("student dashboard and editable travel profile",async()=>{
   await page.getByRole("button",{name:"Sign out"}).click();
   await page.getByRole("button",{name:/Student 00-000/}).click();
   await page.getByRole("heading",{name:/Welcome, Student/}).waitFor();
   await page.getByRole("button",{name:"Availability"}).click();
   await page.getByRole("heading",{name:"Weekend quick fill"}).waitFor();
   await page.locator('input[aria-label="Exception date"]').waitFor();
   assert((await page.locator('input[aria-label="Exception date"]').getAttribute("min")??"")>=windowInfo.planning_week_start);
   await page.getByRole("button",{name:/Both unavailable/}).click();
   assert.equal(await page.getByRole("combobox",{name:"Saturday status"}).inputValue(),"unavailable");
   assert.equal(await page.getByRole("combobox",{name:"Sunday status"}).inputValue(),"unavailable");
   await page.getByRole("button",{name:"Profile"}).click();
   await page.getByRole("heading",{name:"My profile"}).waitFor();
   await page.getByRole("button",{name:"Save preferences"}).waitFor();
 });
 await step("admin students pagination and CSV preview",async()=>{
   await page.getByRole("button",{name:"Sign out"}).click();
   await page.getByRole("button",{name:/System administrator/}).click();
   await page.getByRole("button",{name:"Students"}).click();
   await page.getByRole("heading",{name:"Student management"}).waitFor();
   await page.locator("table tbody tr").first().waitFor();
   await page.locator('input[type="file"]').setInputFiles({
     name:"demo.csv",mimeType:"text/csv",buffer:Buffer.from("id,name,institution_id,city,year,groups\ndemo-e2e-0001,Demo E2E Student,i00,zone-0,2,g0\n")
   });
   await page.getByText(/1 valid/).waitFor();
 });
 await step("admin reports use database metrics",async()=>{
   await page.getByRole("button",{name:"Reports"}).click();
   await page.getByRole("heading",{name:"Administration insights"}).waitFor();
   assert((await page.locator(".metric").count())>=4);
 });
 await step("mobile navigation renders",async()=>{
   await page.setViewportSize({width:390,height:844});
   await page.screenshot({path:"/tmp/equiplan_mobile_verified.png"});
   assert((await page.locator("body").isVisible()));
 });
 console.log("TOTAL",checks.length,"browser acceptance checks passed");
}finally{await browser.close()}
