"use client";
import dynamic from "next/dynamic";
const EquiPlan = dynamic(() => import("../../../legacy/main").then(m => m.App), {
 ssr:false, loading:()=><div style={{padding:"4rem",fontFamily:"system-ui"}}>Loading EquiPlan…</div>
});
export default function Home(){return <EquiPlan/>}
