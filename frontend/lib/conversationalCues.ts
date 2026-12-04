// Real-time conversational cues: backchannel acknowledgments ("good, keep
// going"), off-topic refocusing, and nervousness-aware encouragement.
//
// Honest scope note: this is NOT full audio barge-in (the bot's voice
// overlapping the candidate's live speech). Real conversational-AI systems
// deliberately don't do that either -- interrupting mid-sentence is exactly
// the failure mode "barge-in" research tries to suppress; the actual
// technique used by production voice agents is a *backchannel*, a short cue
// played into a natural pause the speaker leaves, which is what this
// implements. It also can't be literally simultaneous with the candidate's
// own voice for a more mundane reason: this is a browser demo without
// headphone-only audio routing, so anything played through the speakers
// while the mic is open can acoustically bleed back into the recognizer.
// Cues are therefore short, played only in a detected pause, and the
// interview's own SpeechRecognition session is never stopped or restarted
// for one.
//
// Everything here is a pure function operating on data the interview page
// already collects (interim transcript text, the acoustic frames captured
// for the voice-continuity profile) -- no network calls, so cue *decisions*
// are instant. The one network call in this feature (preview-answer) is
// what supplies "is this on-topic so far", debounced separately.

// "good" (a spoken "good, keep going" backchannel) was removed by request --
// it read as a hollow, repeated compliment. refocus/encourage stay: they
// carry real information rather than a generic pat on the back.
export type CueKind = "refocus" | "encourage";

const FILLER_WORDS = ["um", "uh", "erm", "like", "you know", "i mean", "sort of", "kind of", "actually", "basically"];

export function countFillerWords(text: string): number {
  const low = ` ${text.toLowerCase()} `;
  let count = 0;
  for (const filler of FILLER_WORDS) {
    const re = new RegExp(`[^a-z]${filler}[^a-z]`, "g");
    const matches = low.match(re);
    if (matches) count += matches.length;
  }
  return count;
}

/**
 * Rough 0-1 nervousness estimate from acoustic instability + filler-word
 * rate. This is deliberately a coarse, explainable heuristic (the same
 * spirit as the FFT voice-continuity check elsewhere in this project) --
 * not a clinical claim about the candidate's emotional state, and it is
 * never shown to the candidate as a number, only used to decide whether a
 * brief, gentle encouragement is warranted.
 *
 * frames: frequency-bin snapshots already being collected for the voice
 * profile (see startAnswerProfile in app/interview/page.tsx).
 */
export function estimateNervousness(frames: number[][], transcriptSoFar: string, elapsedSeconds: number): number {
  if (frames.length < 6) return 0;
  const energies = frames.map((f) => f.reduce((a, b) => a + b, 0) / f.length);
  let jitterSum = 0;
  for (let i = 1; i < energies.length; i++) jitterSum += Math.abs(energies[i] - energies[i - 1]);
  const meanEnergy = energies.reduce((a, b) => a + b, 0) / energies.length || 1;
  // Normalized frame-to-frame energy jitter -- a shaky, uneven voice swings
  // energy level abruptly; a steady, confident one doesn't.
  const jitterRatio = Math.min(1, jitterSum / energies.length / (meanEnergy || 1) / 0.6);

  const words = transcriptSoFar.trim().split(/\s+/).filter(Boolean);
  const fillerRate = words.length ? Math.min(1, countFillerWords(transcriptSoFar) / words.length / 0.25) : 0;

  // Speaking noticeably faster or slower than a calm conversational pace
  // (roughly 110-160 wpm) nudges the estimate up in either direction --
  // rushed and clipped, or halting and restarting, both read as nervous.
  const wpm = elapsedSeconds > 1 ? (words.length / elapsedSeconds) * 60 : 130;
  const paceDeviation = Math.min(1, Math.max(0, Math.abs(wpm - 135) - 25) / 90);

  const score = 0.5 * jitterRatio + 0.3 * fillerRate + 0.2 * paceDeviation;
  return Math.max(0, Math.min(1, score));
}

export interface CueDecisionInput {
  correctness?: string | null;
  topicalOverlap?: number;
  words: number;
  nervousness: number;
  elapsedSeconds: number;
  firedKinds: Set<CueKind>;
}

/**
 * Decide whether a cue should fire right now, and which one. Called only at
 * a detected natural pause (see PauseDetector below), never mid-word.
 * Throttled to at most one of each kind per answer via `firedKinds`, and
 * off-topic refocus takes priority over encouragement, which takes priority
 * over a purely positive backchannel -- catching a derailed answer early
 * matters more than a decorative "good, go on".
 */
export function decideCue(input: CueDecisionInput): CueKind | null {
  const { correctness, topicalOverlap, words, nervousness, elapsedSeconds, firedKinds } = input;
  // Give the candidate a few seconds to actually get going before judging
  // anything -- an early snippet is not enough signal for any of this.
  if (elapsedSeconds < 4 || words < 6) return null;

  if (!firedKinds.has("refocus") && topicalOverlap === 0 && words >= 15) {
    return "refocus";
  }
  if (!firedKinds.has("encourage") && nervousness >= 0.62) {
    return "encourage";
  }
  return null;
}

/**
 * Detects a natural pause in an ongoing turn from interim-transcript growth:
 * true once the interim text has stopped growing for `quietMs`, which is
 * exactly the gap a real listener waits before a backchannel, per
 * conversational-AI turn-taking research (short enough to feel responsive,
 * long enough that it's a real pause and not just recognizer lag).
 */
export class PauseDetector {
  private lastText = "";
  private lastChangeAt = 0;
  private firedForText = "";

  constructor(private quietMs: number = 700) {}

  /** Feed the latest interim transcript. Returns true at most once per pause. */
  update(text: string, now: number = Date.now()): boolean {
    if (text !== this.lastText) {
      this.lastText = text;
      this.lastChangeAt = now;
      return false;
    }
    if (text === this.firedForText) return false;
    if (text.trim().length === 0) return false;
    if (now - this.lastChangeAt >= this.quietMs) {
      this.firedForText = text;
      return true;
    }
    return false;
  }

  reset(): void {
    this.lastText = "";
    this.lastChangeAt = 0;
    this.firedForText = "";
  }
}
