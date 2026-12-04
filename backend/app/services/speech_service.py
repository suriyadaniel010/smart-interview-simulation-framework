"""Local speech integration.
Uses Piper (a small local neural TTS engine, CPU-only, no paid API) to create
deterministic WAV files, with espeak-ng as an emergency fallback voice only.
The browser still owns STT because Chrome SpeechRecognition is more practical
for the local demo.
"""
import logging
import threading
from typing import Optional
import hashlib, os, subprocess
from app.config import settings

logger = logging.getLogger("mock_interview_system.speech")

# The audio cache key below used to hash only the question/answer TEXT, never
# the voice itself. That's fine as long as the voice never changes -- but
# storage/audio is a Docker volume that survives `docker compose down` /
# `up` (by design, so a restart doesn't lose in-progress data), so every
# line the interviewer has ever spoken before was already sitting there as
# a .wav file under the OLD voice. Changing the voice in code changes
# nothing a candidate can hear unless this version string also changes:
# synthesize_speech() would otherwise find the old cached file for that
# exact text and return it unchanged.
#
# v3 switched en-gb -> en-us (still plain espeak-ng, ~5% spectral-centroid
# shift, imperceptible). v5 switched to the "en-us+Gene2" espeak-ng variant
# (~21% shift, clearly different but still the same buzzy formant
# synthesizer). v6 tried cleaning that voice up with an EQ/compressor
# filter chain -- rejected: no amount of EQ on a formant synthesizer makes
# it sound like clear, natural speech, because the buzziness is coming from
# the synthesis method itself, not from a frequency-balance problem. v7
# replaces the engine entirely with Piper, a small neural TTS model that
# actually produces natural, clearly-articulated speech instead of a
# synthesized tone -- a difference in kind, not another EQ tweak.
_VOICE_VERSION = "v7-piper-lessac-medium"

# Piper voice model, downloaded into the image at build time (see
# backend/Dockerfile). "lessac" medium is a clear, natural adult voice.
_PIPER_MODEL_DIR = "/opt/piper-voices"
_PIPER_MODEL_PATH = os.path.join(_PIPER_MODEL_DIR, "en-us-lessac-medium.onnx")
_PIPER_CONFIG_PATH = os.path.join(_PIPER_MODEL_DIR, "en-us-lessac-medium.onnx.json")

# espeak-ng fallback, used only if the Piper model failed to download at
# build time (e.g. a blocked network during `docker build`) or fails to
# load for any other reason -- so a bad network on one rebuild degrades the
# voice instead of silently killing all interviewer audio.
_FALLBACK_VOICE = "en-us"
_ESPEAK_RATE = "150"
_ESPEAK_PITCH = "45"

_voice_lock = threading.Lock()
_voice = None            # loaded PiperVoice instance, or None
_voice_load_attempted = False


def _get_piper_voice():
    """Lazily load the Piper model once per process and reuse it.

    Loading the ~60MB onnx model takes ~1 second; synthesizing a single
    sentence from an already-loaded model takes well under a second. Doing
    the load once at first use (rather than once per request) is what
    keeps interview-time TTS fast.
    """
    global _voice, _voice_load_attempted
    if _voice is not None:
        return _voice
    with _voice_lock:
        if _voice is not None or _voice_load_attempted:
            return _voice
        _voice_load_attempted = True
        try:
            from piper.voice import PiperVoice
            if not (os.path.exists(_PIPER_MODEL_PATH) and os.path.exists(_PIPER_CONFIG_PATH)):
                logger.warning(
                    "Piper voice model not found at %s -- falling back to espeak-ng. "
                    "This usually means the model download failed during `docker build` "
                    "(see backend/Dockerfile); rebuilding with network access fixes it.",
                    _PIPER_MODEL_PATH,
                )
                return None
            _voice = PiperVoice.load(_PIPER_MODEL_PATH, _PIPER_CONFIG_PATH)
            logger.info("Piper voice model loaded from %s.", _PIPER_MODEL_PATH)
        except Exception:
            logger.exception("Failed to load Piper voice model; falling back to espeak-ng.")
            _voice = None
    return _voice


def transcribe_audio(file_path: str) -> str:
    raise RuntimeError("Server-side transcription is disabled. Use Chrome/Edge SpeechRecognition.")


def _synthesize_with_piper(text: str, out_path: str) -> bool:
    voice = _get_piper_voice()
    if voice is None:
        return False
    import wave
    try:
        with wave.open(out_path, "wb") as wav_file:
            voice.synthesize_wav(text, wav_file)
        return os.path.exists(out_path) and os.path.getsize(out_path) > 1000
    except Exception:
        logger.exception("Piper synthesis failed for a %d-char string; falling back to espeak-ng.", len(text))
        return False


def _synthesize_with_espeak(text: str, out_path: str) -> bool:
    try:
        subprocess.run(
            ['espeak-ng', '-v', _FALLBACK_VOICE, '-s', _ESPEAK_RATE, '-p', _ESPEAK_PITCH, '-w', out_path, text],
            check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return os.path.exists(out_path) and os.path.getsize(out_path) > 1000
    except Exception:
        logger.exception("espeak-ng fallback synthesis also failed for a %d-char string.", len(text))
        return False


def synthesize_speech(text: str) -> Optional[str]:
    if not text.strip():
        return None
    os.makedirs(settings.AUDIO_STORAGE_DIR, exist_ok=True)
    key = hashlib.sha256(f"{_VOICE_VERSION}:{text}".encode('utf-8')).hexdigest()[:20]
    filename = f"tts_{key}.wav"
    path = os.path.join(settings.AUDIO_STORAGE_DIR, filename)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return filename
    try:
        if _synthesize_with_piper(text, path):
            return filename
        if _synthesize_with_espeak(text, path):
            return filename
        logger.warning("All TTS engines failed for a %d-char string; falling back to text-only.", len(text))
        return None
    except Exception:
        # The interviewer avatar still has the text to display/lip-sync a
        # fallback to, so this must never break the interview -- but a
        # silent TTS failure used to be invisible server-side, indistinguishable
        # from "TTS isn't installed" versus "this one string broke it".
        logger.exception("TTS synthesis failed; falling back to text-only for a %d-char string.", len(text))
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        return None
