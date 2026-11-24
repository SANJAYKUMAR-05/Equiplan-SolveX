import React,{useEffect,useState} from "react";
import {api} from "./client";
type Preview={valid:number;rejected:number;errors:{row:number;id:string;errors:string[]}[]};
type Staff={id:string;name:string;role:"office"|"admin";active:boolean;editable:boolean};
type Cleanup={cutoff:string;dataset_revision:number;students_affected:number;exceptions_to_remove:number};
const errorText=(e:unknown)=>e instanceof Error?e.message:String(e);

export function AdminHousekeeping(){
 const [csv,setCSV]=useState("id,name\ndemo-college-51,Demo Institution 51\n"),[preview,setPreview]=useState<Preview|null>(null);
 const [staff,setStaff]=useState<Staff[]>([]),[cleanup,setCleanup]=useState<Cleanup|null>(null);
 const [busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[demo,setDemo]=useState<boolean|null>(null);
 async function loadStaff(){setStaff(await api<Staff[]>("/admin/staff"))}
 useEffect(()=>{api<{demo:boolean}>("/health").then(async h=>{setDemo(h.demo);if(h.demo)await loadStaff()}).catch(e=>setNotice(errorText(e)))},[]);
 async function action(fn:()=>Promise<void>){setBusy(true);setNotice("");try{await fn()}catch(e){setNotice(errorText(e))}finally{setBusy(false)}}
 if(demo===null)return <p>Loading housekeeping… {notice}</p>;
 if(!demo)return <p>Housekeeping operations are restricted to the synthetic local demo.</p>;
 return <><div className="page-intro"><div><div className="eyebrow">ADMIN WORKSPACE</div><h1>Housekeeping</h1><p>Manage fictional institutions, staff roles and expired date exceptions. Confirm each change explicitly.</p></div></div>
 {notice&&<div role="status" className="notice">{notice}</div>}
 <section className="card"><div className="card-head"><h2>Bulk institution import</h2><p>Paste a CSV with id,name headers or load a CSV file. Up to 100 fictional institutions per batch.</p></div>
 <label>Institution CSV file<input type="file" accept=".csv,text/csv" disabled={busy} onChange={async e=>{const file=e.target.files?.[0];if(file){setPreview(null);if(file.size>50000){setNotice("CSV exceeds 50 KB.");return}setCSV(await file.text())}}}/></label>
 <label>Institution CSV<textarea rows={5} value={csv} disabled={busy} onChange={e=>{setCSV(e.target.value);setPreview(null)}} style={{width:"100%"}}/></label>
 <button disabled={busy||!csv.trim()} onClick={()=>void action(async()=>{setPreview(null);setPreview(await api<Preview>("/admin/institutions/preview","POST",{csv_text:csv}))})}>Preview institutions</button>
 {preview&&<><p>{preview.valid} valid · {preview.rejected} rejected</p>{preview.errors.map(x=><p key={x.row}>Row {x.row}: {x.errors.join("; ")}</p>)}<button disabled={busy||preview.rejected>0||!preview.valid} onClick={()=>void action(async()=>{const result=await api<{imported:number}>("/admin/institutions/import","POST",{csv_text:csv,confirmation:"IMPORT_SYNTHETIC"});setPreview(null);setNotice(result.imported+" institutions imported.")})}>Confirm import of {preview.valid} institutions</button></>}
 </section>
 <section className="card"><div className="card-head"><h2>Synthetic staff management</h2><p>Change roles or disable unbound demo staff. Seeded recovery accounts, externally bound accounts and your own account are protected.</p></div>
 {staff.map(s=><div className="row-line" key={s.id}><div><b>{s.name}</b><p>{s.id} · {s.role} · {s.active?"Active":"Inactive"}</p></div>{s.editable?<div className="inline"><button className="secondary small" disabled={busy} onClick={()=>{if(window.confirm("Change role for "+s.name+"?"))void action(async()=>{await api("/admin/staff/"+encodeURIComponent(s.id),"PATCH",{role:s.role==="office"?"admin":"office",active:s.active,expected_role:s.role,expected_active:s.active});await loadStaff();setNotice("Staff role updated.")})}}>Change to {s.role==="office"?"admin":"office"}</button><button className="ghost small" disabled={busy} onClick={()=>{if(window.confirm((s.active?"Deactivate ":"Activate ")+s.name+"?"))void action(async()=>{await api("/admin/staff/"+encodeURIComponent(s.id),"PATCH",{role:s.role,active:!s.active,expected_role:s.role,expected_active:s.active});await loadStaff();setNotice("Staff account updated.")})}}>{s.active?"Deactivate":"Activate"}</button></div>:<span className="muted">Protected</span>}</div>)}
 <p className="muted">Create new synthetic staff from the Staff page.</p></section>
 <section className="card"><div className="card-head"><h2>Expired availability cleanup</h2><p>Remove only date-specific availability exceptions before the current planning week. Recurring availability, confirmed events, invitations, attendance and audit history are retained.</p></div>
 <button disabled={busy} className="secondary" onClick={()=>void action(async()=>{setCleanup(null);setCleanup(await api<Cleanup>("/admin/cleanup/preview"))})}>Preview expired exceptions</button>
 {cleanup&&<><p>Before {cleanup.cutoff}: {cleanup.exceptions_to_remove} exceptions across {cleanup.students_affected} students.</p><button className="danger" disabled={busy||cleanup.exceptions_to_remove===0} onClick={()=>{if(window.confirm("Permanently remove these expired availability exceptions?"))void action(async()=>{const result=await api<{removed:number}>("/admin/cleanup","POST",{expected_dataset_revision:cleanup.dataset_revision,expected_cutoff:cleanup.cutoff,confirmation:"REMOVE_OLD_EXCEPTIONS"});setCleanup(null);setNotice(result.removed+" expired exceptions removed.")})}}>Remove {cleanup.exceptions_to_remove} expired exceptions</button></>}
 </section></>;
}
