from __future__ import annotations
import io, wave
import numpy as np


def read_wav_bytes(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data), 'rb') as wf:
        channels = wf.getnchannels(); width = wf.getsampwidth(); rate = wf.getframerate(); frames = wf.readframes(wf.getnframes())
    if width != 2:
        raise ValueError('Only 16-bit PCM WAV is supported by the built-in decoder.')
    x = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return x, rate


def resample_linear(x: np.ndarray, source_rate: int, target_rate: int = 16000) -> np.ndarray:
    if source_rate == target_rate or len(x) == 0:
        return x.astype(np.float32)
    duration = len(x) / source_rate
    old_t = np.linspace(0, duration, len(x), endpoint=False)
    new_t = np.linspace(0, duration, int(duration * target_rate), endpoint=False)
    return np.interp(new_t, old_t, x).astype(np.float32)


def basic_embedding(x: np.ndarray, sr: int) -> np.ndarray:
    x = resample_linear(x, sr, 16000)
    if len(x) < 1600:
        raise ValueError('Audio is too short for verification.')
    frame = 400; hop = 160
    feats = []
    for start in range(0, max(1, len(x)-frame), hop):
        chunk = x[start:start+frame]
        if len(chunk) < frame: break
        spec = np.abs(np.fft.rfft(chunk * np.hanning(frame))) + 1e-8
        freqs = np.fft.rfftfreq(frame, 1/16000)
        energy = float(np.sqrt(np.mean(chunk**2)))
        centroid = float((spec * freqs).sum() / spec.sum())
        flatness = float(np.exp(np.mean(np.log(spec))) / np.mean(spec))
        zcr = float(np.mean(np.abs(np.diff(np.signbit(chunk)))))
        feats.append([energy, centroid/8000, flatness, zcr])
    arr = np.asarray(feats, dtype=np.float32)
    emb = np.concatenate([arr.mean(0), arr.std(0), np.percentile(arr, [10,50,90], axis=0).reshape(-1)])
    norm = np.linalg.norm(emb) or 1.0
    return emb / norm


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = (np.linalg.norm(a) * np.linalg.norm(b)) or 1.0
    return float(np.dot(a,b)/denom)
