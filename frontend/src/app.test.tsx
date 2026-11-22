// @vitest-environment jsdom
import React from 'react';
import {afterEach,describe,it,expect,vi} from 'vitest';
import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react';
import {App} from './main';
import {setToken} from './client';
vi.mock('@fullcalendar/react',()=>({default:()=> <div aria-label="Calendar preview"/>}));

const base={week_start:'2026-11-23',dataset_revision:1,active:true};
const student={...base,id:'s00-000',role:'student',name:'Student 00-000'};
const office={...base,id:'office-demo',role:'office',name:'Office planner'};
const rec={id:student.id,institution_id:'i00',revision:1,profile:{id:student.id,institution:'i00',city:'zone-0',year:1,weekly:[],exceptions:[],travel_limit_minutes:90}};
const option={id:'opt-1',event:'event-1',day:5,start:600,end:720,mode:'online',city:null,capacity:10,resources:[],institutions:[],years:[],groups:[],enabled:true};
const plan={id:'demo-plan',title:'Weekend community programme',revision:1,state:'DRAFT',display_state:'DRAFT',options:[option],approved_job:null,latest_job:null,invite_count:0};
const respond=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});

afterEach(()=>{cleanup();vi.unstubAllGlobals();setToken(null)});
describe('role-based interface',()=>{
 it('shows the student workspace, saves explicit date availability, and hides planner navigation',async()=>{
  const calls:RequestInit[]=[];
  vi.stubGlobal('fetch',vi.fn(async(url:string,opts:RequestInit)=>{
   if(url.endsWith('/health'))return respond({demo:true});if(url.endsWith('/demo/accounts'))return respond([student,office]);if(url.endsWith('/demo/login'))return respond({access_token:'demo-token'});if(url.endsWith('/me'))return respond(student);
   if(url.endsWith('/student/availability')&&opts.method==='PUT'){calls.push(opts);return respond({revision:2,status:'SAVED'})}if(url.endsWith('/student/availability'))return respond(rec);if(url.endsWith('/student/invitations'))return respond([]);return respond({detail:'unexpected'},404);
  }));render(<App/>);fireEvent.click(await screen.findByRole('button',{name:/Student 00-000/}));await screen.findByRole('heading',{name:'My availability'});expect(screen.queryByRole('button',{name:'Planner'})).toBeNull();fireEvent.change(await screen.findByLabelText('Saturday status'),{target:{value:'available'}});fireEvent.click(screen.getByRole('button',{name:'Save availability'}));await screen.findByText(/Availability saved/);expect(JSON.parse(String(calls[0].body))).toEqual({expected_revision:1,weekly:[{weekday:5,windows:[{start:540,end:780}]}],exceptions:[]});fireEvent.click(screen.getByRole('button',{name:'Invitations'}));await screen.findByText(/No confirmed invitations/);
 });
 it('creates a draft, starts a job, and prevents confirmation of a partial recommendation',async()=>{
  const result={status:'PARTIAL',metrics:{allocations:8,unique_students:8,institutions_reached:1,targeted_institutions:1,min_coverage_bp:8000,travel_minutes:0,local_count:0,coverage:{i00:{eligible:10,reached:8,basis_points:8000}}},maximum_feasible_allocations:10,participation_floor:10,chosen_options:['opt-1'],seconds:2,violations:[],option_explanations:[],objective_proof:[]};
  let plans=[plan];
  vi.stubGlobal('fetch',vi.fn(async(url:string,opts:RequestInit)=>{
   if(url.endsWith('/health'))return respond({demo:true});if(url.endsWith('/demo/accounts'))return respond([office]);if(url.endsWith('/demo/login'))return respond({access_token:'office-token'});if(url.endsWith('/me'))return respond(office);
   if(url.endsWith('/office/overview'))return respond({student_count:1000,institution_count:50,plan_count:1,invitation_count:0});
   if(url.endsWith('/office/plans')&&opts.method==='POST'){const body=JSON.parse(String(opts.body));const created={...plan,id:'draft-2',title:body.title,options:body.options};plans=[created,...plans];return respond(created,201)}
   if(url.endsWith('/office/plans'))return respond(plans);
   if(url.endsWith('/jobs')&&opts.method==='POST')return respond({id:'job-1'},202);if(url.endsWith('/office/jobs/job-1'))return respond({id:'job-1',state:'COMPLETED',stale:false,plan_revision:1,snapshot_hash:'1'.repeat(64),result});return respond({detail:'unexpected'},404);
  }));render(<App/>);fireEvent.click(await screen.findByRole('button',{name:/Office planner/}));fireEvent.click(await screen.findByRole('button',{name:/Open planner/}));await screen.findByRole('heading',{name:plan.title});fireEvent.click(screen.getByRole('button',{name:'+ New request'}));await screen.findByRole('heading',{name:'New planning request'});fireEvent.change(screen.getByLabelText('Request title'),{target:{value:'Training draft'}});fireEvent.click(screen.getByRole('button',{name:'Save request'}));await screen.findByRole('heading',{name:'Training draft'});fireEvent.click(screen.getByRole('button',{name:/Weekend community programme/}));fireEvent.click(await screen.findByRole('button',{name:'Run optimization'}));await screen.findByRole('heading',{name:'Optimization result'});expect((await screen.findByRole('button',{name:'Confirm & create invitations'}) as HTMLButtonElement).disabled).toBe(true);
 });
});
