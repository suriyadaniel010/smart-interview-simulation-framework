"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { api, saveSession } from "@/lib/api";
import { BrainCircuit, CheckCircle2, Loader2, ShieldCheck, Sparkles } from "lucide-react";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [fullName,setFullName]=useState(""); const [email,setEmail]=useState(""); const [password,setPassword]=useState("");
  const [college,setCollege]=useState(""); const [branch,setBranch]=useState("");

  async function handleSubmit(e: React.FormEvent){
    e.preventDefault(); setError(""); setLoading(true);
    try {
      const endpoint=mode==="login"?"/api/auth/login":"/api/auth/register";
      const payload=mode==="login"?{email,password}:{full_name:fullName,email,password,college,branch};
      const {data}=await api.post(endpoint,payload); saveSession(data.user); router.push("/dashboard");
    } catch(err:any){ setError(err?.response?.data?.detail||"Unable to continue. Please verify your details."); }
    finally{setLoading(false)}
  }

  return <main className="relative min-h-screen overflow-hidden bg-[#030712] px-4 py-8 flex items-center justify-center">
    <div className="absolute inset-0 login-grid opacity-40" />
    <motion.div className="absolute -top-28 -left-20 h-96 w-96 rounded-full bg-blue-600/25 blur-3xl" animate={{x:[0,45,0],y:[0,30,0]}} transition={{duration:10,repeat:Infinity}} />
    <motion.div className="absolute -bottom-32 -right-16 h-[28rem] w-[28rem] rounded-full bg-cyan-500/20 blur-3xl" animate={{x:[0,-35,0],y:[0,-25,0]}} transition={{duration:12,repeat:Infinity}} />

    <motion.section initial={{opacity:0,y:20}} animate={{opacity:1,y:0}} className="relative z-10 grid w-full max-w-5xl overflow-hidden rounded-[2rem] border border-white/10 bg-slate-950/75 shadow-2xl backdrop-blur-2xl lg:grid-cols-[1.1fr_.9fr]">
      <div className="relative hidden min-h-[650px] overflow-hidden p-12 lg:flex lg:flex-col lg:justify-between">
        <div className="absolute inset-0 bg-gradient-to-br from-blue-700/35 via-slate-950/40 to-cyan-500/15" />
        <div className="relative">
          <div className="mb-10 inline-flex items-center gap-2 rounded-full border border-blue-300/20 bg-blue-400/10 px-4 py-2 text-xs font-medium text-blue-200"><Sparkles size={14}/> Campus Placement Intelligence</div>
          <h1 className="max-w-xl text-5xl font-semibold leading-tight text-white">Practice interviews that feel structured, fair and professional.</h1>
          <p className="mt-6 max-w-lg text-base leading-7 text-slate-300">An adaptive Machine Learning interview experience designed for engineering students, with voice interaction, camera monitoring and actionable feedback.</p>
        </div>
        <div className="relative grid gap-4">
          {["Easy, student-focused technical questions","Contextual follow-ups for partial answers","Round-wise evaluation with professional reports"].map((x)=><div key={x} className="flex items-center gap-3 text-sm text-slate-200"><CheckCircle2 className="text-cyan-300" size={18}/>{x}</div>)}
        </div>
      </div>

      <div className="p-6 sm:p-10 lg:p-12 flex flex-col justify-center">
        <div className="mb-8 flex items-center gap-3"><div className="grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-br from-blue-500 to-cyan-400 shadow-lg shadow-blue-500/20"><BrainCircuit className="text-white"/></div><div><h2 className="text-xl font-semibold text-white">AI Interview Studio</h2><p className="text-xs text-slate-400">Machine Learning Engineer · Fresher Track</p></div></div>
        <div className="mb-7 grid grid-cols-2 rounded-2xl border border-white/5 bg-white/[.035] p-1.5">
          {(["login","register"] as const).map(m=><button type="button" key={m} onClick={()=>{setMode(m);setError("")}} className={`rounded-xl py-2.5 text-sm font-medium transition ${mode===m?"bg-blue-600 text-white shadow-lg":"text-slate-400 hover:text-white"}`}>{m==="login"?"Sign In":"Create Account"}</button>)}
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          {mode==="register"&&<input className="input-field" placeholder="Full name" value={fullName} onChange={e=>setFullName(e.target.value)} required/>}
          <input className="input-field" type="email" placeholder="Email address" value={email} onChange={e=>setEmail(e.target.value)} required/>
          <input className="input-field" type="password" placeholder="Password" value={password} onChange={e=>setPassword(e.target.value)} minLength={8} required/>
          {mode==="register"&&<div className="grid gap-3 sm:grid-cols-2"><input className="input-field" placeholder="College" value={college} onChange={e=>setCollege(e.target.value)}/><input className="input-field" placeholder="Branch" value={branch} onChange={e=>setBranch(e.target.value)}/></div>}
          {error&&<p className="rounded-xl border border-red-400/20 bg-red-500/10 px-4 py-3 text-sm text-red-300">{error}</p>}
          <button disabled={loading} className="btn-primary mt-2 flex w-full items-center justify-center gap-2 py-3.5">{loading&&<Loader2 className="animate-spin" size={18}/>} {mode==="login"?"Enter Interview Dashboard":"Create Candidate Profile"}</button>
        </form>
        <div className="mt-7 flex items-center justify-center gap-2 text-xs text-slate-500"><ShieldCheck size={15}/> Secure candidate session</div>
      </div>
    </motion.section>
  </main>
}
