"use client";
import React,{useEffect,useState} from "react";
import {api} from "./client";
import {AvailabilityCoordination, StudentAvailabilityNudges} from "./availability-coordination";
import type {User,StudentRecord,Invite} from "./model";
import {MapPin,Users,CalendarDays,ShieldCheck,UploadCloud,CheckCircle2,AlertTriangle} from "lucide-react";
import {ResponsiveContainer,BarChart,Bar,XAxis,YAxis,Tooltip} from "recharts";

function msg(e:unknown){return e instanceof Error?e.message:String(e)}
function useFetch<T>(url:string){
 const [data,setData]=useState<T|null>(null),[error,setError]=useState(""),[loading,setLoading]=useState(true);
 async function load(){setLoading(true);try{setData(await api<T>(url));setError("")}catch(e){setError(msg(e))}finally{setLoading(false)}}
 useEffect(()=>{void load()},[url]);return {data,error,loading,load};
}
function Panel({title,children}:{title:string;children:React.ReactNode}){return <section className="card"><div className="card-head"><h2>{title}</h2></div>{children}</section>}
function Intro({title,sub}:{title:string;sub:string}){return <div className="page-intro"><div><div className="eyebrow">EQUIPLAN · SOLVEX</div><h1>{title}</h1><p>{sub}</p></div></div>}
function ErrorText({error}:{error:string}){return error?<div role="alert" className="notice">{error}</div>:null}
function Loader({loading}:{loading:boolean}){return loading?<p className="muted">Loading records…</p>:null}
type Profile={profile:{id:string;institution:string;city:string;year:number;travel_limit_minutes:number;groups:string[];weekly:unknown[];exceptions:unknown[]};revision:number}
export function StudentDashboard({user}:{user:User}){
 const a=useFetch<StudentRecord>("/student/availability"),i=useFetch<Invite[]>("/student/invitations");
 const pending=i.data?.filter(x=>x.rsvp==="PENDING").length??0;
 return <><Intro title={`Welcome, ${user.name}`} sub="Your availability helps Maatram schedule events you can genuinely attend."/>
 <div className="metrics"><div className="metric"><span>Availability</span><strong>{a.data?.profile.weekly.length??0}/7 days</strong></div><div className="metric"><span>Pending invitations</span><strong>{pending}</strong></div><div className="metric"><span>Accepted invitations</span><strong>{i.data?.filter(x=>x.rsvp==="ACCEPTED").length??0}</strong></div><div className="metric"><span>Recorded attendance</span><strong>{i.data?.filter(x=>x.attendance==="PRESENT").length??0}</strong></div></div>
 <ErrorText error={a.error||i.error}/><Panel title="Your participation preferences"><p>Your institution: <strong>{a.data?.profile.institution??"—"}</strong></p><p>Departure zone: <strong>{a.data?.profile.city??"—"}</strong></p><p>Travel limit: <strong>{a.data?.profile.travel_limit_minutes??"—"} minutes each way</strong></p><p className="muted">Unknown availability is never counted as free. Submit your week before invitations are planned.</p></Panel><StudentAvailabilityNudges/></>
}
export function StudentProfile(){
 const p=useFetch<Profile>("/student/profile");const [city,setCity]=useState("zone-0"),[limit,setLimit]=useState(90),[notice,setNotice]=useState("");
 useEffect(()=>{if(p.data){setCity(p.data.profile.city);setLimit(p.data.profile.travel_limit_minutes)}},[p.data]);
 async function save(){if(!p.data)return;try{await api("/student/travel","PATCH",{expected_revision:p.data.revision,city,travel_limit_minutes:limit});await p.load();setNotice("Travel preferences saved.")}catch(e){setNotice(msg(e))}}
 return <><Intro title="My profile" sub="Set the departure area and travel time used for physical-event feasibility. No home address or GPS is collected."/><Loader loading={p.loading}/><ErrorText error={p.error||notice}/><Panel title="Student details">{p.data&&<><p><strong>Student:</strong> {p.data.profile.id}</p><p><strong>Institution:</strong> {p.data.profile.institution}</p><p><strong>Academic year:</strong> {p.data.profile.year}</p><p><strong>Groups:</strong> {p.data.profile.groups.join(", ")||"None"}</p><div className="form-grid"><label>Departure area (synthetic)<select value={city} onChange={e=>setCity(e.target.value)}>{Array.from({length:5},(_,i)=><option key={i} value={`zone-${i}`}>{`Demo zone ${i}`}</option>)}</select></label><label>Maximum one-way travel (minutes)<input type="number" min="0" max="720" value={limit} onChange={e=>setLimit(Number(e.target.value))}/></label></div><button disabled={limit<0||limit>720} onClick={()=>void save()}>Save preferences</button></>}</Panel></>
}
type HeatCell={date:string;start:number;end:number;total:number;available:number;unavailable:number;unknown:number;tentative:number};
type Heat={total_students:number;slots:HeatCell[];timezone:string}
type Institute={id:string;name:string;active:boolean}
export function OfficeHeatmap(){
 const [institution,setInstitution]=useState("");const c=useFetch<Institute[]>("/office/institutions");const q=useFetch<Heat>("/office/heatmap"+(institution?"?institution="+encodeURIComponent(institution):""));
 const visible=q.data?.slots.filter(s=>new Date(s.date+"T00:00:00").getDay()===0||new Date(s.date+"T00:00:00").getDay()===6)||[];
 return <><Intro title="Availability intelligence" sub="Live summaries from student availability records — including explicitly unknown responses."/><div className="card"><label>Institution filter<select value={institution} onChange={e=>setInstitution(e.target.value)}><option value="">All institutions</option>{c.data?.filter(x=>x.active).map(i=><option key={i.id} value={i.id}>{i.name}</option>)}</select></label></div><ErrorText error={q.error}/><Loader loading={q.loading}/><div className="metrics"><div className="metric"><span>Targeted students</span><strong>{q.data?.total_students??"—"}</strong></div><div className="metric"><span>Weekend slots</span><strong>{visible.length}</strong></div><div className="metric"><span>Unsubmitted responses</span><strong>{visible[0]?.unknown??"—"}</strong></div></div><Panel title="Weekend availability heatmap"><div className="table-scroll"><table><thead><tr><th>Day</th><th>Time</th><th>Available</th><th>Unknown</th><th>Coverage</th></tr></thead><tbody>{visible.map((x,i)=><tr key={i}><td>{x.date}</td><td>{String(Math.floor(x.start/60)).padStart(2,"0")}:00–{String(Math.floor(x.end/60)).padStart(2,"0")}:00</td><td>{x.available}</td><td>{x.unknown}</td><td><div className="bar" style={{width:150}}><i style={{width:`${x.total?100*x.available/x.total:0}%`,background:"#EAB308"}}/></div> {x.total?Math.round(100*x.available/x.total):0}%</td></tr>)}</tbody></table></div></Panel><AvailabilityCoordination institution={institution}/></>
}
type Paginated={total:number;offset:number;limit:number;items:{id:string;name:string;active:boolean;institution_id:string;year:number;city:string;groups:string[]}[]}
type DemoRow={id:string;name:string;institution_id:string;city:string;year:number;groups:string[]}
export function AdminStudents(){
 const [search,setSearch]=useState("");const [offset,setOffset]=useState(0);const [rows,setRows]=useState<DemoRow[]>([]);const [preview,setPreview]=useState<{valid:number;rejected:number;errors:{row:number;id:string;errors:string[]}[]}|null>(null);
 const [message,setMessage]=useState("");const p=useFetch<Paginated>(`/admin/students?offset=${offset}&limit=25&search=${encodeURIComponent(search)}`);
 async function parse(file:File){setMessage("");setPreview(null);const text=await file.text();const lines=text.trim().split(/\r?\n/);const header=lines.shift()?.split(",").map(x=>x.trim())??[];
 const needed=["id","name","institution_id","city","year"];if(!needed.every(x=>header.includes(x))){setMessage("CSV headers required: "+needed.join(", "));return}
 const items=lines.filter(Boolean).map(line=>{const cols=line.split(",").map(x=>x.trim());const val=Object.fromEntries(header.map((h,i)=>[h,cols[i]??""]));return {id:val.id,name:val.name,institution_id:val.institution_id,city:val.city,year:Number(val.year),groups:val.groups?val.groups.split("|").filter(Boolean):[]}});setRows(items);
 if(!items.length||items.length>250){setMessage("Import requires 1–250 synthetic rows.");return}
 try{setPreview(await api("/admin/students/preview","POST",{rows:items}))}catch(e){setMessage(msg(e))}
 }
 async function importRows(){try{const r=await api<{imported:number}>("/admin/students/import","POST",{rows,confirmation:"IMPORT_SYNTHETIC"});setMessage(`${r.imported} fictional students imported.`);setRows([]);setPreview(null);await p.load()}catch(e){setMessage(msg(e))}}
 async function toggle(x:Paginated["items"][number]){try{await api(`/admin/users/${x.id}`,"PATCH",{active:!x.active});await p.load()}catch(e){setMessage(msg(e))}}
 return <><Intro title="Student management" sub="Search, manage and import synthetic student accounts. Imports are transactionally validated."/><ErrorText error={p.error||message}/><Panel title="Search students"><div className="inline"><input placeholder="Search student ID" value={search} onChange={e=>{setSearch(e.target.value);setOffset(0)}}/><span>{p.data?.total??0} total</span></div><div className="table-scroll"><table><thead><tr><th>Student</th><th>Institution</th><th>Year</th><th>Area</th><th>Status</th><th>Action</th></tr></thead><tbody>{p.data?.items.map(x=><tr key={x.id}><td>{x.name}<small style={{display:"block"}}>{x.id}</small></td><td>{x.institution_id}</td><td>{x.year}</td><td>{x.city}</td><td>{x.active?"Active":"Inactive"}</td><td><button className="ghost small" onClick={()=>void toggle(x)}>{x.active?"Deactivate":"Activate"}</button></td></tr>)}</tbody></table></div><div className="inline"><button className="secondary" disabled={offset===0} onClick={()=>setOffset(x=>Math.max(0,x-25))}>Previous</button><span>Records {offset+1}–{Math.min(offset+25,p.data?.total??0)}</span><button disabled={offset+25>=(p.data?.total??0)} onClick={()=>setOffset(x=>x+25)}>Next</button></div></Panel>
 <Panel title="Import demo students from CSV"><p className="muted">CSV columns: id,name,institution_id,city,year,groups. Use IDs starting with demo- and fictional names beginning with Demo. Groups are pipe-separated. Quoted commas are not supported by this lightweight CSV reader.</p><input type="file" accept=".csv,text/csv" onChange={e=>{if(e.target.files?.[0])void parse(e.target.files[0])}}/>{preview&&<><p><strong>{preview.valid} valid</strong> · {preview.rejected} rejected</p>{preview.errors.map(e=><p key={e.row} role="alert">Row {e.row}: {e.errors.join("; ")}</p>)}<button disabled={preview.rejected>0||preview.valid===0} onClick={()=>void importRows()}>Confirm import of {preview.valid} synthetic students</button></>}</Panel></>
}
type AdminMetrics={students:number;institutions:number;plans:number;invitations:number;notification_jobs:number;roles:Record<string,number>;events_by_state:Record<string,number>}
export function AdminStats(){
 const q=useFetch<AdminMetrics>("/admin/metrics");
 const graph=Object.entries(q.data?.events_by_state??{}).map(([name,value])=>({name,value}));
 return <><Intro title="Administration insights" sub="Operational metrics calculated from the database, not static mockups."/><ErrorText error={q.error}/><Loader loading={q.loading}/><div className="metrics">{[["Students",q.data?.students],["Institutions",q.data?.institutions],["Plans",q.data?.plans],["Invitations",q.data?.invitations]].map(([k,v])=><div className="metric" key={String(k)}><span>{k}</span><strong>{v??"—"}</strong></div>)}</div><Panel title="Plans by status">{graph.length?<div style={{height:240,width:"100%"}}><ResponsiveContainer width="100%" height="100%"><BarChart data={graph}><XAxis dataKey="name"/><YAxis allowDecimals={false}/><Tooltip/><Bar dataKey="value" fill="#EAB308" radius={[6,6,0,0]}/></BarChart></ResponsiveContainer></div>:<p className="muted">No plans have been created.</p>}</Panel><Panel title="User roles">{Object.entries(q.data?.roles??{}).map(([role,count])=><p key={role}>{role}: <strong>{count}</strong></p>)}</Panel></>
}
export function AdminStaff(){
 const q=useFetch<{id:string;name:string;role:string;active:boolean}[]>("/admin/users");
 const [id,setId]=useState(""),[name,setName]=useState(""),[role,setRole]=useState("office"),[notice,setNotice]=useState("");
 async function add(){try{await api("/admin/staff","POST",{id,name,role});setNotice("Synthetic staff account created. Demo-only authentication requires local demo mode.");setId("");setName("");await q.load()}catch(e){setNotice(msg(e))}}
 return <><Intro title="Office users and permissions" sub="Staff provisioning is restricted to administrators. Accounts created here are synthetic demo identities."/><ErrorText error={q.error||notice}/><Panel title="Add demo staff"><div className="form-grid"><label>ID<input value={id} placeholder="demo-office-2" onChange={e=>setId(e.target.value)}/></label><label>Name<input value={name} placeholder="Demo Office Planner" onChange={e=>setName(e.target.value)}/></label><label>Role<select value={role} onChange={e=>setRole(e.target.value)}><option value="office">Office</option><option value="admin">Admin</option></select></label></div><button disabled={!id.startsWith("demo-")||!name.trim()} onClick={()=>void add()}>Create staff account</button></Panel><Panel title="Existing staff">{q.data?.filter(x=>x.role!=="student").map(x=><div className="row-line" key={x.id}><span>{x.name} <small>· {x.id}</small></span><span>{x.role} · {x.active?"Active":"Inactive"}</span></div>)}</Panel></>
}
