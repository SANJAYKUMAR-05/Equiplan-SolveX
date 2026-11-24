export type Window={start:number;end:number};
export type Weekly={weekday:number;windows:Window[]};
export type ExceptionDay={day:number;windows:Window[]};
export type Role='student'|'office'|'admin';
export type User={id:string;name:string;role:Role;active:boolean;week_start:string;planning_week_start:string;window_start_day:number;window_end_day:number;window_end_exclusive:string;dataset_revision:number};
export type Profile={id:string;institution:string;city:string;year:number;weekly:Weekly[];exceptions:ExceptionDay[];travel_limit_minutes:number};
export type StudentRecord={id:string;institution_id:string;profile:Profile;revision:number;name?:string};
export type Option={id:string;event:string;day:number;start:number;end:number;city:string|null;mode:'online'|'physical';capacity:number;resources:string[];institutions:string[];years:number[];groups:string[];enabled:boolean};
export type Plan={id:string;title:string;revision:number;state:string;display_state:string;options:Option[];approved_job:string|null;latest_job:{id:string;state:string}|null;invite_count:number};
export type Metrics={allocations:number;unique_students:number;institutions_reached:number;targeted_institutions:number;min_coverage_bp:number;travel_minutes:number;local_count:number;coverage:Record<string,{eligible:number;reached:number;basis_points:number}>};
export type Result={status:string;optimality_proven:boolean;maximum_feasible_allocations:number;participation_floor:number;metrics:Metrics;chosen_options:string[];seconds:number;option_explanations:{option_id:string;event_id:string;state:string;reason:string;allocated:number;feasible_students:number;capacity:number;filter_counts:Record<string,number>;conflicts_with:string[]}[];objective_proof:{stage:string;status:string;value:number|null;bound:number|null}[];violations:string[]};
export type Job={id:string;state:string;stale:boolean;plan_revision:number;snapshot_hash:string;result:Result|null};
export type Invite={id:string;plan_id:string;plan_title?:string;plan_state?:string;student_id:string;student_name?:string;session:Option;rsvp:string;attendance:string;revision:number};
export type Institution={id:string;name:string;active:boolean};
export const days=['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
export const hm=(minute:number)=>`${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
export const minute=(time:string)=>{const [h,m]=time.split(':').map(Number);return h*60+m};
export function dateAt(base:string,offset:number){const d=new Date(`${base}T00:00:00Z`);d.setUTCDate(d.getUTCDate()+offset);return d.toISOString().slice(0,10)}
export function todayIST():string {
 const parts=new Intl.DateTimeFormat("en-US",{timeZone:"Asia/Kolkata",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date());
 const byType=Object.fromEntries(parts.filter(p=>p.type!=="literal").map(p=>[p.type,p.value]));
 return `${byType.year}-${byType.month}-${byType.day}`;
}
export function dateOffset(base:string,date:string){return Math.round((Date.parse(date+'T00:00:00Z')-Date.parse(base+'T00:00:00Z'))/86400000)}
export function sessionLabel(o:Option,base:string){return `${dateAt(base,o.day)} · ${hm(o.start)}–${hm(o.end)} · ${o.mode==='online'?'Online':o.city}`}
export function effective(weekly:Weekly[],exceptions:ExceptionDay[],day:number){return exceptions.find(e=>e.day===day)?.windows??weekly.find(w=>w.weekday===day%7)?.windows??null}
export function splitList(value:string){return value.split(',').map(x=>x.trim()).filter(Boolean)}
export function calendarEvents(base:string,weekly:Weekly[],exceptions:ExceptionDay[],windowStartDay=0){return Array.from({length:28},(_,offset)=>{const day=windowStartDay+offset;const w=effective(weekly,exceptions,day);return (w??[]).map((x,i)=>({id:`${day}-${i}`,title:exceptions.some(e=>e.day===day)?'Date override':'Available',start:`${dateAt(base,day)}T${hm(x.start)}:00`,end:x.end===1440?`${dateAt(base,day+1)}T00:00:00`:`${dateAt(base,day)}T${hm(x.end)}:00`,backgroundColor:exceptions.some(e=>e.day===day)?'#df8e3e':'#37896e',borderColor:'transparent'}))}).flat()}
export function meaningfulError(payload:unknown):string{if(payload&&typeof payload==='object'&&'detail'in payload){const d=(payload as {detail:unknown}).detail;if(typeof d==='string')return d;if(Array.isArray(d))return d.map(v=>v.msg??'Invalid field').join('; ')}return 'Request failed. Please retry.'}
