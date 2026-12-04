"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api, getAdminSessionUser, saveAdminSession } from "@/lib/api";
import { Download, PlayCircle, ShieldAlert, MessageSquareText, UserRound, Bot } from "lucide-react";

type TimelineItem = { kind: string; at: number; speaker?: string; event_type?: string; text?: string; severity?: number; confidence?: number; score?: number; feedback?: string; details?: any };

// Plain-English labels for the raw integrity event_type codes (see WEIGHTS
// in backend/app/services/integrity_service.py for the exhaustive list),
// so a recruiter reading this list doesn't have to guess what
// "camera_disconnected" or "voice_continuity_audio_mismatch" means.
const EVENT_LABELS: Record<string, string> = {
  no_face: "No face visible on camera",
  multiple_faces: "More than one face on camera",
  looking_away: "Looked away from the camera",
  phone_detected: "A phone was visible on camera",
  camera_covered: "Camera was covered",
  camera_disconnected: "Camera was turned off / disconnected",
  tab_hidden: "Switched away from the interview tab",
  tab_returned: "Returned to the interview tab",
  window_blur: "Clicked away from the interview window",
  voice_continuity_mismatch: "Voice sounded different mid-interview",
  voice_continuity_audio_mismatch: "Speaker-match check failed mid-interview",
  voice_mismatch: "Voice did not match the enrolled sample",
  multiple_speakers: "More than one voice was heard",
  verification_failed: "Live voice re-verification failed",
  verification_passed: "Live voice re-verification passed",
  recording_unavailable: "Recording could not start in this browser",
  recording_error: "The recording stopped unexpectedly mid-interview",
  recording_upload_failed: "The recording failed to upload after the interview",
};
function eventLabel(item: TimelineItem): string {
  return EVENT_LABELS[item.event_type || ""] || item.event_type || "Flagged event";
}
// Integrity flags land as a single instant, but whatever caused HR to want
// to look closer (candidate glancing off-screen, a phone appearing, etc.)
// generally started just before that instant fired. Jumping exactly to the
// flagged timestamp usually shows the *aftermath*, not the cause -- so
// flagged moments back up a few seconds first. Ordinary conversation/answer
// markers still jump to the exact moment, since there's no "run-up" to see.
const FLAG_LEAD_IN_SECONDS = 5;

export default function InterviewReplayPage() {
  const params = useParams<{id:string}>();
  const router = useRouter();
  const [authorized, setAuthorized] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [manifest, setManifest] = useState<any>(null);
  const [videoUrl, setVideoUrl] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const user = getAdminSessionUser();
    if (!user) { router.replace("/login"); return; }
    if (!user.is_admin) { router.replace("/dashboard"); return; }
    setAuthorized(true);
    let objectUrl = "";
    Promise.all([
      api.get(`/api/platform/admin/interviews/${params.id}/replay`),
      api.get(`/api/platform/recording/${params.id}`, { responseType: "blob" }),
    ]).then(([m, r]) => {
      setManifest(m.data); objectUrl = URL.createObjectURL(r.data); setVideoUrl(objectUrl);
    }).catch((e) => setError(e?.response?.data?.detail || "Replay is not available."));
    return () => { if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [params.id, router]);


  async function downloadRecording() {
    try {
      const response = await api.get(`/api/platform/recording/${params.id}`, { responseType: "blob" });
      const url = URL.createObjectURL(response.data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `interview_${params.id}.webm`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (e: any) {
      setError(e?.response?.data?.detail || "Recording download failed.");
    }
  }

  const timeline: TimelineItem[] = useMemo(() => manifest?.timeline || [], [manifest]);
  const flagged: TimelineItem[] = useMemo(() => timeline.filter((item) => item.kind === "integrity"), [timeline]);
  function seek(seconds:number) { if (videoRef.current) { videoRef.current.currentTime = Math.max(0, seconds); videoRef.current.play().catch(()=>undefined); } }
  // Flagged (integrity) moments jump 5 seconds before the flag itself, so
  // HR sees the run-up to it -- what the candidate was doing right before
  // -- instead of landing exactly on the flag and missing the cause.
  // Conversation/answer entries have no "cause" to show, so they still jump
  // to their exact timestamp.
  function seekToEvent(item: TimelineItem) { seek(item.kind === "integrity" ? item.at - FLAG_LEAD_IN_SECONDS : item.at); }
  function clock(seconds:number) { const m=Math.floor(seconds/60); const s=Math.floor(seconds%60); return `${m}:${String(s).padStart(2,"0")}`; }
  function severityColor(severity?: number): string {
    const s = severity || 0;
    if (s >= 20) return "text-rose-300 border-rose-500/40";
    if (s >= 10) return "text-amber-300 border-amber-500/40";
    return "text-cyan-300 border-cyan-500/30";
  }

  if (!authorized) return <div className="min-h-screen p-8 text-gray-300">Checking recruiter access…</div>;
  if (error) return <div className="min-h-screen p-8 text-red-300">{error}</div>;
  if (!manifest) return <div className="min-h-screen p-8 text-gray-300">Preparing synchronized replay…</div>;
  const interview=manifest.interview;
  return <main className="min-h-screen px-5 py-8">
    <div className="max-w-7xl mx-auto">
      <div className="flex flex-wrap justify-between gap-4 items-end">
        <div><p className="text-cyan-300 text-xs uppercase tracking-[.2em]">Recruiter Evidence Replay</p><h1 className="text-3xl text-white font-semibold mt-2">{interview.candidate_name}</h1><p className="text-gray-400">{interview.role} · Score {interview.overall_score ?? "—"} · Integrity {interview.integrity_score ?? "—"}</p></div>
        <button onClick={downloadRecording} className="btn-secondary flex gap-2 items-center"><Download size={16}/> Download recording</button>
      </div>
      {/* Stacked layout: the recording sits at half-screen size, centered,
          with the flagged-moments/timeline list below it (not side-by-side).
          On narrow screens the video falls back to full width so it isn't
          squeezed unreadably small. */}
      <div className="flex flex-col gap-5 mt-6">
        <section className="glass-strong rounded-2xl overflow-hidden w-full lg:w-1/2 mx-auto">
          <video ref={videoRef} src={videoUrl} controls playsInline className="w-full aspect-video bg-black object-contain"/>
          <div className="p-4 grid sm:grid-cols-3 gap-3 text-sm">
            <div className="glass rounded-xl p-3"><span className="text-gray-500">Decision</span><p className="text-white mt-1">{interview.decision || "Pending"}</p></div>
            <div className="glass rounded-xl p-3"><span className="text-gray-500">Duration</span><p className="text-white mt-1">{clock(interview.duration_seconds || 0)}</p></div>
            <div className="glass rounded-xl p-3"><span className="text-gray-500">Evidence events</span><p className="text-white mt-1">{timeline.length}</p></div>
          </div>
          <div className="px-4 pb-4">
            <h3 className="text-white font-semibold text-sm">Flagged moments {flagged.length > 0 && <span className="text-gray-500 font-normal">({flagged.length})</span>}</h3>
            {flagged.length === 0 ? (
              <p className="text-xs text-gray-500 mt-2">No integrity flags were raised during this interview — the candidate stayed on camera and on-tab for the full session, so there is nothing to review here.</p>
            ) : (
              <>
                <p className="text-xs text-gray-500 mt-1">Click a flag to jump to {FLAG_LEAD_IN_SECONDS} seconds before it happened, so you can see what led up to it.</p>
                <div className="flex flex-wrap gap-2 mt-3">
                  {flagged.map((item, index) => (
                    <button
                      key={`flag-${index}`}
                      onClick={() => seekToEvent(item)}
                      title={eventLabel(item)}
                      className={`text-xs rounded-full border px-3 py-1.5 glass hover:brightness-125 transition ${severityColor(item.severity)}`}
                    >
                      {/* Previously just "12:34 · flagged" -- a recruiter had to
                          hover every single chip to find out what was actually
                          flagged. The real reason (e.g. "Camera was covered")
                          is now right on the chip. */}
                      {clock(item.at)} · {eventLabel(item)}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </section>
        <section className="glass-strong rounded-2xl p-4 w-full max-h-[520px] overflow-auto">
          <h2 className="text-white font-semibold">Synchronized timeline</h2>
          <p className="text-xs text-gray-500 mt-1">Select any event to jump to the matching moment in the candidate recording (flagged moments jump {FLAG_LEAD_IN_SECONDS}s early).</p>
          <div className="space-y-2 mt-4">{timeline.map((item,index)=>
            <button key={`${item.kind}-${index}`} onClick={()=>seekToEvent(item)} className={`w-full text-left glass rounded-xl p-3 hover:border-cyan-400/40 border transition ${item.kind==="integrity" ? severityColor(item.severity) : "border-transparent"}`}>
              <div className="flex justify-between gap-3"><span className="text-xs text-cyan-300">{clock(item.at)}</span><span className="text-[10px] uppercase text-gray-500">{item.kind === "integrity" ? "flagged" : item.kind}</span></div>
              <div className="flex gap-2 mt-2">{item.kind==="integrity"?<ShieldAlert size={15} className="text-amber-300"/>:item.speaker==="candidate"?<UserRound size={15} className="text-emerald-300"/>:item.speaker==="interviewer"?<Bot size={15} className="text-violet-300"/>:<MessageSquareText size={15}/>}<p className="text-sm text-gray-200 line-clamp-3">{item.text || (item.kind === "integrity" ? eventLabel(item) : item.event_type) || item.feedback || "Recorded event"}</p></div>
              {item.score != null && <p className="text-xs text-gray-500 mt-2">Answer score: {item.score}/10</p>}
            </button>
          )}</div>
        </section>
      </div>
    </div>
  </main>;
}
