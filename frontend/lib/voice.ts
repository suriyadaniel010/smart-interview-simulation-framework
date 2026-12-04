
let captureContext: AudioContext | null = null;
let captureDestination: MediaStreamAudioDestinationNode | null = null;
function ensureCaptureDestination() {
  if (!captureContext) captureContext = new (window.AudioContext || (window as any).webkitAudioContext)();
  if (!captureDestination) captureDestination = captureContext.createMediaStreamDestination();
  return { ctx: captureContext, dest: captureDestination };
}
export function getInterviewerAudioStream(): MediaStream | null {
  if (typeof window === "undefined") return null;
  try { return ensureCaptureDestination().dest.stream; } catch { return null; }
}

/**
 * Must be called synchronously from inside a real click/tap handler, before
 * the interview's very first question is ever spoken. The interview used to
 * start entirely on its own -- a page-load useEffect called /api/interview/start
 * and then spoke the opening question -- with no click on THIS document at
 * all (a click on an earlier page, e.g. mic-check's "Start" button, does not
 * count: Chrome/Safari only allow the first audio.play()/AudioContext.resume()
 * on a document either during a user gesture's own call stack, or once that
 * gesture has already unlocked the page, and the async /start round-trip
 * plus camera setup reliably outlasts that gesture's few-second window).
 * That silently blocked BOTH the interviewer's TTS playback and, because the
 * avatar's mouth is driven purely by measured audio amplitude (see
 * avatar-runtime.html), its lip-sync -- the avatar just idled through its
 * normal blink loop and never looked like it was speaking, and the candidate
 * heard nothing at all.
 *
 * Calling this from a real click unlocks: (1) the shared AudioContext used
 * for both interviewer TTS and the recording's audio mix, (2) HTMLMediaElement
 * playback in general (via a ~0.05s silent clip), and (3) the browser's
 * speechSynthesis engine (via a silent warm-up utterance) -- all inside the
 * gesture, so every later programmatic speakText()/playCue() call, even
 * though none of them is itself triggered by a click, is still allowed to
 * actually produce sound.
 */
export async function unlockAudioPlayback(): Promise<void> {
  try {
    const shared = ensureCaptureDestination();
    if (shared.ctx.state === "suspended") await shared.ctx.resume().catch(() => {});
  } catch { /* best-effort -- speakText's own per-call resume/fallback still applies */ }
  try {
    const silent = new Audio(
      "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA="
    );
    await silent.play().catch(() => {});
  } catch { /* best-effort */ }
  try {
    if ("speechSynthesis" in window) {
      const warm = new SpeechSynthesisUtterance(" ");
      warm.volume = 0;
      window.speechSynthesis.speak(warm);
    }
  } catch { /* best-effort */ }
}

type OnFinalTranscript = (transcript: string) => void;
type OnInterim = (interimText: string) => void;
type OnSilenceTick = (secondsSilent: number) => void;
type OnSpeechStart = () => void;
type OnError = (message: string) => void;
type OnReady = () => void;
type OnNotice = () => void;

const SILENCE_AFTER_SPEECH_MS = 5000;
// A candidate who has only said a word or two and then pauses is almost
// always still thinking/about to continue, not done -- finalizing on the
// same 5s used for a substantial answer cut them off mid-thought ("if I say
// a single word and take a little gap, it shouldn't evaluate, it should let
// me continue"). Short utterances get a longer grace window; once there's
// enough said that a pause more plausibly means "I'm finished", the shorter
// window applies as before.
// UPDATED (latest requirement): the rule is now the same for every answer --
// 5 seconds of silence after the candidate stops speaking ends the answer and
// it is evaluated, whether they said one line or ten. If they start speaking
// again before the 5 seconds are up, the timer restarts and the new words are
// simply added to the same answer (the transcript keeps accumulating).
const SILENCE_AFTER_SHORT_ANSWER_MS = 5000;
// After this much silence the UI tells the candidate the answer is about to
// be evaluated and that they can still keep talking.
const EVALUATING_HINT_MS = 3000;
const SHORT_ANSWER_WORD_THRESHOLD = 6;

export class VoiceEngine {
  private recognition: any = null;
  private finalTranscript = "";
  private interimTranscript = "";
  private silenceTimer: ReturnType<typeof setTimeout> | null = null;
  private tickInterval: ReturnType<typeof setInterval> | null = null;
  private silenceStartedAt = 0;
  private listening = false;
  private speechDetected = false;
  private hintTimer: ReturnType<typeof setTimeout> | null = null;
  private hintShown = false;

  onEvaluating: OnNotice = () => {};
  onSpeechResume: OnNotice = () => {};
  onFinal: OnFinalTranscript = () => {};
  onInterim: OnInterim = () => {};
  onSilenceTick: OnSilenceTick = () => {};
  onSpeechStart: OnSpeechStart = () => {};
  onError: OnError = () => {};
  onReady: OnReady = () => {};

  isSupported(): boolean {
    if (typeof window === "undefined") return false;
    return !!(window as any).webkitSpeechRecognition || !!(window as any).SpeechRecognition;
  }

  start(): boolean {
    if (!this.isSupported()) {
      this.onError("Voice recognition is not supported in this browser. Use Google Chrome or Microsoft Edge.");
      return false;
    }

    this.stop();
    const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    this.recognition = new SpeechRecognition();
    this.recognition.continuous = true;
    this.recognition.interimResults = true;
    this.recognition.lang = "en-IN";
    this.finalTranscript = "";
    this.interimTranscript = "";
    this.speechDetected = false;
    this.listening = true;

    this.recognition.onstart = () => { this.onReady(); };

    this.recognition.onresult = (event: any) => {
      let interim = "";
      let receivedSpeech = false;
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const piece = event.results[i][0].transcript;
        if (piece.trim()) receivedSpeech = true;
        if (event.results[i].isFinal) this.finalTranscript += piece + " ";
        else interim += piece;
      }
      this.interimTranscript = interim;
      if (receivedSpeech) {
        if (!this.speechDetected) this.onSpeechStart();
        if (this.hintShown) { this.hintShown = false; this.onSpeechResume(); }
        this.speechDetected = true;
        this._resetSilenceTimer();
      }
      this.onInterim(`${this.finalTranscript}${interim}`.trim());
    };

    this.recognition.onerror = (event: any) => {
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        this.listening = false;
        this.onError("Microphone permission was blocked. Allow microphone access and restart the interview.");
      } else if (event.error !== "no-speech" && event.error !== "aborted") {
        console.warn("SpeechRecognition error:", event.error);
      }
    };

    this.recognition.onend = () => {
      if (this.listening) {
        setTimeout(() => {
          if (!this.listening) return;
          try { this.recognition.start(); } catch { /* already active */ }
        }, 250);
      }
    };

    try {
      this.recognition.start();
      return true;
    } catch {
      this.onError("Could not start microphone recognition. Please refresh and allow microphone access.");
      return false;
    }
  }

  private _resetSilenceTimer() {
    if (!this.speechDetected) return;
    if (this.silenceTimer) clearTimeout(this.silenceTimer);
    if (this.tickInterval) clearInterval(this.tickInterval);
    if (this.hintTimer) clearTimeout(this.hintTimer);
    this.hintShown = false;
    this.hintTimer = setTimeout(() => { this.hintShown = true; this.onEvaluating(); }, EVALUATING_HINT_MS);
    this.silenceStartedAt = Date.now();
    this.tickInterval = setInterval(() => {
      this.onSilenceTick(Math.floor((Date.now() - this.silenceStartedAt) / 1000));
    }, 1000);
    const wordsSoFar = `${this.finalTranscript}${this.interimTranscript}`.trim().split(/\s+/).filter(Boolean).length;
    const timeout = wordsSoFar <= SHORT_ANSWER_WORD_THRESHOLD ? SILENCE_AFTER_SHORT_ANSWER_MS : SILENCE_AFTER_SPEECH_MS;
    this.silenceTimer = setTimeout(() => this._finishListening(), timeout);
  }

  private _finishListening() {
    const transcript = `${this.finalTranscript}${this.interimTranscript}`.trim();
    if (!transcript) return;
    this.listening = false;
    this._clearTimers();
    if (this.recognition) {
      try { this.recognition.stop(); } catch { /* noop */ }
    }
    this.onFinal(transcript);
  }

  private _clearTimers() {
    if (this.silenceTimer) clearTimeout(this.silenceTimer);
    if (this.tickInterval) clearInterval(this.tickInterval);
    if (this.hintTimer) clearTimeout(this.hintTimer);
    this.silenceTimer = null;
    this.tickInterval = null;
    this.hintTimer = null;
    this.hintShown = false;
  }

  stop() {
    this.listening = false;
    this._clearTimers();
    if (this.recognition) {
      this.recognition.onend = null;
      try { this.recognition.stop(); } catch { /* noop */ }
    }
    this.recognition = null;
  }
}

export function speakText(
  text: string,
  audioUrl: string | undefined,
  onAmplitude: (level: number) => void,
  onEnd: () => void
) {
  window.speechSynthesis?.cancel();
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    onAmplitude(0);
    onEnd();
  };

  if (audioUrl) {
    const audio = new Audio(audioUrl);
    // audioUrl points at the BACKEND origin (resolveAudioUrl in lib/api.ts
    // builds an absolute http://localhost:8000/... URL), which is a
    // different origin than this page (localhost:3000). Routing a
    // cross-origin <audio> element through the Web Audio API via
    // createMediaElementSource -- which this function does, to both drive
    // the avatar's lip-sync amplitude and mix the voice into the recording
    // -- "taints" the resulting node UNLESS crossOrigin is set on the
    // element and the server sends back CORS headers for it (the backend
    // already does, via CORSMiddleware). A tainted node still reports as
    // "playing" and fires onplay/onended normally, but every sample the
    // Web Audio graph reads from it is silently zeroed out for security --
    // so ctx.destination produced no sound and the amplitude analyser read
    // a flat 0 the entire time, which is exactly "no interviewer voice" AND
    // "no lip-sync (just blinking)" at once, and it kept happening no
    // matter how the autoplay-gesture unlock above was fixed, since that
    // only controls whether play() is *allowed*, not whether the graph is
    // tainted. Must be set before .play() is ever called on this element.
    audio.crossOrigin = "anonymous";
    const shared = ensureCaptureDestination();
    const ctx = shared.ctx;
    let raf = 0;
    audio.onplay = () => {
      try {
        const source = ctx.createMediaElementSource(audio);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        analyser.connect(ctx.destination);
        analyser.connect(shared.dest);
        const values = new Uint8Array(analyser.frequencyBinCount);
        const measure = () => {
          analyser.getByteFrequencyData(values);
          const energy = values.reduce((a, b) => a + b, 0) / values.length;
          const n = values.length;
          const band = (a:number,b:number) => values.slice(a,b).reduce((x,y)=>x+y,0)/Math.max(1,b-a)/255;
          const low=band(0,Math.max(2,Math.floor(n*.12))), mid=band(Math.floor(n*.12),Math.floor(n*.42)), high=band(Math.floor(n*.42),n);
          const amp=Math.min(1, energy / 80);
          onAmplitude(amp);
          window.dispatchEvent(new CustomEvent("interviewer-audio-frame",{detail:{amplitude:amp,low,mid,high}}));
          raf = requestAnimationFrame(measure);
        };
        measure();
      } catch {
        onAmplitude(0.45);
      }
    };
    audio.onended = () => { cancelAnimationFrame(raf); window.dispatchEvent(new CustomEvent("interviewer-audio-frame",{detail:{amplitude:0,low:0,mid:0,high:0}})); finish(); };
    audio.onerror = () => { cancelAnimationFrame(raf); speakWithBrowser(text, onAmplitude, finish); };
    // Resume the shared AudioContext BEFORE starting playback, not inside
    // onplay. Once the first question routes audio through this context, the
    // browser can auto-suspend it again during the listening/silence gap
    // before the next question; resuming only after play() had already fired
    // races real playback against an async resume, so the very first chunk of
    // audio -- sometimes the whole short utterance -- was getting swallowed.
    // That's what made the interviewer's voice go silent starting on the
    // second question.
    (ctx.state === "suspended" ? ctx.resume().catch(() => {}) : Promise.resolve()).finally(() => {
      audio.play().catch(() => speakWithBrowser(text, onAmplitude, finish));
    });
    return;
  }
  speakWithBrowser(text, onAmplitude, finish);
}

/**
 * Plays a short backchannel cue ("good, keep going", "let's stay on topic")
 * WITHOUT touching anything the main interviewer-speech pipeline owns: it
 * never drives onAmplitude/the avatar-state amplitude prop (the avatar stays
 * in its normal listening pose while a cue plays -- this is a quiet aside,
 * not the interviewer taking the floor), never sets aiSpeakingRef, and never
 * stops/restarts the candidate's SpeechRecognition session. It's still
 * routed through the same shared capture destination as the main
 * interviewer voice so it gets mixed into the recruiter-facing recording --
 * an HR reviewer replaying the interview should be able to hear the
 * encouragement/refocus cues too, not just silence where they happened.
 *
 * Played at a reduced gain relative to the main interviewer voice so it
 * reads as an aside rather than a new full-volume utterance, and it is
 * played to the room speakers (not headphone-isolated), so it can acoustically
 * bleed back into the candidate's open mic -- the mic's own echoCancellation
 * constraint (see startAnswerProfile/startRecording) is what suppresses that
 * in practice, the same protection already relied on for the interviewer's
 * main voice.
 */
export function playCue(audioUrl: string, gain = 0.68, onAmplitude?: (level: number) => void): Promise<void> {
  return new Promise((resolve) => {
    let settled = false;
    let raf = 0;
    const finish = () => {
      if (settled) return;
      settled = true;
      cancelAnimationFrame(raf);
      onAmplitude?.(0);
      window.dispatchEvent(new CustomEvent("interviewer-audio-frame", { detail: { amplitude: 0, low: 0, mid: 0, high: 0 } }));
      resolve();
    };
    try {
      const audio = new Audio(audioUrl);
      // Same cross-origin taint issue as speakText above -- without this,
      // the cue "plays" (onplay/onended still fire) but is silent both to
      // the candidate and in the recording. Must be set before .play().
      audio.crossOrigin = "anonymous";
      const shared = ensureCaptureDestination();
      const ctx = shared.ctx;
      audio.onended = finish;
      audio.onerror = finish;
      audio.onplay = () => {
        try {
          const source = ctx.createMediaElementSource(audio);
          const gainNode = ctx.createGain();
          gainNode.gain.value = gain;
          source.connect(gainNode);
          gainNode.connect(ctx.destination);
          gainNode.connect(shared.dest);
          // Drive the avatar's lip-sync for this cue too -- previously a cue
          // never touched onAmplitude/the audio-frame event at all, so the
          // avatar's mouth stayed shut while a real spoken line played (the
          // avatar-runtime.html gating that made this a no-op regardless has
          // also been fixed; this is the other half, actually feeding it a
          // signal).
          if (onAmplitude) {
            const analyser = ctx.createAnalyser();
            analyser.fftSize = 256;
            source.connect(analyser);
            const values = new Uint8Array(analyser.frequencyBinCount);
            const measure = () => {
              analyser.getByteFrequencyData(values);
              const energy = values.reduce((a, b) => a + b, 0) / values.length;
              const amp = Math.min(1, energy / 80);
              onAmplitude(amp);
              window.dispatchEvent(new CustomEvent("interviewer-audio-frame", { detail: { amplitude: amp, low: amp * 0.4, mid: amp * 0.5, high: amp * 0.3 } }));
              raf = requestAnimationFrame(measure);
            };
            measure();
          }
        } catch {
          /* routing into the shared graph failed -- the element still plays
             through its own default output, so the candidate still hears it,
             it just won't be mixed into the recording or lip-synced this
             one time. */
        }
      };
      (ctx.state === "suspended" ? ctx.resume().catch(() => {}) : Promise.resolve()).finally(() => {
        audio.play().catch(finish);
      });
      // A cue must never be able to hang whatever awaits this promise.
      setTimeout(finish, 6000);
    } catch {
      finish();
    }
  });
}

/**
 * Browser-speechSynthesis fallback for a cue when no server-side TTS audio
 * is available for it (see playCue). Still not present in the recorded mix
 * -- speechSynthesis output can't be routed into a MediaStreamDestination in
 * any browser -- but it now drives the avatar's lip-sync via the same
 * onboundary approximation speakWithBrowser uses below, so the avatar's
 * mouth moves for this fallback path too instead of only for pre-synthesized
 * cue audio. Kept quiet (lower volume, slightly faster) so it still reads as
 * a brief aside rather than a full utterance.
 */
export function speakCueWithBrowser(text: string) {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.volume = 0.75;
    utterance.rate = 1.05;
    let boundaryTimer: ReturnType<typeof setTimeout> | null = null;
    const frame = (amplitude: number) => window.dispatchEvent(new CustomEvent("interviewer-audio-frame", { detail: { amplitude, low: amplitude * 0.35, mid: amplitude * 0.5, high: amplitude * 0.25 } }));
    utterance.onboundary = (event: any) => {
      if (event.name === "word" || event.charLength > 0) {
        frame(0.5);
        if (boundaryTimer) clearTimeout(boundaryTimer);
        boundaryTimer = setTimeout(() => frame(0.03), 105);
      }
    };
    utterance.onend = () => { if (boundaryTimer) clearTimeout(boundaryTimer); frame(0); };
    utterance.onerror = () => { if (boundaryTimer) clearTimeout(boundaryTimer); frame(0); };
    window.speechSynthesis.speak(utterance);
  } catch {
    /* best-effort only */
  }
}

function speakWithBrowser(text: string, onAmplitude: (level: number) => void, onEnd: () => void) {
  if (!("speechSynthesis" in window)) { onEnd(); return; }
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.rate = 0.92;
  utterance.pitch = 1;
  const voices = window.speechSynthesis.getVoices();
  const preferred = voices.find((v) => /en-IN|en-GB|en-US/.test(v.lang) && /daniel|alex|aaron|fred|david|mark|male/i.test(v.name))
    || voices.find((v) => /en-IN|en-GB|en-US/.test(v.lang));
  if (preferred) utterance.voice = preferred;
  let boundaryTimer: ReturnType<typeof setTimeout> | null = null;
  utterance.onboundary = (event: any) => {
    if (event.name === "word" || event.charLength > 0) {
      onAmplitude(0.65);
      window.dispatchEvent(new CustomEvent("interviewer-audio-frame",{detail:{amplitude:.65,low:.35,mid:.5,high:.25}}));
      if (boundaryTimer) clearTimeout(boundaryTimer);
      boundaryTimer = setTimeout(() => { onAmplitude(0.04); window.dispatchEvent(new CustomEvent("interviewer-audio-frame",{detail:{amplitude:.04,low:0,mid:0,high:0}})); }, 105);
    }
  };
  utterance.onstart = () => onAmplitude(0.2);
  utterance.onend = () => { if (boundaryTimer) clearTimeout(boundaryTimer); onAmplitude(0); window.dispatchEvent(new CustomEvent("interviewer-audio-frame",{detail:{amplitude:0,low:0,mid:0,high:0}})); onEnd(); };
  utterance.onerror = () => { if (boundaryTimer) clearTimeout(boundaryTimer); onEnd(); };
  window.speechSynthesis.speak(utterance);
}
