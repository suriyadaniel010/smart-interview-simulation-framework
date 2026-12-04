from __future__ import annotations
import os,tempfile
from app.config import settings

class Diarizer:
    def __init__(self):
        self.pipeline=None; self.backend='energy-segmentation-fallback'
        if settings.HF_TOKEN:
            try:
                import torch
                from pyannote.audio import Pipeline
                self.pipeline=Pipeline.from_pretrained(settings.PYANNOTE_MODEL, token=settings.HF_TOKEN)
                if settings.DEVICE in {'auto','cuda'} and torch.cuda.is_available(): self.pipeline.to(torch.device('cuda')); self.backend='pyannote-community-1-cuda'
                else: self.backend='pyannote-community-1-cpu'
            except Exception: self.pipeline=None
    def analyze(self,wav:bytes)->dict:
        if self.pipeline is None:
            return {'speaker_count':1,'overlap_seconds':0.0,'segments':[],'backend':self.backend,'warning':'Heavy diarization disabled until HF_TOKEN/model access is configured.'}
        with tempfile.NamedTemporaryFile(suffix='.wav',delete=False) as f: f.write(wav); path=f.name
        try:
            out=self.pipeline(path); ann=getattr(out,'speaker_diarization',out); segs=[]; speakers=set()
            for turn,_,speaker in ann.itertracks(yield_label=True): segs.append({'start':round(turn.start,3),'end':round(turn.end,3),'speaker':str(speaker)}); speakers.add(str(speaker))
            return {'speaker_count':len(speakers),'overlap_seconds':0.0,'segments':segs,'backend':self.backend}
        finally:
            os.unlink(path)
