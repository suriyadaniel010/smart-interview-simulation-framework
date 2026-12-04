"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { api, resolveAudioUrl } from "@/lib/api";
import { VoiceEngine, speakText, getInterviewerAudioStream, playCue, speakCueWithBrowser, unlockAudioPlayback } from "@/lib/voice";
import { PcmWavRecorder } from "@/lib/wavRecorder";
import CameraMonitor, { CameraAvailability, ProctoringViolation } from "@/components/CameraMonitor";
import { Mic, AlertTriangle, Clock3, ShieldCheck, Video } from "lucide-react";
import { PauseDetector, estimateNervousness, decideCue, CueKind } from "@/lib/conversationalCues";

import RealisticInterviewer from "@/components/RealisticInterviewer";

interface CuePhraseEntry {
  text: string;
  tts_audio_url: string;
}
interface CuePhraseBank {
  good: CuePhraseEntry[];
  refocus: CuePhraseEntry[];
  encourage: CuePhraseEntry[];
  integrity_warning: CuePhraseEntry[];
  integrity_terminate: CuePhraseEntry[];
}

type Phase = "loading" | "speaking" | "listening" | "processing" | "ended";

interface QuestionState {
  interview_id: string;
  question_id: string;
  question_text: string;
  display_question?: string;
  opening_message?: string;
  round_name?: string;
  tts_audio_url?: string;
  // True for the "let's move on to the next round" prompt between rounds
  // (see is_checkpoint in adaptive_engine.py). It is not a real scored
  // question, so silence here should quietly auto-continue after a short
  // pause instead of nudging/terminating like a real unanswered question
  // does -- see CHECKPOINT_NO_RESPONSE_MS below.
  is_checkpoint?: boolean;
  // True once the candidate has already said they're not ready yet and the
  // interviewer replied "okay, I will wait" (see is_checkpoint_waiting in
  // adaptive_engine.py). While this is active: proctoring flags are
  // suppressed (stepping out of frame to collect your thoughts isn't a
  // violation) and the no-response window is the longer
  // CHECKPOINT_WAITING_NO_RESPONSE_MS instead of the initial one.
  is_checkpoint_waiting?: boolean;
}

const NO_RESPONSE_STAGE_DELAYS = [25000, 20000, 15000];
const CHECKPOINT_NO_RESPONSE_MS = 10000;
const CHECKPOINT_WAITING_NO_RESPONSE_MS = 20000;
const ROUND_LABELS: Record<string, string> = {
  ml_basics: "Round 1 · Professional Introduction & Career Profile",
  data_and_evaluation: "Round 2 · Core Machine Learning Competency",
  algorithms_and_application: "Round 3 · Algorithms, Reasoning & Practical Application",
  project_and_workplace: "Round 4 · Real-World Problem Solving & Deployment",
};

// Pure canvas helper for the recorded-video warning banner (see draw() inside
// startRecording below). Canvas fillText never wraps on its own, so a long
// warning message would otherwise run off the edge of the 1280px recording
// frame instead of staying readable.
function wrapCanvasText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string[] {
  const words = text.split(" ");
  const lines: string[] = [];
  let line = "";
  for (const word of words) {
    const attempt = line ? `${line} ${word}` : word;
    if (line && ctx.measureText(attempt).width > maxWidth) {
      lines.push(line);
      line = word;
    } else {
      line = attempt;
    }
  }
  if (line) lines.push(line);
  return lines;
}

export default function InterviewPage() {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("loading");
  const [current, setCurrent] = useState<QuestionState | null>(null);
  const [roundName, setRoundName] = useState("ml_basics");
  const [amplitude, setAmplitude] = useState(0);
  const [interimText, setInterimText] = useState("");
  const [lastFeedback, setLastFeedback] = useState<string | null>(null);
  const [warnings, setWarnings] = useState(0);
  const [statusMessage, setStatusMessage] = useState("");
  const [roundResult, setRoundResult] = useState<any | null>(null);
  const [cameraAvailability, setCameraAvailability] = useState<CameraAvailability>("initializing");
  const cameraAvailabilityRef = useRef<CameraAvailability>("initializing");
  const [secondsLeft, setSecondsLeft] = useState(600);
  const [integrityScore, setIntegrityScore] = useState(100);
  // Gates the whole interview start behind one explicit click (see
  // unlockAudioPlayback in lib/voice.ts) -- without it, the interviewer's
  // voice and the avatar's lip-sync silently never worked because the
  // browser had never seen a user gesture on THIS document before the
  // first speakText() call.
  const [audioUnlocked, setAudioUnlocked] = useState(false);
  // Purely a UX pace-setter: the previous version flipped straight from the
  // "Enable sound" tap into the interview UI in the same instant, which felt
  // like the click hadn't registered/done anything before the interviewer
  // was already mid-question. This keeps the overlay up a little longer with
  // visible "Connecting..." feedback so the transition reads as deliberate.
  const [enablingAudio, setEnablingAudio] = useState(false);
  const [lowIntegrityAlerted, setLowIntegrityAlerted] = useState(false);
  // Two harder thresholds on top of the <60 nudge above: below 50 is a loud,
  // unmissable warning (spoken aloud, not just shown, since a candidate deep
  // in answering a question may not be looking at the screen text right
  // then), and below 40 ends the interview automatically. below50Alerted is
  // a one-shot latch like lowIntegrityAlerted (re-arms if the score climbs
  // back to 50+); terminatedForIntegrityRef guards the actual termination so
  // it can only ever fire once even though setState is async.
  const [below50Alerted, setBelow50Alerted] = useState(false);
  const terminatedForIntegrityRef = useRef(false);
  const [recordingEnabled, setRecordingEnabled] = useState(true);
  const [recordingFailed, setRecordingFailed] = useState(false);
  // True only once a MediaRecorder has actually been created and .start()
  // has actually run -- see startRecording below. The old "REC" badge was
  // shown purely from recordingEnabled (which defaults to true and stays
  // true unless something throws), so a candidate could watch a red "REC"
  // indicator for the entire interview while startRecording() had in fact
  // never successfully started -- e.g. because candidateVideoStreamRef
  // never became ready before both of its one-shot retry timers fired, a
  // real and completely silent way to end up with zero seconds of actual
  // recording and no visible sign anything was wrong. This is what a
  // recording "not present" for HR review with no warning shown to the
  // candidate looks like from the inside.
  const [recordingActive, setRecordingActive] = useState(false);
  const [integrityAlert, setIntegrityAlert] = useState<{title:string;message:string}|null>(null);
  // Mirrors integrityAlert into a ref the recording canvas's draw() loop can
  // read every frame (see startRecording below). draw() is a plain closure
  // set up once when recording starts -- it cannot see later React state
  // updates directly, only whatever a ref it captured points to *right now*.
  // This is what lets any big on-screen warning (camera violations, tab
  // switching, low integrity score, voice mismatch) also appear baked into
  // the recorded video for HR review, not just live on the candidate's
  // screen.
  const activeWarningRef = useRef<{ title: string; message: string } | null>(null);
  // ---------------------------------------------------------------------
  // Big red warning screen system (live proctoring flags, tab switch, ...).
  //
  // Every live warning is kept in alertsRef. A warning stays on screen for as
  // long as its condition lasts ("sticky") and for a short hold time after it
  // ends, so it is always seen by the candidate AND is always long enough to
  // be baked into the recorded video for HR. The top warning is mirrored
  // straight into activeWarningRef (not only through React state) because
  // when the candidate switches tab the browser throttles React/animation
  // work -- the recorder reads this ref directly so the banner is still drawn
  // into the video the whole time the candidate is away.
  type LiveAlert = { title: string; message: string; sticky: boolean; until: number };
  const alertsRef = useRef<Record<string, LiveAlert>>({});
  const liveFlagKeysRef = useRef<Set<string>>(new Set());
  const legacyAlertRef = useRef<{ title: string; message: string } | null>(null);
  const [liveAlert, setLiveAlert] = useState<{ title: string; message: string } | null>(null);
  const ALERT_PRIORITY = ["tab", "phone_detected", "multiple_faces", "multiple_voices", "looking_away", "no_face", "camera_covered"];
  const applyAlerts = useCallback(() => {
    const now = Date.now();
    for (const k of Object.keys(alertsRef.current)) {
      const a = alertsRef.current[k];
      if (!a.sticky && a.until <= now) delete alertsRef.current[k];
    }
    const keys = Object.keys(alertsRef.current).sort((a, b) => {
      const ia = ALERT_PRIORITY.indexOf(a), ib = ALERT_PRIORITY.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    const top = keys.length ? { title: alertsRef.current[keys[0]].title, message: alertsRef.current[keys[0]].message } : null;
    activeWarningRef.current = top || legacyAlertRef.current;
    setLiveAlert((prev) => (prev?.title === top?.title && prev?.message === top?.message ? prev : top));
  }, []);
  const raiseAlert = useCallback((key: string, title: string, message: string, opts: { sticky?: boolean; holdMs?: number } = {}) => {
    const now = Date.now();
    const existing = alertsRef.current[key];
    alertsRef.current[key] = {
      title, message,
      sticky: opts.sticky ?? false,
      // minimum on-screen time so even a short event is clearly visible/recorded
      until: Math.max(existing?.until ?? 0, now + (opts.holdMs ?? 4000)),
    };
    applyAlerts();
  }, [applyAlerts]);
  const clearAlert = useCallback((key: string, afterMs = 2500) => {
    const a = alertsRef.current[key];
    if (!a) return;
    a.sticky = false;
    a.until = Math.max(a.until, Date.now() + afterMs);
    applyAlerts();
  }, [applyAlerts]);
  // setInterval (unlike requestAnimationFrame) keeps running in a hidden tab.
  useEffect(() => { const id = setInterval(applyAlerts, 250); return () => clearInterval(id); }, [applyAlerts]);
  useEffect(() => { legacyAlertRef.current = integrityAlert; applyAlerts(); }, [integrityAlert, applyAlerts]);
  const shownAlert = liveAlert || integrityAlert;
  const [detectorStatus, setDetectorStatus] = useState<{ face: boolean; phone: boolean }>({ face: false, phone: false });
  // True only while the currently-shown integrityAlert is the tab-switch
  // banner set by the visibility-change effect below -- lets that effect
  // dismiss its own banner the instant focus returns without accidentally
  // clobbering some other unrelated alert (a voice-integrity warning, a low
  // score warning) that might be showing at the same moment.
  const tabWarningActiveRef = useRef(false);
  // Mirrors the current question text and the candidate's live speech-to-text
  // transcript into refs the recording canvas's draw() loop can read every
  // frame -- same reasoning as activeWarningRef above: draw() is a
  // long-lived closure that cannot see later React state directly, only
  // whatever a ref it captured points to *right now*. This is what lets the
  // question being asked and what the candidate is saying, as it's being
  // said, also appear baked into the recorded video for HR review -- not
  // just live on the candidate's screen.
  const currentQuestionRef = useRef<string>("");
  useEffect(() => { currentQuestionRef.current = current?.display_question || current?.question_text || ""; }, [current]);
  const transcriptBoxRef = useRef<HTMLDivElement | null>(null);
  const liveTranscriptRef = useRef<string>("");
  useEffect(() => {
    liveTranscriptRef.current = interimText || "";
    const box = transcriptBoxRef.current;
    if (box) box.scrollTop = box.scrollHeight; // keep the newest words in view; everything above stays in the box
  }, [interimText]);

  const voiceEngineRef = useRef<VoiceEngine | null>(null);
  const noResponseStageRef = useRef(0);
  const noResponseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Bumped once per askQuestion() call and captured by every async callback
  // that leads to "this question is done, move on" (speakText's onEnded ->
  // startListening, and the no-response nudge chain). Browsers do not
  // guarantee that a cancelled <audio>/speechSynthesis utterance's onended
  // fires before a *new* one starts speaking -- Chrome in particular can
  // deliver a stale onended a beat late, after the next question has already
  // begun. Without this guard that stale callback would call startListening()
  // (and later fire the "I am waiting for your response" nudge) for a
  // question that is no longer being asked, which is exactly what candidates
  // reported as the nudge firing "before" (really: during/over) the next
  // question. Every place that schedules a follow-up now checks its captured
  // token against this ref and silently no-ops if a newer question has since
  // started.
  const questionTokenRef = useRef(0);
  const hasSpokenRef = useRef(false);
  const interviewIdRef = useRef<string>("");
  const deadlineRef = useRef<number>(Date.now() + 10 * 60 * 1000);
  const candidateVideoStreamRef = useRef<MediaStream | null>(null);
  const recordingRef = useRef<MediaRecorder | null>(null);
  const recordingChunksRef = useRef<Blob[]>([]);
  const startRequestedRef = useRef(false);
  const lastInterviewerSpeechRef = useRef("");
  const aiSpeakingRef = useRef(false);
  // True while the candidate has already said they're not ready at a round
  // checkpoint and the interviewer said it would wait (is_checkpoint_waiting
  // -- see adaptive_engine.py). Proctoring flags are suppressed for this
  // whole window: someone who just asked for a moment stepping out of frame
  // to think is not a proctoring concern.
  const checkpointWaitingRef = useRef(false);
  // Updated by CameraMonitor's onFacePresence on every detection frame --
  // independent of (and not cooldown-gated like) the violation-reporting
  // path, so askQuestion can check "is a face visible right now" before it
  // speaks a new question. Defaults to true so a session where the camera
  // never becomes available (emergency camera-free mode) or hasn't reported
  // yet never blocks the interview on a presence check it can't answer.
  const candidatePresentRef = useRef(true);
  const recordingUploadedRef = useRef(false);
  const recordingMimeRef = useRef<string>("video/webm");
  const recordingVideoRef = useRef<HTMLVideoElement | null>(null);
  const recordingCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const recordingDrawRafRef = useRef<number>(0);
  const recordingHiddenTickerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const answerProfileRef = useRef<{ctx:AudioContext,analyser:AnalyserNode,frames:number[][],time:number[][],ownStream:MediaStream|null,wavRecorder:PcmWavRecorder|null}|null>(null);
  const recordingRetryTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const recordingRetryDeadlineRef = useRef<number>(0);

  // Live conversational-cue state (see lib/conversationalCues.ts). Cue
  // decisions themselves are instant/local; the one network call this
  // feature makes (preview-answer) is naturally debounced because it only
  // fires from a detected pause, not on a fixed timer.
  const cuePhrasesRef = useRef<CuePhraseBank | null>(null);
  const pauseDetectorRef = useRef(new PauseDetector());
  const firedCueKindsRef = useRef<Set<CueKind>>(new Set());
  const answerStartedAtRef = useRef<number>(0);

  const clearNoResponseTimer = () => {
    if (noResponseTimerRef.current) clearTimeout(noResponseTimerRef.current);
  };

  const sendIntegrityEvent = useCallback(async (eventType: string, severity = 5, confidence = 0.7, details: Record<string, any> = {}) => {
    if (!interviewIdRef.current) return;
    try {
      const { data } = await api.post("/api/platform/integrity-event", {
        interview_id: interviewIdRef.current,
        event_type: eventType,
        severity,
        confidence,
        details,
      });
      setIntegrityScore(data.integrity_score);
      if (data.terminated) { setStatusMessage("Repeated high-confidence integrity failures were detected. The interview is being terminated for recruiter review."); setPhase("ended"); stopAndUploadRecording().finally(()=>setTimeout(()=>router.push(`/report/${interviewIdRef.current}`),1200)); }
      else if (data.action === "review_or_terminate") setStatusMessage("Final integrity warning: if this continues, the interview may be terminated.");
      else if (data.action === "verification_challenge") setStatusMessage("Integrity warning: a live identity verification is required. Continued mismatch may terminate the interview.");
      else if (data.action === "warning") setStatusMessage("Integrity warning recorded. Please face the camera and ensure only you are answering.");
    } catch (error) {
      console.warn("Integrity telemetry failed", error);
    }
  }, []);

  const stopAndUploadRecording = useCallback(async () => {
    const recorder = recordingRef.current;
    // Previously: if the recorder was already "inactive" here, this bailed
    // out immediately and NEVER uploaded anything -- including whatever
    // chunks had already been collected. MediaRecorder can go inactive on
    // its own mid-interview (an internal error, a track ending) with nothing
    // in this app noticing at the time, and that silent death is exactly
    // what turns "the interview clearly recorded on screen" into
    // "Recordings Ready: 0" for HR: minutes of real footage sitting in
    // memory, discarded here because the recorder object itself had already
    // stopped by the time this ran. Only *skip the .stop() call* when it's
    // already inactive -- still fall through and upload whatever chunks
    // exist.
    if (recorder && recorder.state !== "inactive") {
      await new Promise<void>((resolve) => {
        recorder.addEventListener("stop", () => resolve(), { once: true });
        try { recorder.stop(); } catch { resolve(); }
      });
    }
    cancelAnimationFrame(recordingDrawRafRef.current);
    if (recordingHiddenTickerRef.current) { clearInterval(recordingHiddenTickerRef.current); recordingHiddenTickerRef.current = null; }
    if (!recordingChunksRef.current.length || !interviewIdRef.current || recordingUploadedRef.current) return;
    // Re-send consent right before uploading. The one-shot consent call made
    // when recording started can fail silently on a transient network blip;
    // if it never reached the server, the upload below would otherwise be
    // rejected outright and the whole recording -- captured perfectly fine on
    // the candidate's side -- would just vanish with no visible error.
    try { await api.post("/api/platform/recording/consent", { interview_id: interviewIdRef.current, consent: true }); } catch { /* the upload call below will surface any real failure */ }
    const mime = recorder?.mimeType || recordingMimeRef.current || "video/webm";
    const ext = mime.includes("mp4") ? "mp4" : "webm";
    const blob = new Blob(recordingChunksRef.current, { type: mime });
    const form = new FormData();
    form.append("interview_id", interviewIdRef.current);
    // The stored extension must match the real container (mp4 on Safari,
    // webm elsewhere) -- the backend now serves it back with a matching
    // Content-Type, and a mislabeled file wouldn't play in the replay page.
    form.append("recording", blob, `interview-${interviewIdRef.current}.${ext}`);
    // Up to 3 attempts: one network blip must not lose the whole recording.
    let uploadError: any = null;
    for (let attempt = 1; attempt <= 3 && !recordingUploadedRef.current; attempt++) {
      try {
        await api.post("/api/platform/recording/upload", form);
        recordingUploadedRef.current = true;
        uploadError = null;
      } catch (error) {
        uploadError = error;
        await new Promise((resolve) => setTimeout(resolve, 2000 * attempt));
      }
    }
    if (uploadError) {
      const error = uploadError;
      console.warn("Recording upload failed", error);
      // This used to fail completely silently from the candidate's side --
      // HR would just see "Recordings Ready: 0" with no trace of why. Now at
      // least a diagnostic event lands in that interview's timeline.
      sendIntegrityEvent("recording_upload_failed", 0, 0.3, { error: String((error as any)?.message || error) });
    }
  }, [sendIntegrityEvent]);

  const startRecording = useCallback(async () => {
    // This used to be a silent no-op return with no caller ever finding out
    // -- both call sites below fired it exactly once, 500-800ms after their
    // own trigger, and if candidateVideoStreamRef/interviewIdRef weren't
    // BOTH already populated at that single moment (a slow camera-permission
    // prompt, a slow /start round-trip, a slow network) recording simply
    // never started for the rest of the interview. Nothing ever told the
    // candidate: recordingEnabled stayed true, so the "REC" badge kept
    // showing the whole time as if it were recording, and HR would later
    // see "Recordings Ready: 0" with zero trace of why. Returning a status
    // now lets the retry loop below (ensureRecordingStarted) keep trying
    // instead of giving up after one missed moment, and eventually surface
    // a real "Recording unavailable" state if it never succeeds.
    if (recordingRef.current) return "already-active";
    if (!recordingEnabled) return "disabled";
    if (!candidateVideoStreamRef.current || !interviewIdRef.current) return "not-ready";
    try {
      const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      micStreamRef.current = mic;
      const preview = recordingVideoRef.current;
      if (preview) { preview.srcObject = candidateVideoStreamRef.current; preview.play().catch(()=>{}); }
      const canvas = recordingCanvasRef.current;
      if (!canvas) throw new Error("Composite recording canvas unavailable");
      canvas.width=1280; canvas.height=720;
      const ctx=canvas.getContext("2d")!;
      const drawFrame=()=>{
        // Every risky step here (reaching into the avatar iframe, drawing a
        // WebGL canvas, drawing the candidate's video frame) is wrapped so a
        // single bad frame can never throw its way out of this function --
        // before this fix, an uncaught error here would silently kill the
        // requestAnimationFrame chain and the recording would just freeze or
        // stop capturing new video for the rest of the interview.
        try {
          ctx.fillStyle="#08111b"; ctx.fillRect(0,0,1280,720);
          try {
            const iframe=document.querySelector('iframe[title="3D AI interviewer"]') as HTMLIFrameElement | null;
            const avatarCanvas=iframe?.contentDocument?.querySelector("canvas") as HTMLCanvasElement | null;
            if (avatarCanvas && avatarCanvas.width && avatarCanvas.height) ctx.drawImage(avatarCanvas,0,0,960,720);
          } catch { /* avatar frame briefly unavailable -- skip this frame only */ }
          try {
            if (preview && preview.readyState>=2) { ctx.save(); ctx.translate(1270,0); ctx.scale(-1,1); ctx.drawImage(preview,0,450,310,230); ctx.restore(); }
          } catch { /* candidate frame briefly unavailable -- skip this frame only */ }
          ctx.fillStyle="rgba(5,15,25,.82)";ctx.fillRect(0,675,1280,45);ctx.fillStyle="#dff8ff";ctx.font="22px system-ui";ctx.fillText("AI Recruitment Interview • Recorded for recruiter review",24,705);
          // Bake the question currently being asked and the candidate's live
          // spoken-answer transcript into the recording too, in a bar sitting
          // directly above the existing bottom caption bar -- same "recorded
          // exactly like it's shown on screen" reasoning as that bar. Wrapped
          // in its own try so a text-measuring edge case can only ever skip
          // this one panel for a single frame, never touch the rest of draw().
          try {
            const q = currentQuestionRef.current;
            const live = liveTranscriptRef.current;
            if (q || live) {
              // The question and the candidate's WHOLE answer so far are drawn
              // (every line, start to end). The font shrinks to fit rather than
              // cutting the answer to one line.
              ctx.save();
              ctx.textAlign = "left";
              const maxW = 1230, bottom = 668, maxPanelH = 230;
              ctx.font = "bold 17px system-ui";
              const qLines = q ? wrapCanvasText(ctx, `Q: ${q}`, maxW).slice(0, 2) : [];
              let size = 19, aLines: string[] = [];
              const answerText = live ? `Candidate: ${live}` : "";
              while (true) {
                ctx.font = `${size}px system-ui`;
                aLines = answerText ? wrapCanvasText(ctx, answerText, maxW) : [];
                const h = 16 + qLines.length * 23 + aLines.length * (size + 5);
                if (h <= maxPanelH || size <= 11) break;
                size -= 1;
              }
              const lineH = size + 5;
              const maxALines = Math.floor((maxPanelH - 16 - qLines.length * 23) / lineH);
              if (aLines.length > maxALines) aLines = aLines.slice(aLines.length - maxALines); // only if absurdly long: newest lines
              const panelH = 16 + qLines.length * 23 + aLines.length * lineH;
              const panelY = bottom - panelH;
              ctx.fillStyle = "rgba(5,15,25,.86)";
              ctx.fillRect(0, panelY, 1280, panelH + 7);
              let lineY = panelY + 22;
              ctx.fillStyle = "#8be9ff";
              ctx.font = "bold 17px system-ui";
              qLines.forEach((line) => { ctx.fillText(line, 24, lineY); lineY += 23; });
              ctx.fillStyle = "#e2f8ea";
              ctx.font = `${size}px system-ui`;
              aLines.forEach((line) => { ctx.fillText(line, 24, lineY); lineY += lineH; });
              ctx.restore();
            }
          } catch { /* never let the question/transcript overlay skip more than this one frame */ }
          // Bake the same big warning banner the candidate sees on screen
          // into the recording itself, so HR reviewing the footage later can
          // see exactly when/why it fired -- see activeWarningRef above.
          // Wrapped in its own try so a text-wrapping edge case can only ever
          // skip drawing the banner for one frame, never break the recording.
          try {
            const warning = activeWarningRef.current;
            if (warning) {
              ctx.save();
              ctx.fillStyle = "rgba(90,6,18,0.93)";
              ctx.fillRect(0, 0, 1280, 720);
              ctx.strokeStyle = "#f43f5e";
              ctx.lineWidth = 10;
              ctx.strokeRect(24, 24, 1232, 672);
              ctx.textAlign = "center";
              ctx.fillStyle = "#fecdd3";
              ctx.font = "bold 62px system-ui";
              ctx.fillText(warning.title || "WARNING", 640, 270);
              ctx.fillStyle = "#ffffff";
              ctx.font = "32px system-ui";
              wrapCanvasText(ctx, warning.message, 1050).forEach((line, i) => ctx.fillText(line, 640, 350 + i * 46));
              ctx.fillStyle = "#fda4af";
              ctx.font = "22px system-ui";
              ctx.fillText("Recorded for recruiter review • " + new Date().toLocaleTimeString(), 640, 650);
              ctx.restore();
            }
          } catch { /* never let the warning overlay skip more than this one frame */ }
        } catch { /* never let a drawing error stop the recording loop */ }
      };
      const draw=()=>{ drawFrame(); recordingDrawRafRef.current=requestAnimationFrame(draw); };
      draw();
      // requestAnimationFrame is PAUSED by the browser while the candidate is on
      // another tab, which used to freeze the recording exactly when a tab switch
      // happened (so the red warning never reached the video). A timer keeps
      // drawing frames -- with the warning banner -- while the tab is hidden.
      if (recordingHiddenTickerRef.current) clearInterval(recordingHiddenTickerRef.current);
      recordingHiddenTickerRef.current = setInterval(() => { if (document.hidden) drawFrame(); }, 200);
      const visual=canvas.captureStream(30);
      const audioCtx=new (window.AudioContext || (window as any).webkitAudioContext)();
      if (audioCtx.state === "suspended") await audioCtx.resume().catch(()=>{});
      const dest=audioCtx.createMediaStreamDestination();
      audioCtx.createMediaStreamSource(mic).connect(dest);
      const ai=getInterviewerAudioStream(); if(ai?.getAudioTracks().length) audioCtx.createMediaStreamSource(ai).connect(dest);
      const mixed=new MediaStream([...visual.getVideoTracks(),...dest.stream.getAudioTracks()]);
      // Safari has never supported MediaRecorder with a webm container --
      // only mp4/h264 -- so hardcoding "video/webm" as the final fallback
      // meant `new MediaRecorder(...)` threw there, the whole recording
      // pipeline silently disabled itself (see the catch below), and the
      // interview simply had no recording for HR to review. Trying an
      // ordered list of candidates and taking the first one the browser
      // actually supports fixes Safari without changing behavior anywhere
      // MediaRecorder already worked (Chrome/Firefox still pick vp9/opus).
      const mimeCandidates=["video/webm;codecs=vp9,opus","video/webm;codecs=vp8,opus","video/webm","video/mp4;codecs=h264,aac","video/mp4"];
      const mime=mimeCandidates.find((candidate)=>MediaRecorder.isTypeSupported(candidate));
      if(!mime) throw new Error("No supported screen-recording format in this browser");
      recordingMimeRef.current=mime;
      const recorder=new MediaRecorder(mixed,{mimeType:mime}); recordingChunksRef.current=[];
      recorder.ondataavailable=(event)=>{if(event.data.size) recordingChunksRef.current.push(event.data)};
      // MediaRecorder can stop itself mid-interview on an internal error
      // (nothing else in this app was listening for that), silently leaving
      // recordingRef.current pointed at a dead, "inactive" recorder -- which
      // is exactly what made stopAndUploadRecording's old early-return on
      // "inactive" throw away everything captured up to that point. This
      // won't recover the recorder, but it logs the failure the moment it
      // happens instead of a mysterious empty recording at the very end.
      recorder.onerror = (event: any) => {
        console.warn("MediaRecorder error", event?.error || event);
        setRecordingActive(false);
        sendIntegrityEvent("recording_error", 0, 0.3, { error: String(event?.error?.message || event?.error || "unknown") });
      };
      // Let the canvas draw loop and the audio graph both start actively flowing
      // before recording begins -- otherwise the first video/audio chunks can be
      // captured at slightly different starting points and the recording drifts
      // out of sync (candidate audio trailing the video).
      await new Promise((resolve) => setTimeout(resolve, 300));
      recorder.start(1000); recordingRef.current=recorder;
      setRecordingActive(true);
      if (recordingRetryTimerRef.current) { clearInterval(recordingRetryTimerRef.current); recordingRetryTimerRef.current = null; }
      await api.post("/api/platform/recording/consent",{interview_id:interviewIdRef.current,consent:true});
      return "started";
    } catch(error){
      console.warn("Recording unavailable",error);setRecordingEnabled(false);setRecordingFailed(true);
      if (recordingRetryTimerRef.current) { clearInterval(recordingRetryTimerRef.current); recordingRetryTimerRef.current = null; }
      // A failed recording used to just vanish with zero trace -- HR would
      // see "Recordings Ready: 0" for a completed interview with no way to
      // tell whether that's because nothing was ever captured or because
      // something else broke. Logging it as an integrity/system event means
      // it now shows up in that interview's timeline with the real reason.
      sendIntegrityEvent("recording_unavailable", 0, 0.3, {error: String((error as any)?.message || error)});
      return "error";
    }
  }, [recordingEnabled, sendIntegrityEvent]);

  // Keeps calling startRecording() every second (instead of the old single
  // 500-800ms-later attempt) until it actually succeeds, or gives up after
  // recordingRetryDeadlineRef and honestly surfaces "Recording unavailable"
  // instead of leaving a candidate's whole interview silently uncaptured
  // behind a "REC" badge that was never true. Safe to call from both
  // trigger points (the /start response and CameraMonitor's onStreamReady)
  // -- startRecording itself is a no-op once recordingRef.current is set,
  // and this loop clears itself the moment that happens.
  const ensureRecordingStarted = useCallback(() => {
    if (recordingRef.current || recordingRetryTimerRef.current) return;
    recordingRetryDeadlineRef.current = Date.now() + 20000;
    const attempt = async () => {
      const result = await startRecording();
      if (result === "started" || result === "disabled") {
        if (recordingRetryTimerRef.current) { clearInterval(recordingRetryTimerRef.current); recordingRetryTimerRef.current = null; }
        return;
      }
      if (Date.now() >= recordingRetryDeadlineRef.current && !recordingRef.current) {
        if (recordingRetryTimerRef.current) { clearInterval(recordingRetryTimerRef.current); recordingRetryTimerRef.current = null; }
        console.warn("Recording never started within 20s (camera stream or interview id never became ready in time)");
        setRecordingEnabled(false);
        setRecordingFailed(true);
        sendIntegrityEvent("recording_unavailable", 0, 0.3, { error: "camera stream / interview id not ready within 20s" });
      }
    };
    attempt();
    recordingRetryTimerRef.current = setInterval(attempt, 1000);
  }, [startRecording, sendIntegrityEvent]);

  const scheduleNoResponseCheck = useCallback((questionId: string, token: number) => {
    noResponseStageRef.current = 0;
    hasSpokenRef.current = false;
    clearNoResponseTimer();

    const runStage = (stage: number) => {
      noResponseTimerRef.current = setTimeout(async () => {
        // This question has already been superseded (a newer one started
        // speaking/listening) -- a stale timer from the old question must
        // never speak the "waiting for your response" nudge over/before the
        // new one. See questionTokenRef's comment above.
        if (questionTokenRef.current !== token) return;
        if (hasSpokenRef.current) return; // candidate started speaking, cancel chain
        try {
          const { data } = await api.post("/api/interview/no-response-event", {
            interview_id: interviewIdRef.current,
            question_id: questionId,
            stage: stage + 1,
          });
          if (questionTokenRef.current !== token) return; // superseded while the request was in flight
          setStatusMessage(data.message);
          voiceEngineRef.current?.stop();
          speakText(
            data.message,
            data.tts_audio_url ? resolveAudioUrl(data.tts_audio_url) : undefined,
            setAmplitude,
            () => {
              if (questionTokenRef.current !== token) return; // superseded while the nudge was speaking
              if (data.terminated) {
                setPhase("ended");
                stopAndUploadRecording().finally(() => setTimeout(() => router.push("/dashboard"), 1200));
              } else {
                voiceEngineRef.current?.start();
                if (stage + 1 < NO_RESPONSE_STAGE_DELAYS.length) runStage(stage + 1);
              }
            }
          );
        } catch (e) {
          console.error(e);
        }
      }, NO_RESPONSE_STAGE_DELAYS[stage]);
    };
    runStage(0);
  }, [router]);

  // Silence at the "let's move on to the next round" checkpoint means
  // something different from silence during a real question -- it should
  // quietly auto-continue after a pause, not nudge three times and
  // eventually terminate the interview. Submits an empty transcript straight
  // to submit-answer, which the backend's checkpoint handler (see
  // _looks_like_continue in adaptive_engine.py) treats the same as an
  // explicit "let's continue". `delayMs` is longer (20s vs the initial 10s)
  // once the candidate has already said they're not ready and the
  // interviewer said it would wait -- see is_checkpoint_waiting.
  const scheduleCheckpointAutoContinue = useCallback((questionId: string, token: number, delayMs: number = CHECKPOINT_NO_RESPONSE_MS) => {
    clearNoResponseTimer();
    noResponseTimerRef.current = setTimeout(async () => {
      if (questionTokenRef.current !== token) return;
      if (hasSpokenRef.current) return; // candidate started answering -- onFinal handles it instead
      voiceEngineRef.current?.stop();
      try {
        const { data } = await api.post("/api/interview/submit-answer", {
          interview_id: interviewIdRef.current,
          question_id: questionId,
          transcript: "",
        });
        if (questionTokenRef.current !== token) return;
        setLastFeedback(data.feedback);
        handleNextAction(data, interviewIdRef.current);
      } catch (e) {
        console.error(e);
      }
    }, delayMs);
  }, []);

  const startAnswerProfile = useCallback(async () => {
    try {
      // Reuse the recording's mic stream when it's already open instead of
      // requesting a brand-new getUserMedia stream every single question.
      // Opening a fresh stream each time and never stopping its tracks was a
      // real resource leak (a growing pile of live microphone tracks across
      // the interview), which is exactly the kind of thing that can degrade
      // audio/video pipelines a few questions in.
      const reused = micStreamRef.current;
      const stream = reused || await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
      const ctx=new (window.AudioContext||(window as any).webkitAudioContext)(); const analyser=ctx.createAnalyser(); analyser.fftSize=1024; ctx.createMediaStreamSource(stream).connect(analyser);
      const frames:number[][]=[], time:number[][]=[]; const f=new Uint8Array(analyser.frequencyBinCount), tt=new Uint8Array(analyser.fftSize);
      // Also capture the raw PCM audio for this answer (see lib/wavRecorder)
      // -- this is what feeds the real speaker-embedding continuity check,
      // alongside the FFT-feature profile below which stays as the always-on
      // fallback signal.
      let wavRecorder:PcmWavRecorder|null=null; try{wavRecorder=new PcmWavRecorder(stream,ctx)}catch{wavRecorder=null}
      answerProfileRef.current={ctx,analyser,frames,time,ownStream:reused?null:stream,wavRecorder};
      const tick=()=>{if(answerProfileRef.current?.ctx!==ctx)return;analyser.getByteFrequencyData(f);analyser.getByteTimeDomainData(tt);frames.push(Array.from(f));time.push(Array.from(tt));setTimeout(tick,90)};tick();
    }catch{}
  },[]);

  // Shared by both voice-continuity checks (the always-awaited FFT one and
  // the fire-and-forget speaker-embedding one below) so a mismatch found by
  // either one reacts the same way -- previously the speaker-embedding
  // check's response was discarded entirely (`.catch(()=>{})` with no
  // `.then()`), so even though it could independently flag or terminate on
  // the backend (they share one fused counter), the candidate's screen
  // would only ever reflect it a full answer-cycle late, once the other
  // check's own next call happened to see the interview already terminated.
  const handleVoiceIntegrityResult = useCallback((data:any) => {
    // More than one voice was heard in the answer (e.g. someone prompting).
    if (data?.multiple_voices) {
      setWarnings(w=>w+1);
      raiseAlert("multiple_voices","MULTIPLE VOICES DETECTED","More than one voice was heard during your answer. Only the candidate may speak. This has been recorded and the recruiter has been notified.",{holdMs:8000});
    }
    if(!(data.status==="review"||data.status==="mismatch")) return;
    setWarnings(w=>w+1);
    const playback = (data.playback_risk ?? 0) >= 0.6;
    const causeText = playback
      ? "This answer showed signs of a recorded, played-back, or AI/phone-speaker voice rather than you speaking live."
      : "This answer's voice did not match your enrolled voice profile.";
    if (data.terminated) {
      // Two-strike policy: this is the SECOND flagged answer (the FFT check
      // and the stronger speaker-embedding check share one counter), so the
      // interview ends now rather than staying open for a third.
      setIntegrityAlert({title:"INTERVIEW TERMINATED — IDENTITY INTEGRITY", message:`${causeText} This is the second such flag this interview, so it has been automatically ended for recruiter review.`});
      setPhase("ended");stopAndUploadRecording().finally(()=>setTimeout(()=>router.push(`/report/${interviewIdRef.current}`),1200));
    } else if (data.big_warning) {
      // FIRST flagged answer: a full-screen warning, not just a quiet
      // status line, so there's no ambiguity that this was noticed --
      // paired with an immediate recruiter email (see platform.py).
      setIntegrityAlert({title:"IDENTITY INTEGRITY WARNING", message:`${causeText} This has been flagged for recruiter review and the recruiting team has been notified. If this happens again, the interview will be automatically terminated.`});
      setTimeout(()=>setIntegrityAlert(null), 6500);
    } else {
      setStatusMessage("A voice-continuity signal was recorded for recruiter review. Your answer is still being evaluated normally.");
    }
  },[router,stopAndUploadRecording,raiseAlert]);

  const finishAnswerProfile = useCallback(async (): Promise<{status:string; terminated?:boolean; voice_match?:number}> => {
    const p=answerProfileRef.current; answerProfileRef.current=null; if(!p||!p.frames.length)return {status:"unavailable"};
    const sr=p.ctx.sampleRate; let energy=0,centroid=0,dom=0; const doms:number[]=[];
    // clipping_ratio/silence_ratio: same replay/synthetic-voice tells the
    // mic-check onboarding challenge already computes (see mic-check/page.tsx
    // calculateProfile) -- previously not computed here at all, so a
    // recorded or AI/phone-speaker answer played back mid-interview had no
    // way to be flagged after onboarding. `p.time[fi]` is this frame's
    // time-domain byte data (0-255, centered on 128), collected alongside
    // `p.frames` by the same tick() loop in startAnswerProfile.
    let clipped=0, totalTimeSamples=0, silentFrames=0;
    p.frames.forEach((frame,fi)=>{
      let sum=0,w=0,m=-1,mi=0;
      frame.forEach((v,i)=>{sum+=v;w+=v*i;if(v>m){m=v;mi=i}});
      const frameEnergy=sum/frame.length;
      energy+=frameEnergy;
      if(frameEnergy<3.5) silentFrames++;
      centroid+=sum?(w/sum)*sr/(frame.length*2):0;
      const d=mi*sr/(frame.length*2);dom+=d;doms.push(d);
      (p.time[fi]||[]).forEach(v=>{if(v<=2||v>=253)clipped++;totalTimeSamples++});
    });
    const md=dom/p.frames.length, variance=doms.reduce((a,x)=>a+(x-md)*(x-md),0)/p.frames.length;
    const clipping_ratio=totalTimeSamples?clipped/totalTimeSamples:0;
    const silence_ratio=silentFrames/p.frames.length;
    p.ctx.close().catch(()=>{});
    // Only stop a stream we opened ourselves as a one-off fallback -- the
    // shared recording mic stream must stay open for the rest of the
    // interview and is cleaned up separately when the recording ends.
    p.ownStream?.getTracks().forEach(t=>t.stop());
    // Real speaker-embedding check: best-effort, fire-and-forget. It must
    // never add latency or a failure path to answer submission -- it just
    // logs a stronger integrity signal server-side when it succeeds, and
    // silently contributes nothing when the engine/model isn't available.
    try{
      if(p.wavRecorder){
        const wav=p.wavRecorder.stop();
        const form=new FormData(); form.append("audio",wav,"answer.wav"); form.append("interview_id",interviewIdRef.current||"");
        // No explicit Content-Type here: the browser must set
        // multipart/form-data with its own boundary parameter for a FormData
        // body, which a hardcoded header would clobber.
        api.post("/api/platform/integrity/voice-continuity-audio",form)
          .then(({data})=>handleVoiceIntegrityResult(data))
          .catch(()=>{});
      }
    }catch{}
    try {
      const {data}=await api.post("/api/platform/integrity/voice-continuity",{interview_id:interviewIdRef.current,mean_energy:energy/p.frames.length,dominant_frequency:md,spectral_centroid:centroid/p.frames.length,pitch_variance:variance,duration_seconds:Math.max(.2,p.frames.length*.09),clipping_ratio,silence_ratio});
      handleVoiceIntegrityResult(data);
      return data;
    } catch(e){console.warn("Voice continuity check unavailable",e); return {status:"unavailable"}}
  },[handleVoiceIntegrityResult]);

  // Plays one randomly-chosen pre-synthesized variant for a cue kind (so
  // repeated cues across a long interview don't all sound identical), and
  // falls back to browser speechSynthesis when the audio didn't
  // pre-synthesize for some reason (see interview/cue-phrases). This never
  // touches aiSpeakingRef, never calls voiceEngineRef.current?.stop(), and
  // never sets the main speaking amplitude -- it's a quiet aside, not the
  // interviewer taking the floor back from the candidate.
  const playRandomCue = useCallback((kind: CueKind) => {
    const bank = cuePhrasesRef.current;
    const options = bank?.[kind];
    if (!options || !options.length) return;
    const entry = options[Math.floor(Math.random() * options.length)];
    if (entry.tts_audio_url) {
      // Pass setAmplitude so the avatar's mouth actually moves for a cue
      // (see the avatar-runtime.html gating fix + playCue's new onAmplitude
      // param) -- previously cues played audio the candidate could hear
      // with the avatar sitting there silent-mouthed.
      playCue(resolveAudioUrl(entry.tts_audio_url), 0.68, setAmplitude).catch(() => {});
    } else {
      speakCueWithBrowser(entry.text);
    }
  }, []);

  const startListening = useCallback((question: QuestionState) => {
    setPhase("listening");
    setInterimText("");
    voiceEngineRef.current?.stop();
    pauseDetectorRef.current.reset();
    firedCueKindsRef.current = new Set();
    answerStartedAtRef.current = 0;
    const engine = new VoiceEngine();
    voiceEngineRef.current = engine;

    engine.onReady = () => {
      if (question.is_checkpoint) {
        // No answer-profile/voice-continuity setup needed for a checkpoint
        // reply -- see the is_checkpoint branch in engine.onFinal below.
        setStatusMessage("Let me know, or I'll continue automatically in a few seconds.");
        scheduleCheckpointAutoContinue(
          question.question_id,
          questionTokenRef.current,
          question.is_checkpoint_waiting ? CHECKPOINT_WAITING_NO_RESPONSE_MS : CHECKPOINT_NO_RESPONSE_MS
        );
        return;
      }
      startAnswerProfile();
      setStatusMessage("Microphone is ready. You may begin speaking now.");
      scheduleNoResponseCheck(question.question_id, questionTokenRef.current);
    };

    engine.onSpeechStart = () => {
      hasSpokenRef.current = true;
      clearNoResponseTimer();
      if (!answerStartedAtRef.current) answerStartedAtRef.current = Date.now();
      setStatusMessage("Answer detected. Take your time and finish speaking.");
    };

    engine.onEvaluating = () => {
      setStatusMessage("Evaluating your answer… keep speaking if you want to add more.");
    };
    engine.onSpeechResume = () => {
      setStatusMessage("Go ahead — your new words are added to the same answer.");
    };

    engine.onInterim = (text) => {
      setInterimText(text);
      // A real interviewer reacts while you're still talking, not five
      // seconds after you stop -- this is the "evaluate as I speak" piece.
      // It only acts at a detected natural pause (never mid-word), is capped
      // to once per cue kind per answer, and is completely best-effort: any
      // failure here must never affect the answer itself, which still only
      // gets scored authoritatively by submit-answer once the candidate
      // finishes (see engine.onFinal below).
      // aiSpeakingRef is the only phase guard needed here: interim results
      // only arrive while this question's SpeechRecognition session is
      // still actively running, and that session is stopped (see
      // VoiceEngine._finishListening) before onFinal/processing begins.
      // Reading React `phase` state here would be a stale closure anyway,
      // since startListening's callback identity is not re-created on every
      // phase change.
      if (aiSpeakingRef.current) return;
      const firedPause = pauseDetectorRef.current.update(text);
      if (!firedPause) return;
      const words = text.trim().split(/\s+/).filter(Boolean).length;
      const elapsedSeconds = answerStartedAtRef.current ? (Date.now() - answerStartedAtRef.current) / 1000 : 0;
      const profile = answerProfileRef.current;
      const nervousness = profile ? estimateNervousness(profile.frames, text, elapsedSeconds) : 0;
      api
        .post("/api/interview/preview-answer", {
          interview_id: question.interview_id,
          question_id: question.question_id,
          partial_transcript: text,
        })
        .then(({ data }) => {
          const cue = decideCue({
            correctness: data.correctness,
            topicalOverlap: data.topical_overlap,
            words,
            nervousness,
            elapsedSeconds,
            firedKinds: firedCueKindsRef.current,
          });
          if (cue) {
            firedCueKindsRef.current.add(cue);
            playRandomCue(cue);
          }
        })
        .catch(() => {
          /* best-effort live signal only -- never surfaced as an error */
        });
    };

    engine.onError = (message) => {
      setStatusMessage(message);
    };

    engine.onFinal = async (transcript) => {
      clearNoResponseTimer();
      const clean = (transcript || "").trim();
      if (aiSpeakingRef.current) { setStatusMessage("Interviewer audio was ignored. Please answer after the interviewer finishes."); return; }
      // A reply to the "do you have any doubts, or shall we move on?"
      // checkpoint is never a scored answer -- skip the echo/nervousness/
      // voice-continuity machinery built for real answers (short replies
      // like "yes" or "continue" are exactly the kind of low-signal audio
      // that acoustic check can misfire on) and let the backend's
      // checkpoint handler decide what it means.
      if (question.is_checkpoint) {
        setPhase("processing");
        try {
          const { data } = await api.post("/api/interview/submit-answer", {
            interview_id: question.interview_id,
            question_id: question.question_id,
            transcript: clean,
          });
          setLastFeedback(data.feedback);
          handleNextAction(data, question.interview_id);
        } catch (err: any) {
          console.error(err);
          setStatusMessage(err?.response?.data?.detail || "That could not be submitted. Please try again.");
          setPhase("listening");
        }
        return;
      }
      const normalize = (v:string) => v.toLowerCase().replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();
      const a=normalize(clean), b=normalize(lastInterviewerSpeechRef.current);
      if (a && b && a.length > 40 && b.includes(a.slice(0, Math.min(a.length, 90)))) {
        setStatusMessage("The system detected interviewer-audio echo. It was not scored. Please answer now.");
        setTimeout(() => startListening(question), 300); return;
      }
      setPhase("processing");
      // Snapshot the nervousness estimate off the full answer before
      // finishAnswerProfile() below clears answerProfileRef -- this is a
      // final, whole-answer estimate (not the running per-pause one used for
      // the "encourage" cue) and is purely observational, surfaced later only
      // in the recruiter report's conversational-engagement summary; it
      // never feeds scoring.
      const finalElapsedSeconds = answerStartedAtRef.current ? (Date.now() - answerStartedAtRef.current) / 1000 : 0;
      const finalNervousness = answerProfileRef.current
        ? estimateNervousness(answerProfileRef.current.frames, clean, finalElapsedSeconds)
        : undefined;
      // Fire the voice-continuity check in the background rather than
      // awaiting/gating on it: it's a coarse 4-feature acoustic heuristic, not
      // a reliable biometric check, and blocking a real candidate's genuine
      // answer (forcing them to repeat it) on a false positive was the exact
      // complaint this is fixing. It still logs a warning and can still end
      // the interview through finishAnswerProfile if the backend decides a
      // sustained pattern crosses its (now much higher) termination bar.
      finishAnswerProfile();
      try {
        const { data } = await api.post("/api/interview/submit-answer", {
          interview_id: question.interview_id,
          question_id: question.question_id,
          transcript: clean,
          nervousness_score: finalNervousness,
        });
        setLastFeedback(data.feedback);
        try {
          handleNextAction(data, question.interview_id);
        } catch (transitionError) {
          console.error("Answer was evaluated but the next interview action was malformed", transitionError, data);
          setStatusMessage("Your answer was evaluated, but the next question could not be prepared. Please wait a moment.");
          setPhase("processing");
        }
      } catch (err:any) {
        console.error(err);
        setStatusMessage(err?.response?.data?.detail || "The answer could not be submitted. Please try again.");
        setPhase("listening");
      }
    };

    const started = engine.start();
    if (!started) {
      clearNoResponseTimer();
    }
  }, [scheduleNoResponseCheck, scheduleCheckpointAutoContinue, startAnswerProfile, finishAnswerProfile, playRandomCue]);

  const askQuestion = useCallback((question: QuestionState) => {
    voiceEngineRef.current?.stop();
    clearNoResponseTimer();
    window.speechSynthesis?.cancel();
    // Every new question supersedes whatever the previous one had in
    // flight. A stale onEnded/nudge-timer from the old question (see
    // questionTokenRef's comment) checks this token and no-ops once it no
    // longer matches, instead of calling startListening or speaking the
    // "waiting for your response" nudge for a question that already ended.
    const token = ++questionTokenRef.current;
    checkpointWaitingRef.current = !!question.is_checkpoint_waiting;
    setCurrent({ ...question, question_text: question.display_question || question.question_text });
    setPhase("speaking");
    setLastFeedback(null);
    // The listening-phase status line ("Answer detected. Take your time and
    // finish speaking.", "Microphone is ready...", etc.) was never cleared
    // here, so it kept showing underneath the *next* question while the
    // interviewer was already visibly speaking again -- exactly the
    // "it tells [the old message] when I'm finished the answer" confusion
    // candidates reported. A new question always starts with a clean line.
    setStatusMessage("");
    if (question.round_name) setRoundName(question.round_name);

    const spokenText = question.opening_message || question.question_text;
    lastInterviewerSpeechRef.current = spokenText;

    const speakNow = () => {
      aiSpeakingRef.current = true;
      speakText(
        spokenText,
        question.tts_audio_url ? resolveAudioUrl(question.tts_audio_url) : undefined,
        setAmplitude,
        () => {
          if (questionTokenRef.current !== token) return; // a newer question already started
          aiSpeakingRef.current = false;
          setAmplitude(0);
          setTimeout(() => startListening(question), 250);
        }
      );
    };

    // Don't ask a real question to an empty chair: if the camera is working
    // and no face is currently visible, say so and wait for the candidate to
    // reappear instead of speaking (and scoring silence against) someone who
    // just isn't there yet. Skipped for the checkpoint asides themselves
    // (those are short, administrative, and is_checkpoint_waiting already
    // has its own "I'll wait" wording) and whenever the camera never became
    // available at all -- there is no presence signal to check in that case,
    // and emergency camera-free mode must never be blocked by this.
    if (!question.is_checkpoint && cameraAvailabilityRef.current === "available" && !candidatePresentRef.current) {
      setStatusMessage("Waiting for you to be visible in the camera...");
      speakText("I'll wait, please be visible in the camera.", undefined, setAmplitude, () => {
        if (questionTokenRef.current !== token) return;
        setAmplitude(0);
        const startedWaitingAt = Date.now();
        const PRESENCE_POLL_MS = 800;
        const PRESENCE_WAIT_TIMEOUT_MS = 30000;
        const poll = setInterval(() => {
          if (questionTokenRef.current !== token) { clearInterval(poll); return; }
          if (candidatePresentRef.current || Date.now() - startedWaitingAt > PRESENCE_WAIT_TIMEOUT_MS) {
            clearInterval(poll);
            speakNow();
          }
        }, PRESENCE_POLL_MS);
      });
      return;
    }
    speakNow();
  }, [startListening]);

  function handleNextAction(data: any, interviewId: string) {
    if (data.next_action === "repeat_question" || data.next_action === "followup" || data.next_action === "next_question") {
      const nq = data.next_question;
      askQuestion({
        interview_id: interviewId,
        question_id: nq.question_id,
        question_text: nq.question_text,
        display_question: nq.display_question,
        round_name: nq.round_name || roundName,
        tts_audio_url: nq.tts_audio_url,
        is_checkpoint: nq.is_checkpoint,
        is_checkpoint_waiting: nq.is_checkpoint_waiting,
      });
      return;
    }

    if (data.next_action === "round_complete") {
      const nq = data.next_question;
      setRoundResult(data.round_result);
      setStatusMessage(data.transition_message || "You have qualified for the next round.");
      askQuestion({
        interview_id: interviewId,
        question_id: nq.question_id,
        question_text: nq.question_text,
        display_question: nq.display_question,
        round_name: nq.round_name,
        tts_audio_url: nq.tts_audio_url,
        is_checkpoint: nq.is_checkpoint,
      });
      setTimeout(() => setRoundResult(null), 6500);
      return;
    }

    if (data.next_action === "round_failed") {
      setRoundResult(data.round_result || null);
      setPhase("speaking");
      voiceEngineRef.current?.stop();
      clearNoResponseTimer();
      const message = data.termination_message || "You are not qualified to proceed to the next round.";
      setStatusMessage(message);
      speakText(message, data.tts_audio_url ? resolveAudioUrl(data.tts_audio_url) : undefined, setAmplitude, () => {
        setPhase("ended");
        stopAndUploadRecording().finally(() => setTimeout(() => router.push("/dashboard"), 2200));
      });
      return;
    }

    if (data.next_action === "interview_complete") {
      setRoundResult(data.round_result || null);
      setPhase("speaking");
      const message = data.termination_message || "Thank you for completing the interview. Your report is ready.";
      speakText(message, data.tts_audio_url ? resolveAudioUrl(data.tts_audio_url) : undefined, setAmplitude, () => {
        setPhase("ended");
        stopAndUploadRecording().finally(() => setTimeout(() => router.push(`/report/${interviewId}`), 1800));
      });
    }
  }

  useEffect(() => {
    if (!audioUnlocked) return;
    if (startRequestedRef.current) return;
    startRequestedRef.current = true;

    // Fetched once, in parallel with /start -- pre-synthesized audio for the
    // whole backchannel phrase bank, so playing a live cue later is just
    // picking an already-cached URL (see playRandomCue). Best-effort: a
    // failure here just means cues fall back to browser speechSynthesis
    // (see playRandomCue), never a reason to block the interview starting.
    api
      .get("/api/interview/cue-phrases")
      .then(({ data }) => { cuePhrasesRef.current = data; })
      .catch(() => {});

    api
      .post("/api/interview/start", { schedule_token: localStorage.getItem("schedule_token") || null })
      .then(({ data }) => {
        interviewIdRef.current = data.interview_id;
        setTimeout(ensureRecordingStarted, 800);
        if (data.ends_at) {
          // Backend schedule timestamps are stored as UTC without an offset.
          // Treat a timezone-less value as UTC so a local browser (for example IST)
          // does not think the interview has already expired and jump to the report.
          const rawEnd = String(data.ends_at);
          const normalizedEnd = /(?:Z|[+-]\d{2}:?\d{2})$/.test(rawEnd) ? rawEnd : `${rawEnd}Z`;
          const parsedEnd = new Date(normalizedEnd).getTime();
          deadlineRef.current = Number.isFinite(parsedEnd) ? parsedEnd : Date.now() + 10 * 60 * 1000;
        } else {
          deadlineRef.current = Date.now() + 10 * 60 * 1000;
        }
        askQuestion({
          interview_id: data.interview_id,
          question_id: data.question_id,
          question_text: data.question_text,
          opening_message: data.opening_message,
          round_name: data.round_name,
          tts_audio_url: data.tts_audio_url,
        });
      })
      .catch((err) => {
        console.error(err);
        router.push("/dashboard");
      });

    return () => {
      voiceEngineRef.current?.stop();
      clearNoResponseTimer();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [audioUnlocked]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      const remaining = Math.max(0, Math.ceil((deadlineRef.current - Date.now()) / 1000));
      setSecondsLeft(remaining);
      if (remaining === 0 && phase !== "ended") {
        voiceEngineRef.current?.stop();
        clearNoResponseTimer();
        setPhase("ended");
        setStatusMessage("The scheduled interview time is complete. Your available responses are being finalized.");
        stopAndUploadRecording().finally(() => setTimeout(() => router.push(`/report/${interviewIdRef.current}`), 1200));
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [phase, router, stopAndUploadRecording]);

  // A big-screen alert isn't only for the two "critical" camera signals or
  // the voice two-strike policy -- the overall integrity score itself
  // dropping under 60 (accumulated smaller signals: looking away, brief
  // camera drops, etc.) is worth the candidate's attention too, not just a
  // color change on the small badge in the corner. Fires once per crossing
  // below 60, and re-arms if the score recovers back to 60+ so a second
  // decline later in the interview still gets flagged.
  useEffect(() => {
    if (integrityScore < 60 && !lowIntegrityAlerted) {
      setLowIntegrityAlerted(true);
      setIntegrityAlert({
        title: "WARNING",
        message: "Your integrity score has dropped below 60. Stay visible on camera, keep facing forward, and make sure you're the only one answering.",
      });
      setTimeout(() => setIntegrityAlert(null), 4500);
    } else if (integrityScore >= 60 && lowIntegrityAlerted) {
      setLowIntegrityAlerted(false);
    }
  }, [integrityScore, lowIntegrityAlerted]);

  // Speaks a pre-synthesized integrity-alert phrase (see
  // interview_director.INTEGRITY_ALERT_PHRASES / the cue-phrases fetch below)
  // at full interviewer volume -- NOT the quiet playRandomCue path. Falls
  // back to the raw fallbackText via browser speechSynthesis only if that
  // phrase somehow failed to pre-synthesize (e.g. speech_service was down
  // when the interview loaded); otherwise this always plays the same Piper
  // audio file the rest of the interview uses, so a threshold warning never
  // sounds like a second, different voice suddenly cutting in.
  const speakIntegrityAlert = useCallback((kind: "integrity_warning" | "integrity_terminate", fallbackText: string) => {
    const entry = cuePhrasesRef.current?.[kind]?.[0];
    speakText(
      entry?.text || fallbackText,
      entry?.tts_audio_url ? resolveAudioUrl(entry.tts_audio_url) : undefined,
      setAmplitude,
      () => setAmplitude(0)
    );
  }, []);

  // Below 50: a louder, more urgent warning than the <60 nudge -- spoken out
  // loud in addition to the big on-screen banner, so it can't be missed even
  // if the candidate isn't looking at the screen at that instant.
  // Below 40: the interview ends automatically for recruiter review. The
  // spoken/visual warning is always fired first and the actual termination
  // is delayed a few seconds so that warning has time to actually play --
  // even if the score falls straight from a high number to under 40 in one
  // event (e.g. one severe violation) rather than declining gradually, the
  // candidate still hears "why" before the session ends instead of it just
  // going dark.
  useEffect(() => {
    if (integrityScore < 40 && !terminatedForIntegrityRef.current) {
      terminatedForIntegrityRef.current = true;
      voiceEngineRef.current?.stop();
      clearNoResponseTimer();
      setIntegrityAlert({
        title: "INTERVIEW ENDING",
        message: "Your integrity score dropped below 40. This interview is being ended automatically and will be sent to the recruiter for review.",
      });
      speakIntegrityAlert("integrity_terminate", "Warning. Your integrity score has dropped below 40. This interview will now be ended automatically for recruiter review.");
      setStatusMessage("Integrity score dropped below 40. Ending the interview automatically for recruiter review.");
      setTimeout(() => {
        setPhase("ended");
        // Make sure the backend scores the interview and emails the report to the
        // candidate and HR, even though the interview ended early.
        if (interviewIdRef.current) {
          api.post(`/api/platform/interviews/${interviewIdRef.current}/end?reason=integrity`).catch(() => {});
        }
        stopAndUploadRecording().finally(() => setTimeout(() => router.push(`/report/${interviewIdRef.current}`), 1200));
      }, 4500);
      return;
    }
    if (integrityScore < 50 && !below50Alerted) {
      setBelow50Alerted(true);
      setIntegrityAlert({
        title: "INTEGRITY WARNING",
        message: "Your integrity score is below 50. Please make sure you are clearly visible on camera. If it drops below 40, the interview will end automatically.",
      });
      speakIntegrityAlert("integrity_warning", "Warning. Your integrity score is below 50. Please make sure you are visible on camera.");
      setTimeout(() => setIntegrityAlert(null), 6000);
    } else if (integrityScore >= 50 && below50Alerted) {
      setBelow50Alerted(false);
    }
  }, [integrityScore, below50Alerted, router, stopAndUploadRecording, speakIntegrityAlert]);

  // Tab / window switching. The browser itself reports it (visibilitychange fires
  // when the tab is hidden or minimised; blur fires when another window or app
  // takes focus), so this works with no AI. The big red screen is raised the
  // INSTANT the candidate leaves, is drawn into the recorded video the whole
  // time they are away (see the hidden-tab ticker in startRecording), and stays
  // for 6 more seconds after they come back so they -- and HR -- clearly see it.
  useEffect(() => {
    let hiddenAt = 0;
    const TAB_TITLE = "TAB SWITCH DETECTED";
    const TAB_MESSAGE = "You left the interview tab. Switching tabs or windows is not allowed. Return to this tab immediately. This has been recorded and will be reviewed by HR.";
    const onVisibility = () => {
      if (document.hidden) {
        hiddenAt = Date.now();
        raiseAlert("tab", TAB_TITLE, TAB_MESSAGE, { sticky: true, holdMs: 8000 });
        sendIntegrityEvent("tab_hidden", 6, 0.9, { at: new Date().toISOString() });
      } else {
        const away = hiddenAt ? Math.round((Date.now() - hiddenAt) / 1000) : 0;
        hiddenAt = 0;
        clearAlert("tab", 6000);
        if (away > 0) sendIntegrityEvent("tab_returned", 0, 0.9, { away_seconds: away });
      }
    };
    let blurTimer: ReturnType<typeof setTimeout> | null = null;
    const onBlur = () => {
      sendIntegrityEvent("window_blur", 3, 0.6, { at: new Date().toISOString() });
      // Focus moving into the 3D-avatar iframe on this same page is not a switch.
      if (blurTimer) clearTimeout(blurTimer);
      blurTimer = setTimeout(() => {
        if (document.hidden) return; // the tab-hidden path above already handles it
        if (document.activeElement && document.activeElement.tagName === "IFRAME") return;
        if (document.hasFocus()) return;
        raiseAlert("tab", "WINDOW SWITCH DETECTED", "You clicked outside the interview window. Do not use other windows or apps during the interview. Return immediately. This has been recorded for HR.", { sticky: true, holdMs: 5000 });
      }, 400);
    };
    const onFocus = () => {
      if (blurTimer) { clearTimeout(blurTimer); blurTimer = null; }
      if (!document.hidden) clearAlert("tab", 4000);
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", onBlur);
    window.addEventListener("focus", onFocus);
    return () => {
      if (blurTimer) clearTimeout(blurTimer);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("focus", onFocus);
    };
  }, [sendIntegrityEvent, raiseAlert, clearAlert]);

  useEffect(() => {
    const finalize = () => { if (recordingRef.current && recordingRef.current.state !== "inactive") recordingRef.current.stop(); };
    window.addEventListener("pagehide", finalize);
    return () => {
      window.removeEventListener("pagehide", finalize);
      if (recordingRetryTimerRef.current) { clearInterval(recordingRetryTimerRef.current); recordingRetryTimerRef.current = null; }
      // Release the shared recording mic track when the interview page itself
      // unmounts, so it isn't left open in the background.
      micStreamRef.current?.getTracks().forEach((t) => t.stop());
      micStreamRef.current = null;
    };
  }, []);

  const handleProctoringViolation = useCallback(
    async (type: ProctoringViolation) => {
      if (!interviewIdRef.current) return;
      // Suppressed while the candidate is in the round-checkpoint "I'll
      // wait" window (see checkpointWaitingRef above) -- stepping out of
      // frame here is expected, not a proctoring concern.
      if (checkpointWaitingRef.current) return;
      try {
        const { data } = await api.post("/api/interview/proctoring-event", {
          interview_id: interviewIdRef.current,
          event_type: type,
        });
        setWarnings(data.warning_count);
        setStatusMessage(data.message);
        if (data.terminated) {
          setPhase("ended");
          voiceEngineRef.current?.stop();
          clearNoResponseTimer();
          stopAndUploadRecording().finally(() => setTimeout(() => router.push("/dashboard"), 3500));
        }
      } catch (e) {
        console.error(e);
      }
    },
    [router]
  );

  const avatarState = phase === "speaking" ? "speaking" : phase === "listening" ? "listening" : "idle";

  return (
    <div className="min-h-screen px-4 py-6 md:px-10">
      <video ref={recordingVideoRef} muted playsInline className="hidden" />
      <canvas ref={recordingCanvasRef} className="hidden" />
      {!audioUnlocked && (
        <div className="fixed inset-0 z-[90] bg-black/90 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="max-w-md w-full rounded-3xl border border-accent-400/30 bg-slate-900 p-8 text-center">
            <h2 className="text-xl font-bold text-white">Ready to begin?</h2>
            <p className="text-sm text-gray-400 mt-3">
              Tap the button below to turn on sound. This lets you hear the interviewer speak and lets the recruiter's recording capture the interviewer's voice too.
            </p>
            <button
              disabled={enablingAudio}
              onClick={async () => {
                setEnablingAudio(true);
                await unlockAudioPlayback();
                // A deliberate, visible pause before the overlay drops --
                // long enough to read as "setting things up", short enough
                // not to feel like a stall. unlockAudioPlayback() above is
                // usually near-instant, so without this the button tap and
                // the interviewer's first word could land almost back to back.
                await new Promise((resolve) => setTimeout(resolve, 1500));
                setAudioUnlocked(true);
              }}
              className="mt-6 w-full rounded-xl bg-accent-500 hover:bg-accent-400 disabled:opacity-70 disabled:cursor-wait text-white font-semibold py-3 transition"
            >
              {enablingAudio ? "Connecting…" : "Enable sound & start interview"}
            </button>
          </div>
        </div>
      )}
      <AnimatePresence>
        {shownAlert && (
          <motion.div initial={{opacity:0}} animate={{opacity:1}} exit={{opacity:0}} className="fixed inset-0 z-[70] bg-rose-950/90 flex items-center justify-center p-4">
            <motion.div initial={{scale:.94}} animate={{scale:1}} className="max-w-3xl w-full rounded-3xl border-4 border-rose-500 bg-rose-950 p-10 shadow-2xl text-center">
              <AlertTriangle size={72} className="mx-auto text-rose-300" />
              <h2 className="text-4xl md:text-5xl font-extrabold text-white mt-4 tracking-wide">{shownAlert.title}</h2>
              <p className="text-rose-100 text-xl md:text-2xl mt-5 leading-relaxed">{shownAlert.message}</p>
              <p className="text-xs text-rose-200/70 mt-4">Integrity signals are risk indicators and may be reviewed by HR; they are not automatic proof of misconduct.</p>
            </motion.div>
          </motion.div>
        )}
        {roundResult && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 pointer-events-none">
            <motion.div initial={{ scale: 0.92, y: 20 }} animate={{ scale: 1, y: 0 }} className="glass-strong rounded-3xl p-8 max-w-md w-full text-center border border-accent-400/30">
              <p className="text-xs uppercase tracking-[0.25em] text-accent-300 mb-3">Round Result</p>
              <div className="text-5xl font-bold text-white mb-2">{Number(roundResult.technical_score || 0).toFixed(1)}<span className="text-xl text-gray-400">/10</span></div>
              <p className={`text-lg font-semibold ${roundResult.advanced_to_next ? "text-emerald-400" : "text-rose-400"}`}>
                {roundResult.advanced_to_next ? "Qualified for the next round" : "Not qualified for the next round"}
              </p>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
      <div className="max-w-6xl mx-auto grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 glass-strong rounded-3xl p-6 flex flex-col">
          <div className="flex items-center justify-between mb-4">
            <span className="text-xs uppercase tracking-wide text-accent-400 font-semibold">
              {ROUND_LABELS[roundName] || roundName.replace(/_/g, " ")}
            </span>
            <div className="flex items-center gap-3 text-xs">
              <span className="flex items-center gap-1 text-cyan-300"><Clock3 size={14} /> {Math.floor(secondsLeft / 60)}:{String(secondsLeft % 60).padStart(2, "0")}</span>
              <span className={`flex items-center gap-1 ${integrityScore >= 80 ? "text-emerald-300" : integrityScore >= 60 ? "text-amber-300" : "text-rose-300"}`}><ShieldCheck size={14} /> Integrity {integrityScore.toFixed(0)}</span>
              {/* Was gated on recordingEnabled, which defaults to true and
                  only flips false on an outright error -- so it stayed true
                  (badge showing "REC") even during the many seconds a slow
                  camera-permission prompt or slow /start response left
                  startRecording() never actually able to run yet, and even
                  after MediaRecorder silently died mid-interview (see
                  recorder.onerror below). Gating on recordingActive means
                  this badge only shows once a MediaRecorder has actually
                  started, and reflects a mid-interview death immediately
                  instead of a whole session's worth of false confidence. */}
              {recordingActive && <span className="flex items-center gap-1 text-rose-300"><Video size={14} /> REC</span>}
              {recordingEnabled && !recordingActive && !recordingFailed && (
                <span className="flex items-center gap-1 text-amber-300" title="Waiting for the camera to be ready before recording can start.">
                  <Video size={14} /> Starting recording…
                </span>
              )}
              {/* Recording used to fail silently (browser doesn't support the
                  codec, camera/mic permission hiccup, etc.) and HR would just
                  find no recording afterwards with no clue why. This makes
                  that failure visible the moment it happens instead. */}
              {recordingFailed && <span className="flex items-center gap-1 text-amber-300" title="This browser could not record this session; HR review will not have a recording for it."><Video size={14} /> Recording unavailable</span>}
            </div>
            {warnings > 0 && (
              <span className="text-xs text-amber-400 flex items-center gap-1">
                <AlertTriangle size={14} /> {warnings} integrity warning{warnings === 1 ? "" : "s"}
              </span>
            )}
          </div>

          <div className="h-80 rounded-2xl bg-black/30 mb-4">
            <RealisticInterviewer state={avatarState} amplitude={amplitude} />
          </div>

          <AnimatePresence mode="wait">
            <motion.div
              key={current?.question_id || "loading"}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="glass rounded-2xl p-5 mb-4"
            >
              <p className="text-gray-100 text-lg leading-relaxed">
                {current?.question_text || "Preparing your interview..."}
              </p>
            </motion.div>
          </AnimatePresence>

          <div className="flex items-center gap-3 mb-2">
            <div
              className={`w-3 h-3 rounded-full ${
                phase === "listening"
                  ? "bg-emerald-400 animate-pulseSlow"
                  : phase === "speaking"
                  ? "bg-accent-400 animate-pulseSlow"
                  : "bg-gray-600"
              }`}
            />
            <span className="text-sm text-gray-400">
              {phase === "speaking" && "Interviewer is speaking..."}
              {phase === "listening" && "Listening -- take your time"}
              {phase === "processing" && "Evaluating your answer..."}
              {phase === "loading" && "Setting up your interview..."}
              {phase === "ended" && "Interview session ended."}
            </span>
          </div>

          {(phase === "listening" || (phase === "processing" && interimText)) && (
            <div className="glass rounded-xl p-4 min-h-[60px] flex items-start gap-2">
              <Mic size={16} className="text-emerald-400 mt-1 flex-shrink-0" />
              {/* The WHOLE answer, from the first word to the latest, stays visible
                  (it grows downward and scrolls only if it gets very long) instead of
                  showing one changing line. */}
              <div ref={transcriptBoxRef} className="text-sm text-gray-200 whitespace-pre-wrap break-words max-h-56 overflow-y-auto w-full leading-relaxed">{interimText || "..."}</div>
            </div>
          )}

          {statusMessage && <p className="text-xs text-gray-500 mt-3">{statusMessage}</p>}
          {lastFeedback && phase !== "listening" && (
            <p className="text-xs text-accent-300 mt-2 italic">{lastFeedback}</p>
          )}
        </div>

        <div className="space-y-4">
          <CameraMonitor
            active={phase !== "ended"}
            onFacePresence={(present) => { candidatePresentRef.current = present; }}
            onViolation={(type) => {
              // Suppressed while the candidate is in the round-checkpoint
              // "I'll wait" window (see checkpointWaitingRef) -- stepping
              // out of frame here is expected, not a proctoring concern.
              if (checkpointWaitingRef.current) return;
              const critical = type === "multiple_faces" || type === "phone_detected";
              // The big red screen for looking aside / phone / extra person / no
              // face is driven by onLiveFlags below (it stays up while the
              // condition lasts). A camera that was switched off has no "live"
              // state, so it gets a timed banner here.
              if (type === "camera_disconnected") raiseAlert("camera_disconnected", "CAMERA TURNED OFF", "Don't turn off or close the camera.", { holdMs: 5000 });
              sendIntegrityEvent(type, type === "multiple_faces" ? 18 : type === "phone_detected" ? 16 : type === "looking_away" ? 5 : 6, critical ? 0.82 : 0.68, {source:"live_camera_monitor"});
            }}
            onLiveFlags={(flags) => {
              const LIVE: Record<string, { title: string; message: string }> = {
                looking_away: { title: "DON'T LOOK ASIDE", message: "You have been looking away from the screen for more than 7 seconds. Look at the camera and keep your face in the centre." },
                phone_detected: { title: "MOBILE PHONE DETECTED", message: "A mobile phone is visible in the camera. Remove it immediately. Phones are not allowed during the interview." },
                multiple_faces: { title: "MORE THAN ONE PERSON DETECTED", message: "Only the candidate may be in the camera. Anyone else must leave the frame immediately." },
                no_face: { title: "FACE NOT VISIBLE", message: "Please be visible to continue. We cannot move forward without your visibility." },
                camera_covered: { title: "CAMERA COVERED", message: "Don't cover the camera. Remove anything blocking it." },
              };
              const active = checkpointWaitingRef.current ? [] : flags;
              Object.keys(LIVE).forEach((key) => {
                if (active.includes(key as ProctoringViolation)) {
                  raiseAlert(key, LIVE[key].title, LIVE[key].message, { sticky: true, holdMs: 4000 });
                } else if (liveFlagKeysRef.current.has(key)) {
                  clearAlert(key, 2500);
                }
              });
              liveFlagKeysRef.current = new Set(active);
            }}
            onDetectorStatus={(status) => setDetectorStatus(status)}
            onStreamReady={(stream) => { candidateVideoStreamRef.current = stream; if (stream) setTimeout(ensureRecordingStarted, 500); }}
            onAvailabilityChange={(availability, message) => {
              cameraAvailabilityRef.current = availability;
              setCameraAvailability(availability);
              if (availability === "unavailable") setStatusMessage(message);
            }}
          />
          {cameraAvailability === "unavailable" && (
            <div className="glass rounded-2xl p-4 border border-amber-400/20">
              <p className="text-xs font-semibold text-amber-300">Emergency camera-free mode</p>
              <p className="text-xs text-gray-400 mt-1">
                The system could not use this device&apos;s camera. Your interview will continue normally, but camera
                proctoring is disabled for this session.
              </p>
            </div>
          )}
          <div className="glass rounded-2xl p-5">
            <h3 className="text-sm font-semibold text-white mb-2">Tips</h3>
            <ul className="text-xs text-gray-400 space-y-1.5">
              <li>Speak naturally -- pauses to think are completely fine.</li>
              <li>{cameraAvailability === "available" ? "Stay centered in the camera frame." : "Camera is unavailable; continue answering normally."}</li>
              <li>You may ask for clarification, request a repeat, or respond naturally at any time.</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
