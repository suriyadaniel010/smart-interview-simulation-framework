from __future__ import annotations
import os
import numpy as np
from app.audio import read_wav_bytes, resample_linear
from app.config import settings

class AntiSpoofAnalyzer:
    def __init__(self):
        self.backend='signal-risk-fallback'; self.model=None
        path=settings.ANTISPOOF_MODEL_PATH
        if os.path.exists(path):
            try:
                import torch
                self.model=torch.jit.load(path, map_location='cpu').eval(); self.backend='torchscript-aasist-compatible'
            except Exception: self.model=None

    def analyze(self, wav: bytes) -> dict:
        x,sr=read_wav_bytes(wav); x=resample_linear(x,sr,16000)
        if self.model is not None:
            import torch
            with torch.no_grad():
                out=self.model(torch.from_numpy(x).float().unsqueeze(0))
                p=float(torch.softmax(out,dim=-1)[0,-1].cpu())
            return {'spoof_probability':round(p,4),'bona_fide_probability':round(1-p,4),'backend':self.backend,'high_risk':p>=settings.SPOOF_THRESHOLD}
        if len(x)<1600: return {'spoof_probability':1.0,'bona_fide_probability':0.0,'backend':self.backend,'high_risk':True,'warning':'audio_too_short'}
        spec=np.abs(np.fft.rfft(x*np.hanning(len(x))))+1e-9
        flat=float(np.exp(np.mean(np.log(spec)))/np.mean(spec)); clipping=float(np.mean(np.abs(x)>0.98)); silence=float(np.mean(np.abs(x)<0.008))
        dif=np.diff(x); smooth=float(np.mean(np.abs(dif)))
        risk=np.clip(0.30*flat + 0.35*min(1,clipping*20) + 0.20*max(0,silence-0.55)/0.45 + 0.15*(1-min(1,smooth/0.08)),0,1)
        return {'spoof_probability':round(float(risk),4),'bona_fide_probability':round(float(1-risk),4),'backend':self.backend,'high_risk':risk>=settings.SPOOF_THRESHOLD,'signals':{'spectral_flatness':round(flat,4),'clipping_ratio':round(clipping,4),'silence_ratio':round(silence,4)}}
