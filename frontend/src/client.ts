import { meaningfulError } from './model';
import { createClient } from '@supabase/supabase-js';
const env=(import.meta as ImportMeta & {env:Record<string,string|undefined>}).env;
const url=env.VITE_SUPABASE_URL, key=env.VITE_SUPABASE_PUBLISHABLE_KEY;
export const supabase=url&&key?createClient(url,key,{auth:{persistSession:false,autoRefreshToken:true}}):null;
let token:string|null=null;
export const setToken=(next:string|null)=>{token=next};
supabase?.auth.onAuthStateChange((_event,session)=>{setToken(session?.access_token??null)});
export async function api<T>(path:string,method='GET',body?:unknown):Promise<T>{
  const r=await fetch(`/api/v1${path}`,{method,headers:{...(token?{Authorization:`Bearer ${token}`}:{ }),...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await r.json();if(!r.ok)throw new Error(meaningfulError(data));return data as T;
}
