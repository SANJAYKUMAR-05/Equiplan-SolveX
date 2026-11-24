import { meaningfulError } from './model';
import { createClient } from '@supabase/supabase-js';
const url=process.env.NEXT_PUBLIC_SUPABASE_URL, key=process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
export const supabase=url&&key?createClient(url,key,{auth:{persistSession:false,autoRefreshToken:true}}):null;
let token:string|null=typeof window!=='undefined'?window.sessionStorage.getItem('equiplan_demo_token'):null;
export const setToken=(next:string|null)=>{token=next;if(typeof window!=='undefined'){if(next)window.sessionStorage.setItem('equiplan_demo_token',next);else window.sessionStorage.removeItem('equiplan_demo_token')}};
supabase?.auth.onAuthStateChange((_event,session)=>{setToken(session?.access_token??null)});
export async function api<T>(path:string,method='GET',body?:unknown):Promise<T>{
  const r=await fetch(`/api/v1${path}`,{method,headers:{...(token?{Authorization:`Bearer ${token}`}:{ }),...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await r.json();if(!r.ok)throw new Error(meaningfulError(data));return data as T;
}
