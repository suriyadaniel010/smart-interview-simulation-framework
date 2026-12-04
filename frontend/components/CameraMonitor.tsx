"use client";

import { useEffect, useRef, useState } from "react";

export type ProctoringViolation = "no_face" | "multiple_faces" | "camera_covered" | "looking_away" | "phone_detected" | "camera_disconnected";
export type CameraAvailability = "initializing" | "available" | "unavailable";
export type FacePose = { yaw: number; pitch: number };
export type DetectorStatus = { face: boolean; phone: boolean };

interface CameraMonitorProps {
  onViolation: (type: ProctoringViolation) => void;
  active: boolean;
  onAvailabilityChange?: (availability: CameraAvailability, message: string) => void;
  onStreamReady?: (stream: MediaStream | null) => void;
  onFacePose?: (pose: FacePose) => void;
  // Live, ungated "is someone there right now" signal (every detection frame).
  onFacePresence?: (present: boolean) => void;
  // Fired whenever the SET of conditions that are currently active (already
  // past their time threshold, e.g. looking aside for 7 s, a phone in view)
  // changes. The interview page uses this to keep the big red warning on
  // screen -- and in the recorded video -- for as long as the condition lasts.
  onLiveFlags?: (flags: ProctoringViolation[]) => void;
  // Tells the page which detectors actually loaded, so a failed model download
  // is shown to the candidate/HR instead of silently disabling a check.
  onDetectorStatus?: (status: DetectorStatus) => void;
}

// ---- Tunable detection settings -------------------------------------------
// Looking away (left / right / up / down) must be sustained this long before a
// warning is raised. Looking at the centre of the screen never counts.
export const LOOK_AWAY_WARNING_MS = 7000;
const LOOK_AWAY_RESET_MS = 800;       // must be back to centre this long to reset the timer
const NO_FACE_MS = 2500;
const YAW_DEVIATION = 0.17;           // head turned left/right (~25-30 deg) from the candidate's own centre
const PITCH_DOWN_DEVIATION = 0.14;    // head tilted down from the candidate's own centre
const PITCH_UP_DEVIATION = 0.14;      // head tilted up from the candidate's own centre
const BASELINE_SAMPLES = 12;          // frames used to learn the candidate's own "looking at the screen" pose
const OBJECT_CHECK_MS = 450;          // how often the phone / person detector runs
const PHONE_SCORE = 0.35;             // "cell phone" confidence needed (was 0.62 -- far too strict for a phone held in a hand)
const PHONE_LIKE_SCORE = 0.55;        // a phone is sometimes labelled "remote"
const PERSON_SCORE = 0.5;
const MULTI_HOLD_MS = 1500;           // keep the "more than one person" flag this long after the last sighting

// COCO-SSD sometimes returns two overlapping boxes for ONE person. Boxes that
// overlap heavily (or sit almost inside each other) are treated as the same
// person so a single candidate is never counted as "more than one person".
function countDistinctPersons(boxes: number[][]): number {
  const kept: number[][] = [];
  for (const b of boxes) {
    const [x, y, w, h] = b;
    let same = false;
    for (const k of kept) {
      const [kx, ky, kw, kh] = k;
      const ix = Math.max(0, Math.min(x + w, kx + kw) - Math.max(x, kx));
      const iy = Math.max(0, Math.min(y + h, ky + kh) - Math.max(y, ky));
      const inter = ix * iy;
      const smaller = Math.min(w * h, kw * kh) || 1;
      const union = w * h + kw * kh - inter || 1;
      if (inter / union > 0.6 || inter / smaller > 0.85) { same = true; break; }
    }
    if (!same) kept.push(b);
  }
  return kept.length;
}

export default function CameraMonitor({ onViolation, active, onAvailabilityChange, onStreamReady, onFacePose, onFacePresence, onLiveFlags, onDetectorStatus }: CameraMonitorProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [ready, setReady] = useState(false);
  const [availability, setAvailability] = useState<CameraAvailability>("initializing");
  const [status, setStatus] = useState<"ok" | "warning">("ok");
  const [statusLabel, setStatusLabel] = useState("Starting camera...");
  const [retryToken, setRetryToken] = useState(0);
  const [detectors, setDetectors] = useState<DetectorStatus>({ face: false, phone: false });
  const [phoneFailed, setPhoneFailed] = useState(false);

  // Time-based trackers (frame-rate independent).
  const noFaceSince = useRef(0);
  const awaySince = useRef(0);
  const centeredSince = useRef(0);
  const multiFrames = useRef(0);
  const lastMultiFaceAt = useRef(0);
  const lastMultiPersonAt = useRef(0);
  const personHits = useRef(0);
  const phoneHistory = useRef<boolean[]>([]);
  const phoneMisses = useRef(0);
  const phoneActive = useRef(false);
  const coveredStreak = useRef(0);
  const coveredActive = useRef(false);
  const poseSamples = useRef<{ yaw: number; pitch: number }[]>([]);
  const baseline = useRef<{ yaw: number; pitch: number } | null>(null);
  const flags = useRef<Record<string, boolean>>({});

  const faceMeshRef = useRef<any>(null);
  const objectModelRef = useRef<any>(null);
  const lastObjectCheckRef = useRef(0);
  const objectBusyRef = useRef(false);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number>(0);
  const lastViolationAt = useRef<Record<string, number>>({});
  const mountedAt = useRef(Date.now());
  const availabilityCallbackRef = useRef(onAvailabilityChange);
  const facePoseCallbackRef = useRef(onFacePose);
  const facePresenceCallbackRef = useRef(onFacePresence);
  const liveFlagsCallbackRef = useRef(onLiveFlags);
  const detectorStatusCallbackRef = useRef(onDetectorStatus);
  const availabilityRef = useRef<CameraAvailability>("initializing");

  useEffect(() => { availabilityCallbackRef.current = onAvailabilityChange; }, [onAvailabilityChange]);
  useEffect(() => { facePoseCallbackRef.current = onFacePose; }, [onFacePose]);
  useEffect(() => { facePresenceCallbackRef.current = onFacePresence; }, [onFacePresence]);
  useEffect(() => { liveFlagsCallbackRef.current = onLiveFlags; }, [onLiveFlags]);
  useEffect(() => { detectorStatusCallbackRef.current = onDetectorStatus; }, [onDetectorStatus]);

  function publishAvailability(next: CameraAvailability, message: string) {
    availabilityRef.current = next;
    setAvailability(next);
    availabilityCallbackRef.current?.(next, message);
  }

  function publishDetectors(next: DetectorStatus) {
    setDetectors(next);
    detectorStatusCallbackRef.current?.(next);
  }

  // Raise/clear a live flag; the page is only told when the set changes.
  function setFlag(type: ProctoringViolation, on: boolean) {
    if (!!flags.current[type] === on) return;
    flags.current[type] = on;
    liveFlagsCallbackRef.current?.(Object.keys(flags.current).filter((k) => flags.current[k]) as ProctoringViolation[]);
  }

  // How often an event may be re-sent to the backend while a condition lasts.
  // The big on-screen warning is driven by the live flags (it stays on for as
  // long as the condition lasts), so the backend only needs ONE evidence
  // event per episode -- re-sending every few seconds used to pile up risk
  // and end the interview by itself.
  function cooldownFor(_type: ProctoringViolation) {
    return 30000;
  }

  // Detectors need a few seconds to settle (camera exposure, model warm-up),
  // so nothing is sent to the backend during this start-up window.
  const WARMUP_MS = 10000;

  function emit(type: ProctoringViolation) {
    const now = Date.now();
    if (type !== "camera_disconnected" && now - mountedAt.current < WARMUP_MS) return;
    const last = lastViolationAt.current[type] || 0;
    if (now - last < cooldownFor(type)) return;
    lastViolationAt.current[type] = now;
    onViolation(type);
  }

  function reportViolation(type: ProctoringViolation) {
    if (availabilityRef.current !== "available") return;
    emit(type);
  }

  useEffect(() => {
    let cancelled = false;
    setReady(false);
    setStatus("ok");
    setStatusLabel("Starting camera...");
    publishAvailability("initializing", "The system is trying to start your camera automatically.");
    // reset trackers
    noFaceSince.current = 0; awaySince.current = 0; centeredSince.current = 0;
    multiFrames.current = 0; lastMultiFaceAt.current = 0; lastMultiPersonAt.current = 0;
    personHits.current = 0; phoneHistory.current = []; phoneMisses.current = 0; phoneActive.current = false;
    coveredStreak.current = 0; coveredActive.current = false;
    poseSamples.current = []; baseline.current = null; flags.current = {};

    async function setup() {
      try {
        if (!navigator.mediaDevices?.getUserMedia) {
          throw new Error("This browser or device does not support camera access.");
        }

        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }

        const track = stream.getVideoTracks()[0];
        if (!track) throw new Error("No camera device was found.");

        streamRef.current = stream;
        onStreamReady?.(stream);
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }

        track.addEventListener("ended", () => {
          if (cancelled) return;
          emit("camera_disconnected");
          setReady(false);
          setStatus("warning");
          setStatusLabel("Camera disconnected — emergency mode");
          publishAvailability(
            "unavailable",
            "The camera disconnected. The interview will continue in emergency camera-free mode."
          );
        });

        let faceOk = false;
        let phoneOk = false;

        try {
          await loadScript("https://cdn.jsdelivr.net/npm/@mediapipe/face_mesh/face_mesh.js");
          const FaceMesh = (window as any).FaceMesh;
          if (FaceMesh) {
            const faceMesh = new FaceMesh({
              locateFile: (file: string) => `https://cdn.jsdelivr.net/npm/@mediapipe/face_mesh/${file}`,
            });
            faceMesh.setOptions({
              maxNumFaces: 4,
              refineLandmarks: false,
              minDetectionConfidence: 0.4,
              minTrackingConfidence: 0.4,
            });
            faceMesh.onResults((results: any) => handleResults(results.multiFaceLandmarks || []));
            faceMeshRef.current = faceMesh;
            faceOk = true;
          }
        } catch (trackerError) {
          console.warn("Face tracking could not load; camera remains enabled:", trackerError);
        }

        // Phone / extra-person detector. Loaded with a hard time limit so a
        // slow download can never hold the interview up, and it keeps loading
        // in the background if it takes longer than the limit.
        const loadObjects = (async () => {
          try {
            await loadScript("https://cdn.jsdelivr.net/npm/@tensorflow/tfjs@4.22.0/dist/tf.min.js");
            await loadScript("https://cdn.jsdelivr.net/npm/@tensorflow-models/coco-ssd@2.2.3/dist/coco-ssd.min.js");
            const coco = (window as any).cocoSsd;
            if (!coco?.load) throw new Error("coco-ssd not available");
            let model: any = null;
            try {
              // The larger MobileNet-v2 backbone is far better at recognising a
              // phone held in a hand than the default "lite" model.
              model = await coco.load({ base: "mobilenet_v2" });
            } catch (e) {
              console.warn("mobilenet_v2 detector failed, falling back to lite model", e);
              model = await coco.load();
            }
            if (cancelled) return;
            objectModelRef.current = model;
            phoneOk = true;
            publishDetectors({ face: faceOk, phone: true });
          } catch (e) {
            console.warn("Phone/object detector unavailable; face monitoring remains active.", e);
            if (!cancelled) setPhoneFailed(true);
          }
        })();
        await Promise.race([loadObjects, new Promise((resolve) => setTimeout(resolve, 20000))]);
        if (cancelled) return;

        publishDetectors({ face: faceOk, phone: phoneOk });
        setStatusLabel(faceOk ? "Camera ON" : "Camera ON (face tracking unavailable)");
        setReady(true);
        publishAvailability("available", "Camera is on and ready.");
      } catch (error) {
        if (cancelled) return;
        console.warn("Camera setup failed; continuing in emergency mode:", error);
        setReady(false);
        setStatus("warning");
        setStatusLabel("Camera unavailable — emergency mode");
        publishAvailability(
          "unavailable",
          "The camera could not be opened. You may continue the interview in emergency camera-free mode."
        );
      }
    }

    setup();
    return () => {
      cancelled = true;
      cancelAnimationFrame(rafRef.current);
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      onStreamReady?.(null);
      faceMeshRef.current?.close?.();
      faceMeshRef.current = null;
    };
  }, [retryToken]);

  // The face that is largest in the frame is the candidate; smaller ones are extra people.
  function faceWidth(face: any[]): number {
    const a = face[234], b = face[454];
    if (!a || !b) return 0;
    return Math.abs(b.x - a.x);
  }

  function handleResults(faces: any[]) {
    const now = Date.now();
    facePresenceCallbackRef.current?.(faces.length > 0);

    // ---------------- no face ----------------
    if (faces.length === 0) {
      if (!noFaceSince.current) noFaceSince.current = now;
      multiFrames.current = 0;
      // Not centred any more, but do not restart the look-away timer from zero
      // on a one-frame tracking glitch.
      if (now - noFaceSince.current >= NO_FACE_MS) {
        setStatus("warning");
        setStatusLabel("No face detected");
        setFlag("no_face", true);
        reportViolation("no_face");
      }
      return;
    }
    noFaceSince.current = 0;
    setFlag("no_face", false);

    // ---------------- more than one face ----------------
    if (faces.length > 1) {
      multiFrames.current += 1;
      if (multiFrames.current >= 2) {
        lastMultiFaceAt.current = now;
        setStatus("warning");
        setStatusLabel("Multiple people detected");
        setFlag("multiple_faces", true);
        reportViolation("multiple_faces");
      }
    } else {
      multiFrames.current = 0;
    }
    refreshMultiFlag(now);

    // ---------------- head pose of the candidate (largest face) ----------------
    const main = faces.length > 1 ? faces.slice().sort((a, b) => faceWidth(b) - faceWidth(a))[0] : faces[0];
    const yaw = estimateYaw(main);
    const pitch = estimatePitch(main);
    facePoseCallbackRef.current?.({ yaw, pitch });

    // Learn the candidate's own "looking at the screen" pose from the first frames.
    if (!baseline.current) {
      if (Math.abs(yaw) < 0.3 && Math.abs(pitch) < 0.3) poseSamples.current.push({ yaw, pitch });
      if (poseSamples.current.length >= BASELINE_SAMPLES) {
        const med = (arr: number[]) => arr.slice().sort((x, y) => x - y)[Math.floor(arr.length / 2)];
        baseline.current = {
          yaw: Math.max(-0.12, Math.min(0.12, med(poseSamples.current.map((p) => p.yaw)))),
          pitch: Math.max(-0.12, Math.min(0.12, med(poseSamples.current.map((p) => p.pitch)))),
        };
      }
      return; // calibrating (about 3 seconds) -- no look-away judgement yet
    }

    const dyaw = yaw - baseline.current.yaw;
    const dpitch = pitch - baseline.current.pitch;
    const turned = Math.abs(dyaw) > YAW_DEVIATION;
    const down = dpitch > PITCH_DOWN_DEVIATION;
    const up = dpitch < -PITCH_UP_DEVIATION;

    if (turned || down || up) {
      centeredSince.current = 0;
      if (!awaySince.current) awaySince.current = now;
      const elapsed = now - awaySince.current;
      const direction = turned ? (dyaw > 0 ? "right" : "left") : down ? "down" : "up";
      if (elapsed >= LOOK_AWAY_WARNING_MS) {
        setStatus("warning");
        setStatusLabel(`Don't look aside (${direction})`);
        setFlag("looking_away", true);
        reportViolation("looking_away");
      } else if (elapsed >= 2000) {
        setStatus("warning");
        setStatusLabel(`Look at the camera (${Math.ceil((LOOK_AWAY_WARNING_MS - elapsed) / 1000)}s)`);
      }
    } else {
      if (!centeredSince.current) centeredSince.current = now;
      if (now - centeredSince.current >= LOOK_AWAY_RESET_MS) {
        awaySince.current = 0;
        setFlag("looking_away", false);
        if (!flags.current["multiple_faces"] && !flags.current["phone_detected"]) {
          setStatus("ok");
          setStatusLabel("Camera ON");
        }
      }
    }
  }

  function refreshMultiFlag(now: number) {
    const lastSeen = Math.max(lastMultiFaceAt.current, lastMultiPersonAt.current);
    setFlag("multiple_faces", !!lastSeen && now - lastSeen < MULTI_HOLD_MS);
  }

  function estimateYaw(landmarks: any[]): number {
    const nose = landmarks[1];
    const leftEyeOuter = landmarks[33];
    const rightEyeOuter = landmarks[263];
    if (!nose || !leftEyeOuter || !rightEyeOuter) return 0;
    const eyeMidX = (leftEyeOuter.x + rightEyeOuter.x) / 2;
    const eyeSpan = Math.abs(rightEyeOuter.x - leftEyeOuter.x) || 0.001;
    return (nose.x - eyeMidX) / eyeSpan;
  }

  function estimatePitch(landmarks: any[]): number {
    const nose = landmarks[1];
    const eyeL = landmarks[33];
    const eyeR = landmarks[263];
    const chin = landmarks[152];
    if (!nose || !eyeL || !eyeR || !chin) return 0;
    const eyeY = (eyeL.y + eyeR.y) / 2;
    const faceHeight = Math.abs(chin.y - eyeY) || 0.001;
    // > 0 = looking down, < 0 = looking up (relative to the candidate's own baseline).
    return ((nose.y - eyeY) / faceHeight) - 0.35;
  }

  function checkCoveredFrame() {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || video.readyState < 2 || availabilityRef.current !== "available") return;
    canvas.width = 64;
    canvas.height = 48;
    const context = canvas.getContext("2d");
    if (!context) return;
    context.drawImage(video, 0, 0, 64, 48);
    const frame = context.getImageData(0, 0, 64, 48).data;
    let total = 0;
    for (let index = 0; index < frame.length; index += 4) {
      total += (frame[index] + frame[index + 1] + frame[index + 2]) / 3;
    }
    if (total / (frame.length / 4) < 8) {
      coveredStreak.current += 1;
      if (coveredStreak.current >= 4) {
        coveredActive.current = true;
        setFlag("camera_covered", true);
        reportViolation("camera_covered");
      }
    } else {
      coveredStreak.current = 0;
      if (coveredActive.current) { coveredActive.current = false; setFlag("camera_covered", false); }
    }
  }

  // Phone + extra-person detection (COCO-SSD). Runs every ~450 ms.
  async function checkObjects(timestamp: number) {
    const model = objectModelRef.current;
    const video = videoRef.current;
    if (!model || !video || video.readyState < 2) return;
    if (objectBusyRef.current || timestamp - lastObjectCheckRef.current < OBJECT_CHECK_MS) return;
    lastObjectCheckRef.current = timestamp;
    objectBusyRef.current = true;
    try {
      const items: any[] = await model.detect(video, 20);
      const now = Date.now();

      const phoneSeen = items.some((x) => (x.class === "cell phone" && x.score >= PHONE_SCORE) || (x.class === "remote" && x.score >= PHONE_LIKE_SCORE));
      phoneHistory.current.push(phoneSeen);
      if (phoneHistory.current.length > 4) phoneHistory.current.shift();
      const hits = phoneHistory.current.filter(Boolean).length;
      if (hits >= 2) {
        phoneActive.current = true;
        phoneMisses.current = 0;
        setStatus("warning");
        setStatusLabel("Mobile phone detected");
        setFlag("phone_detected", true);
        reportViolation("phone_detected");
      } else if (phoneActive.current) {
        phoneMisses.current += 1;
        if (phoneMisses.current >= 4) { // ~1.8 s without the phone in view
          phoneActive.current = false;
          phoneHistory.current = [];
          setFlag("phone_detected", false);
        }
      }

      // A second person in the frame, even when their face is turned away or
      // too small for the face tracker, still shows up as a second "person".
      const personBoxes: number[][] = items
        .filter((x) => x.class === "person" && x.score >= PERSON_SCORE)
        .map((x) => x.bbox as number[]);
      const persons = countDistinctPersons(personBoxes);
      if (persons >= 2) {
        personHits.current += 1;
        if (personHits.current >= 2) {
          lastMultiPersonAt.current = now;
          setStatus("warning");
          setStatusLabel("Multiple people detected");
          setFlag("multiple_faces", true);
          reportViolation("multiple_faces");
        }
      } else {
        personHits.current = 0;
      }
      refreshMultiFlag(now);
    } catch {
      /* a single failed detection must never break the loop */
    } finally {
      objectBusyRef.current = false;
    }
  }

  useEffect(() => {
    if (!active || !ready || availability !== "available") return;
    let lastCheck = 0;
    const loop = async (timestamp: number) => {
      if (timestamp - lastCheck > 250) {
        lastCheck = timestamp;
        checkCoveredFrame();
        checkObjects(timestamp);
        if (faceMeshRef.current && videoRef.current) {
          try {
            await faceMeshRef.current.send({ image: videoRef.current });
          } catch {
            // FaceMesh may briefly reject frames while warming up.
          }
        }
      }
      rafRef.current = requestAnimationFrame(loop);
    };
    rafRef.current = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafRef.current);
  }, [active, availability, ready]);

  return (
    <div className="relative rounded-2xl overflow-hidden border border-accent-400/20 aspect-video bg-black/40">
      <video
        ref={videoRef}
        muted
        playsInline
        className={`w-full h-full object-cover scale-x-[-1] ${availability === "available" ? "block" : "hidden"}`}
      />
      <canvas ref={canvasRef} className="hidden" />

      {availability !== "available" && (
        <div className="absolute inset-0 flex flex-col items-center justify-center px-6 text-center bg-slate-950/90">
          <div className="text-4xl mb-3">📷</div>
          <p className="text-sm font-semibold text-white">
            {availability === "initializing" ? "Opening camera..." : "Camera unavailable"}
          </p>
          <p className="text-xs text-gray-400 mt-2 max-w-sm">
            {availability === "initializing"
              ? "Please allow camera access when the browser asks."
              : "Camera integrity monitoring is unavailable. The session will be marked for recruiter review."}
          </p>
          {availability === "unavailable" && (
            <button
              type="button"
              onClick={() => setRetryToken((value) => value + 1)}
              className="mt-4 px-4 py-2 rounded-xl bg-accent-600/25 text-accent-200 text-xs border border-accent-400/30"
            >
              Retry Camera
            </button>
          )}
        </div>
      )}

      <div
        className={`absolute top-3 right-3 px-3 py-1 rounded-full text-xs font-medium ${
          status === "ok" ? "bg-emerald-500/20 text-emerald-300" : "bg-amber-500/20 text-amber-300"
        }`}
      >
        {status === "ok" ? `● ${statusLabel}` : `⚠ ${statusLabel}`}
      </div>
      {availability === "available" && (
        <div className="absolute bottom-2 left-2 flex gap-1.5 text-[10px]">
          <span className={`px-2 py-0.5 rounded-full ${detectors.face ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/25 text-rose-200"}`}>Face check {detectors.face ? "ON" : "OFF"}</span>
          <span className={`px-2 py-0.5 rounded-full ${detectors.phone ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/25 text-rose-200"}`}>Phone check {detectors.phone ? "ON" : phoneFailed ? "OFF (offline)" : "loading…"}</span>
        </div>
      )}
    </div>
  );
}

function loadScript(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[src="${src}"]`) as HTMLScriptElement | null;
    if (existing) {
      if ((existing as any).dataset.loaded === "1") { resolve(); return; }
      existing.addEventListener("load", () => resolve());
      existing.addEventListener("error", () => reject(new Error(`Failed to load script: ${src}`)));
      return;
    }
    const script = document.createElement("script");
    script.src = src;
    script.crossOrigin = "anonymous";
    script.onload = () => { script.dataset.loaded = "1"; resolve(); };
    script.onerror = () => reject(new Error(`Failed to load script: ${src}`));
    document.head.appendChild(script);
  });
}
