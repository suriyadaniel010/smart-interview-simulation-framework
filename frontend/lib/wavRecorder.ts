// Minimal raw-PCM WAV recorder.
//
// Why this exists instead of MediaRecorder: the browser's MediaRecorder
// produces compressed webm/opus by default, but the integrity-engine's audio
// decoder (integrity-engine/app/audio.py: read_wav_bytes) only understands
// 16-bit PCM WAV -- it's a small, dependency-free decoder built on Python's
// standard `wave` module, not a general codec. Recording real (uncompressed)
// PCM here, once, is simpler and more robust than adding a server-side
// transcode step (ffmpeg/pydub) just to unwrap opus.
//
// Uses ScriptProcessorNode rather than an AudioWorklet: it's deprecated but
// still universally supported, and it keeps this to one plain file with no
// extra worklet module to load/build -- a reasonable tradeoff for short
// (a few seconds) voice-identity clips, not a general-purpose recorder.

export class PcmWavRecorder {
  private ctx: AudioContext;
  private source: MediaStreamAudioSourceNode;
  private processor: ScriptProcessorNode;
  private chunks: Float32Array[] = [];
  private sampleRate: number;
  private stopped = false;

  constructor(stream: MediaStream, ctx: AudioContext) {
    this.ctx = ctx;
    this.sampleRate = ctx.sampleRate;
    this.source = ctx.createMediaStreamSource(stream);
    this.processor = ctx.createScriptProcessor(4096, 1, 1);
    this.processor.onaudioprocess = (event) => {
      if (this.stopped) return;
      const input = event.inputBuffer.getChannelData(0);
      this.chunks.push(new Float32Array(input));
    };
    // The processor node must be connected to a destination for
    // onaudioprocess to fire in every browser; route through a silent gain
    // node so nothing is actually audible.
    const silent = ctx.createGain();
    silent.gain.value = 0;
    this.source.connect(this.processor);
    this.processor.connect(silent);
    silent.connect(ctx.destination);
  }

  /** Stop capturing and return the recorded audio as a 16-bit PCM WAV Blob. */
  stop(): Blob {
    this.stopped = true;
    try {
      this.processor.disconnect();
      this.source.disconnect();
    } catch {
      /* already disconnected */
    }
    const length = this.chunks.reduce((sum, c) => sum + c.length, 0);
    const pcm = new Float32Array(length);
    let offset = 0;
    for (const chunk of this.chunks) {
      pcm.set(chunk, offset);
      offset += chunk.length;
    }
    return encodeWav(pcm, this.sampleRate);
  }
}

function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  const writeString = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };

  writeString(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeString(36, "data");
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i++, offset += 2) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
  }

  return new Blob([buffer], { type: "audio/wav" });
}
