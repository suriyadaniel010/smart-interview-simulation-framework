// Behavioral smoke test for lib/conversationalCues.ts.
//
// This project has no Jest/Vitest setup (a documented, pre-existing gap --
// see PRODUCTION_READINESS.md), so `tsc --noEmit`/`next build` only prove
// this file type-checks, never that PauseDetector, estimateNervousness, and
// decideCue actually decide the right thing. This script compiles the real
// source with the TypeScript compiler to plain CommonJS in a scratch
// directory and exercises the compiled module with plain Node `assert`
// calls, so the decision logic itself -- not just its types -- is verified.
//
// Run from frontend/: npm run test:cues
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { execFileSync } = require("child_process");

const outDir = fs.mkdtempSync(path.join(os.tmpdir(), "cue-smoke-"));
execFileSync(
  process.platform === "win32" ? "npx.cmd" : "npx",
  ["tsc", path.join(__dirname, "..", "lib", "conversationalCues.ts"), "--outDir", outDir, "--module", "commonjs", "--target", "es2019", "--esModuleInterop"],
  { stdio: "inherit" }
);

const { PauseDetector, estimateNervousness, decideCue, countFillerWords } = require(path.join(outDir, "conversationalCues.js"));

// --- countFillerWords ---
assert.strictEqual(countFillerWords("um so I think it is like a decision tree"), 2, "should count 'um' and 'like' but not 'think' or 'decision'");
assert.strictEqual(countFillerWords("A clean, confident answer with no hedging"), 0);

// --- PauseDetector ---
{
  const pd = new PauseDetector(700);
  let t = 1000;
  assert.strictEqual(pd.update("Supervised", t), false, "brand new text is not yet a pause");
  t += 100;
  assert.strictEqual(pd.update("Supervised learning", t), false, "text still growing is not a pause");
  t += 100;
  assert.strictEqual(pd.update("Supervised learning", t + 300), false, "under quietMs is not yet a pause");
  assert.strictEqual(pd.update("Supervised learning", t + 750), true, "past quietMs with unchanged text fires exactly once");
  assert.strictEqual(pd.update("Supervised learning", t + 1200), false, "must not re-fire for the same unchanged text");
  assert.strictEqual(pd.update("Supervised learning is", t + 1300), false, "text growing again resets the pause clock");
}
{
  const pd = new PauseDetector(500);
  assert.strictEqual(pd.update("", 0), false, "empty text never fires a pause");
}

// --- estimateNervousness ---
{
  assert.strictEqual(estimateNervousness([[1, 2], [3, 4]], "some words here", 3), 0, "too few frames -> no guess, exactly 0");
}
{
  const steadyFrames = Array.from({ length: 20 }, () => [50, 50, 50, 50]);
  const jitteryFrames = Array.from({ length: 20 }, (_, i) => (i % 2 === 0 ? [5, 5, 5, 5] : [95, 95, 95, 95]));
  const calmTranscript = "The model generalizes well because it was regularized properly during training";
  const nervousTranscript = "um uh so like it is uh basically um sort of a model I think um";
  const steadyScore = estimateNervousness(steadyFrames, calmTranscript, 6);
  const jitteryScore = estimateNervousness(jitteryFrames, nervousTranscript, 6);
  assert.ok(steadyScore < jitteryScore, `steady (${steadyScore}) should score lower than jittery+filler-heavy (${jitteryScore})`);
  assert.ok(steadyScore >= 0 && steadyScore <= 1 && jitteryScore >= 0 && jitteryScore <= 1, "score must stay within [0,1]");
}

// --- decideCue ---
{
  const base = { words: 20, nervousness: 0, elapsedSeconds: 6, firedKinds: new Set() };
  assert.strictEqual(decideCue({ ...base, words: 3, elapsedSeconds: 1 }), null, "too early / too few words -> no cue");
  assert.strictEqual(decideCue({ ...base, topicalOverlap: 0 }), "refocus", "zero overlap on a substantial answer -> refocus");
  assert.strictEqual(decideCue({ ...base, topicalOverlap: 0, firedKinds: new Set(["refocus"]) }), null, "refocus must not repeat within the same answer");
  assert.strictEqual(decideCue({ ...base, nervousness: 0.8, topicalOverlap: 0.5 }), "encourage", "high nervousness takes priority over a plain positive backchannel");
  assert.strictEqual(decideCue({ ...base, correctness: "correct", topicalOverlap: 0.5 }), "good", "on-topic and correct with no other trigger -> good");
  assert.strictEqual(decideCue({ ...base, correctness: "incorrect", topicalOverlap: 0.1 }), null, "low overlap, not correct, not nervous, not zero-overlap -> no cue");
}

console.log("All conversationalCues.ts behavioral assertions passed.");
fs.rmSync(outDir, { recursive: true, force: true });
