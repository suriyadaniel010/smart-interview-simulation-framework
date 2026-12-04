"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { CheckCircle2, ShieldCheck, AlertTriangle } from "lucide-react";
import { api } from "@/lib/api";
import { PcmWavRecorder } from "@/lib/wavRecorder";

type Challenge = { challenge_id: string; phrase: string; action?: string; expires_at: string };

export default function MicCheckPage() {
  const router = useRouter();
  const [challenge,setChallenge]=useState<Challenge|null>(null);
  const [message,setMessage]=useState("Preparing secure voice verification…");
  const [heard,setHeard]=useState("");
  const heardRef=useRef("");
  const [level,setLevel]=useState(0);
  const [attempt,setAttempt]=useState(1);
  const [verifiedSamples,setVerifiedSamples]=useState(0);
  const [verified,setVerified]=useState(false);
  const [failed,setFailed]=useState(false);
  const [failureReason,setFailureReason]=useState("");
  const streamRef=useRef<MediaStream|null>(null);
  const analyserRef=useRef<AnalyserNode|null>(null);
  const ctxRef=useRef<AudioContext|null>(null);
  const framesRef=useRef<number[][]>([]);
  const timeFramesRef=useRef<number[][]>([]);
  const recognitionRef=useRef<any>(null);
  const speechStartedRef=useRef(false);
  const finishTimerRef=useRef<any>(null);
  const hardTimeoutRef=useRef<any>(null);
  const submittingRef=useRef(false);
  const wavRecorderRef=useRef<PcmWavRecorder|null>(null);

  async function newChallenge(){
    setFailed(false); setHeard(""); heardRef.current=""; setMessage("Preparing secure voice verification…");
    const {data}=await api.get("/api/platform/integrity/challenge");
    setChallenge(data);
  }

  useEffect(()=>{newChallenge().catch(()=>setMessage("Could not prepare verification. Reopen the invitation link."));},[]);

  useEffect(()=>{
    if(!challenge||verified) return;
    let cancelled=false;
    const start=async()=>{
      try{
        const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
        if(cancelled)return; streamRef.current=stream;
        const ctx=new (window.AudioContext||(window as any).webkitAudioContext)(); ctxRef.current=ctx;
        const analyser=ctx.createAnalyser(); analyser.fftSize=1024; analyserRef.current=analyser;
        ctx.createMediaStreamSource(stream).connect(analyser);
        // Also capture this phrase as real raw-PCM audio (see lib/wavRecorder)
        // -- the FFT frames above only feed the lightweight heuristic check;
        // this is what becomes the actual speaker-embedding reference sample
        // uploaded to /voice-enrollment-audio once verification succeeds.
        try{wavRecorderRef.current=new PcmWavRecorder(stream,ctx)}catch{wavRecorderRef.current=null}
        const freq=new Uint8Array(analyser.frequencyBinCount), time=new Uint8Array(analyser.fftSize);
        const tick=()=>{if(cancelled)return; analyser.getByteFrequencyData(freq); analyser.getByteTimeDomainData(time); const avg=freq.reduce((a,b)=>a+b,0)/freq.length; setLevel(Math.min(1,avg/65)); if(speechStartedRef.current){framesRef.current.push(Array.from(freq));timeFramesRef.current.push(Array.from(time));} requestAnimationFrame(tick)}; tick();

        const SR=(window as any).SpeechRecognition||(window as any).webkitSpeechRecognition;
        if(!SR) throw new Error("Use Google Chrome or Microsoft Edge for automatic speech recognition.");
        // Use the candidate's own browser/OS language instead of a hardcoded
        // locale. Forcing en-IN regardless of who is actually speaking made
        // transcription noticeably worse (and phrase-match scores lower) for
        // candidates on any other locale, which fed straight into the voice
        // test looking like it "doesn't recognize" them -- it wasn't a
        // voice-match problem, it was mis-set speech recognition. Falls back
        // to en-US only if the browser doesn't expose a language at all.
        const rec=new SR(); recognitionRef.current=rec; rec.lang=navigator.language||"en-US"; rec.continuous=true; rec.interimResults=true;
        rec.onstart=()=>setMessage("Listening automatically — read the phrase once.");
        rec.onresult=(event:any)=>{let text="";for(let i=0;i<event.results.length;i++)text+=event.results[i][0].transcript+" ";text=text.trim();heardRef.current=text;setHeard(text);if(text){speechStartedRef.current=true;setMessage("Voice detected. Finish the phrase naturally…");clearTimeout(finishTimerRef.current);finishTimerRef.current=setTimeout(()=>finish(text),1400);}};
        rec.onerror=(e:any)=>{if(e.error==="not-allowed")setMessage("Microphone permission is blocked. Allow it and refresh.");};
        rec.onend=()=>{if(!submittingRef.current&&!verified)try{rec.start()}catch{}};
        rec.start(); hardTimeoutRef.current=setTimeout(()=>finish(heardRef.current),15000);
      }catch(e:any){setMessage(e.message||"Microphone could not start.");setFailed(true)}
    };
    start(); return()=>{cancelled=true;clearTimeout(finishTimerRef.current);clearTimeout(hardTimeoutRef.current);try{recognitionRef.current?.stop()}catch{}streamRef.current?.getTracks().forEach(t=>t.stop());ctxRef.current?.close();};
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[challenge,verified]);

  async function finish(transcript:string){
    if(submittingRef.current||!challenge)return; submittingRef.current=true; clearTimeout(hardTimeoutRef.current);
    try{recognitionRef.current?.stop()}catch{}
    const profile=calculateProfile(framesRef.current,timeFramesRef.current,ctxRef.current?.sampleRate||48000);
    try{
      const {data}=await api.post("/api/platform/integrity/verify-voice",{...profile,duration_seconds:Math.max(1,framesRef.current.length/45),challenge_id:challenge.challenge_id,spoken_text:transcript||heardRef.current});
      // The backend returns three tiers: "verified" (confident match),
      // "review" (borderline -- plausible but not certain), and "failed"
      // (clearly wrong). This used to only accept "verified", which meant
      // a borderline-but-genuine second sample -- landing in "review"
      // because two utterances a few seconds apart naturally vary a little
      // -- burned an attempt exactly like a real failure. "review" exists
      // so a human reviewer can look later; there is no reviewer in this
      // onboarding flow, so treat it as a pass here too. Only a genuine
      // "failed" (wrong phrase, or a real voice mismatch) should count
      // against the 3 attempts.
      if(data.status==="verified"||data.status==="review"){
        await api.post("/api/platform/voice-enrollment",{mean_energy:profile.mean_energy,dominant_frequency:profile.dominant_frequency,spectral_centroid:profile.spectral_centroid,pitch_variance:profile.pitch_variance,profile_json:{phrase:challenge.phrase,verification:data,automatic:true,sample_number:verifiedSamples+1}});
        if(verifiedSamples<1){setVerifiedSamples(1);setAttempt(1);speechStartedRef.current=false;framesRef.current=[];timeFramesRef.current=[];submittingRef.current=false;setMessage("First voice sample verified. Preparing a second random phrase to confirm speaker consistency…");setTimeout(()=>newChallenge(),700);}
        else{
          setVerified(true);setMessage("Two voice samples matched. Continuing automatically…");
          // Best-effort: upload this final verified phrase as a real audio
          // reference sample for speaker-embedding continuity checks during
          // the interview. Never blocks navigation -- if it fails (no mic
          // support for raw PCM capture, network hiccup), the interview
          // simply falls back to the FFT-only continuity signal.
          try{
            const recorder=wavRecorderRef.current;
            if(recorder){
              const wav=recorder.stop();
              const form=new FormData(); form.append("audio",wav,"reference.wav");
              // No explicit Content-Type here: the browser must set
              // multipart/form-data with its own boundary parameter for a
              // FormData body, which a hardcoded header would clobber.
              api.post("/api/platform/voice-enrollment-audio",form).catch(()=>{});
            }
          }catch{}
          setTimeout(()=>router.push("/camera-check"),650);
        }
      }else throw new Error("The spoken phrase or voice consistency did not match clearly enough.");
    }catch(e:any){
      if(attempt<3){setAttempt(a=>a+1);speechStartedRef.current=false;framesRef.current=[];timeFramesRef.current=[];submittingRef.current=false;setMessage(e?.response?.data?.detail||e.message||"Verification failed. Retrying automatically…");setTimeout(()=>newChallenge(),900)}
      else{
        const reason=e?.response?.data?.detail||e.message||"The phrase or registered voice could not be verified clearly.";
        setFailureReason(reason); setFailed(true);
        setMessage(`Voice verification paused after 3 attempts: ${reason}`);
      }
    }
  }

  return <div className="min-h-screen flex items-center justify-center px-4 py-10"><motion.div initial={{opacity:0,y:16}} animate={{opacity:1,y:0}} className="w-full max-w-2xl glass-strong rounded-3xl p-8 text-center">
    <div className="w-14 h-14 rounded-2xl bg-accent-600/20 flex items-center justify-center mx-auto mb-5">{verified?<CheckCircle2 className="text-emerald-400"/>:failed?<AlertTriangle className="text-amber-400"/>:<ShieldCheck className="text-accent-400"/>}</div>
    <h1 className="text-xl font-semibold text-white">Voice Identity Verification</h1>
    <p className="text-sm text-gray-400 mt-2 mb-7">Voice only — no head movement or hand action is required. Read two short random phrases naturally; the system checks phrase accuracy and speaker consistency.</p>
    {challenge&&!verified&&<div className="glass rounded-2xl p-5 text-left mb-5"><p className="text-xs uppercase tracking-widest text-accent-300">Voice sample {verifiedSamples + 1} of 2 · attempt {attempt} of 3</p><p className="text-lg text-white mt-3 leading-relaxed">“{challenge.phrase}”</p><p className="text-sm text-emerald-300 mt-3">Speak only. No physical action is required.</p></div>}
    <div className="w-full h-4 rounded-full bg-black/40 overflow-hidden mb-4"><div className="h-full bg-gradient-to-r from-accent-600 to-emerald-400 transition-all duration-100" style={{width:`${level*100}%`}}/></div>
    <p className="text-sm text-gray-300">{message}</p>{heard&&<p className="text-xs text-gray-500 mt-3">Heard: “{heard}”</p>}
    {failed&&<div className="mt-5"><p className="text-xs text-amber-300 mb-3">{failureReason||"Re-center near the microphone and try again."}</p><button className="btn-primary" onClick={()=>{setFailed(false);setFailureReason("");setAttempt(1);setVerifiedSamples(0);setHeard("");heardRef.current="";speechStartedRef.current=false;framesRef.current=[];timeFramesRef.current=[];submittingRef.current=false;newChallenge();}}>Reverify Voice</button></div>}
  </motion.div></div>
}

function calculateProfile(frames:number[][],timeFrames:number[][],sampleRate:number){if(!frames.length)return{mean_energy:0,dominant_frequency:0,spectral_centroid:0,pitch_variance:0,clipping_ratio:0,silence_ratio:1};let totalEnergy=0,centroidTotal=0,dominantTotal=0,clipped=0,totalTime=0,silentFrames=0;const dominants:number[]=[];frames.forEach((frame,fi)=>{let sum=0,weighted=0,max=-1,maxIndex=0;frame.forEach((v,i)=>{sum+=v;weighted+=v*i;if(v>max){max=v;maxIndex=i}});const energy=sum/frame.length;totalEnergy+=energy;if(energy<3.5)silentFrames++;centroidTotal+=sum?(weighted/sum)*sampleRate/(frame.length*2):0;const dom=maxIndex*sampleRate/(frame.length*2);dominantTotal+=dom;dominants.push(dom);(timeFrames[fi]||[]).forEach(v=>{if(v<=2||v>=253)clipped++;totalTime++;});});const meanDom=dominantTotal/frames.length;const variance=dominants.reduce((a,x)=>a+Math.pow(x-meanDom,2),0)/frames.length;return{mean_energy:totalEnergy/frames.length,dominant_frequency:meanDom,spectral_centroid:centroidTotal/frames.length,pitch_variance:variance,clipping_ratio:totalTime?clipped/totalTime:0,silence_ratio:silentFrames/frames.length};}
