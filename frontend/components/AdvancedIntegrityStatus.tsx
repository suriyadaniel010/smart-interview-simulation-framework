"use client";
import { useEffect,useState } from "react";
export default function AdvancedIntegrityStatus(){
 const [data,setData]=useState<any>(null);
 useEffect(()=>{fetch(`${process.env.NEXT_PUBLIC_API_URL||"http://localhost:8200"}/api/advanced-integrity/health`,{headers:{Authorization:`Bearer ${localStorage.getItem("token")||""}`}}).then(r=>r.ok?r.json():Promise.reject()).then(setData).catch(()=>setData({status:"offline"}))},[])
 return <div className="rounded-xl border border-white/10 bg-black/20 p-3 text-xs text-slate-300"><b>Advanced integrity engine:</b> {data?.status||"checking"}{data?.speaker_backend&&<span> · {data.speaker_backend}</span>}</div>
}
