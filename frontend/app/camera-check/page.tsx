"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import CameraMonitor, { CameraAvailability, FacePose } from "@/components/CameraMonitor";
import { AlertTriangle, Camera, CheckCircle2, Loader2, ShieldCheck } from "lucide-react";

const STEPS = [
  { key: "center", label: "Look straight at the camera" },
  { key: "right", label: "Turn your face slightly to the right" },
  { key: "up", label: "Look slightly up" },
  { key: "left", label: "Turn your face slightly to the left" },
  { key: "down", label: "Look slightly down" },
] as const;

export default function CameraCheckPage() {
  const router = useRouter();
  const [availability, setAvailability] = useState<CameraAvailability>("initializing");
  const [message, setMessage] = useState("Starting camera and face tracker…");
  const [step, setStep] = useState(0);
  const [stable, setStable] = useState(0);
  const [complete, setComplete] = useState(false);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(1);

  useEffect(() => {
    if (complete || failed || availability !== "available") return;
    const timer = setTimeout(() => {
      if (attempt < 3) {
        setAttempt((v) => v + 1); setStable(0);
        setMessage(`Could not confirm ${STEPS[step].label.toLowerCase()}. Re-center and try that direction again.`);
      } else {
        setFailed(true);
        setMessage(`Face verification paused after 3 attempts on: ${STEPS[step].label}. Check lighting, keep one face visible, then retry.`);
      }
    }, 9000);
    return () => clearTimeout(timer);
  }, [availability, complete, failed, step, attempt]);

  const onPose = useCallback((pose: FacePose) => {
    if (complete || step >= STEPS.length) return;
    const target = STEPS[step].key;
    const ok = target === "center" ? Math.abs(pose.yaw) < 0.16 && Math.abs(pose.pitch) < 0.16
      : target === "right" ? pose.yaw < -0.24
      : target === "left" ? pose.yaw > 0.24
      : target === "up" ? pose.pitch < -0.16
      : pose.pitch > 0.16;
    if (!ok) { setStable(0); return; }
    setStable((v) => {
      const next = v + 1;
      if (next >= 3) {
        const nextStep = step + 1;
        if (nextStep >= STEPS.length) {
          setComplete(true); setMessage("Face liveness verified. Starting interview…");
          setTimeout(() => router.push("/interview"), 650);
        } else { setStep(nextStep); setAttempt(1); setMessage("Good. Continue with the next direction."); }
        return 0;
      }
      return next;
    });
  }, [complete, step, router]);

  return <div className="min-h-screen flex items-center justify-center px-4 py-8">
    <motion.div initial={{opacity:0,y:12}} animate={{opacity:1,y:0}} className="w-full max-w-2xl glass-strong rounded-3xl p-7">
      <div className="flex items-center gap-3 mb-4"><div className="w-11 h-11 rounded-2xl bg-accent-600/20 flex items-center justify-center"><ShieldCheck className="text-accent-400"/></div><div><h1 className="text-xl font-semibold text-white">Fast Face Liveness Check</h1><p className="text-xs text-gray-400 mt-1">Voice verification is complete. Follow five quick face directions.</p></div></div>
      <CameraMonitor active={true} onViolation={()=>{}} onFacePose={onPose} onAvailabilityChange={(a,m)=>{setAvailability(a);if(a!=="available")setMessage(m)}} />
      <div className="mt-4 glass rounded-2xl p-4">
        {availability === "initializing" && <p className="text-accent-300 flex gap-2"><Loader2 size={16} className="animate-spin"/> {message}</p>}
        {availability === "unavailable" && <p className="text-amber-300 flex gap-2"><AlertTriangle size={16}/>Camera is required for face liveness. Allow camera access and use Retry Camera.</p>}
        {availability === "available" && !complete && !failed && <><p className="text-xs uppercase tracking-widest text-gray-500">Step {step+1} of {STEPS.length} · attempt {attempt} of 3</p><p className="text-lg text-white mt-2 flex gap-2 items-center"><Camera size={18} className="text-accent-300"/>{STEPS[step].label}</p><div className="grid grid-cols-5 gap-2 mt-4">{STEPS.map((s,i)=><div key={s.key} className={`h-2 rounded-full ${i<step?"bg-emerald-400":i===step?"bg-accent-400":"bg-white/10"}`}/>)}</div></>}
        {failed && <div><p className="text-amber-300 flex gap-2"><AlertTriangle size={16}/>{message}</p><button className="btn-primary mt-4" onClick={()=>{setFailed(false);setAttempt(1);setStep(0);setStable(0);setMessage("Reverification started. Look straight at the camera.");}}>Reverify Face</button></div>}
        {complete && <p className="text-emerald-300 flex gap-2"><CheckCircle2 size={18}/>Face liveness verified. Starting interview…</p>}
      </div>
    </motion.div>
  </div>;
}
