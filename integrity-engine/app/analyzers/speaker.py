from __future__ import annotations
import os
import numpy as np
from app.audio import read_wav_bytes, basic_embedding, cosine
from app.config import settings

class SpeakerVerifier:
    def __init__(self):
        self.backend = 'fallback'
        self.encoder = None
        try:
            from speechbrain.inference.speaker import EncoderClassifier
            import torch
            device = 'cuda' if settings.DEVICE in {'auto','cuda'} and torch.cuda.is_available() else 'cpu'
            self.encoder = EncoderClassifier.from_hparams(source=settings.SPEECHBRAIN_MODEL, savedir=os.path.join(settings.MODEL_CACHE,'speechbrain'), run_opts={'device':device})
            self.backend = f'speechbrain-ecapa-{device}'
        except Exception:
            self.encoder = None

    def embedding(self, wav: bytes) -> np.ndarray:
        x, sr = read_wav_bytes(wav)
        if self.encoder is None:
            return basic_embedding(x, sr)
        import torch, torchaudio
        wave = torch.from_numpy(x).float().unsqueeze(0)
        if sr != 16000:
            wave = torchaudio.functional.resample(wave, sr, 16000)
        with torch.no_grad():
            e = self.encoder.encode_batch(wave).squeeze().detach().cpu().numpy().astype(np.float32)
        return e / (np.linalg.norm(e) or 1.0)

    # ------------------------------------------------------------------
    # "Is more than one person talking in this answer?"
    #
    # The answer audio is cut into short overlapping windows; each window gets
    # its own ECAPA speaker embedding and is compared with the enrolled
    # candidate (or, if there is no enrollment, with the average voice of the
    # whole answer). If several voiced windows clearly belong to somebody
    # else, a second voice was present. This needs no Hugging Face token and no
    # pyannote model -- only the SpeechBrain model the engine already loads.
    # It is only trusted when the real ECAPA model is loaded (the fallback FFT
    # "embedding" cannot separate speakers), otherwise it reports reliable=False.
    # ------------------------------------------------------------------
    def multi_speaker(self, candidate: bytes, reference: bytes | None = None,
                      window_s: float = 2.0, hop_s: float = 1.0,
                      other_cosine: float = 0.22, min_other_windows: int = 2) -> dict:
        if self.encoder is None:
            return {'speaker_count': 1, 'reliable': False, 'reason': 'speaker model not loaded', 'backend': self.backend}
        import torch, torchaudio
        x, sr = read_wav_bytes(candidate)
        wave = torch.from_numpy(x).float()
        if sr != 16000:
            wave = torchaudio.functional.resample(wave.unsqueeze(0), sr, 16000).squeeze(0)
        return self._windowed_speaker_count(
            wave.numpy(), 16000,
            lambda batch: self._embed_batch(batch),
            self.embedding(reference) if reference else None,
            window_s, hop_s, other_cosine, min_other_windows,
        )

    def _embed_batch(self, windows: np.ndarray) -> np.ndarray:
        import torch
        with torch.no_grad():
            e = self.encoder.encode_batch(torch.from_numpy(windows).float()).squeeze(1).detach().cpu().numpy().astype(np.float32)
        return e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-8)

    @staticmethod
    def _windowed_speaker_count(x: np.ndarray, sr: int, embed_batch, reference_emb,
                                window_s: float, hop_s: float, other_cosine: float, min_other_windows: int) -> dict:
        win, hop = int(window_s * sr), int(hop_s * sr)
        wins, starts = [], []
        for st in range(0, max(1, len(x) - win + 1), hop):
            chunk = x[st:st + win]
            if len(chunk) < win:
                break
            if float(np.sqrt(np.mean(chunk ** 2))) < 0.01:  # silence / room noise: not a voice
                continue
            wins.append(chunk); starts.append(st / sr)
        if len(wins) < 3:
            return {'speaker_count': 1, 'reliable': False, 'reason': 'not enough speech to compare', 'voiced_windows': len(wins)}
        embs = embed_batch(np.stack(wins))
        if reference_emb is not None:
            ref = reference_emb / (np.linalg.norm(reference_emb) or 1.0)
        else:
            # no enrolled voice: use the most "typical" window (the one most similar to
            # all the others) as the main speaker, not the mean (which a second voice drags)
            medoid = int(np.argmax((embs @ embs.T).mean(axis=1)))
            ref = embs[medoid]
        sims = embs @ ref
        other = [i for i, v in enumerate(sims) if v < other_cosine]
        flagged = len(other) >= min_other_windows
        return {
            'speaker_count': 2 if flagged else 1,
            'reliable': True,
            'voiced_windows': len(wins),
            'other_voice_windows': len(other),
            'other_voice_seconds': [round(starts[i], 1) for i in other][:10],
            'min_similarity': round(float(sims.min()), 3),
            'compared_with': 'enrolled voice' if reference_emb is not None else 'main voice in the answer',
        }

    def verify(self, reference: bytes, candidate: bytes) -> dict:
        a, b = self.embedding(reference), self.embedding(candidate)
        score = max(-1.0, min(1.0, cosine(a,b)))
        normalized = (score + 1) / 2
        return {'speaker_similarity': round(normalized,4), 'match': normalized >= settings.SPEAKER_THRESHOLD, 'threshold': settings.SPEAKER_THRESHOLD, 'backend': self.backend}
