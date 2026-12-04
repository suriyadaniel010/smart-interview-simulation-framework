from __future__ import annotations
import os,tempfile
import numpy as np
from app.audio import read_wav_bytes,resample_linear
from app.config import settings

class LipSyncAnalyzer:
    def __init__(self): self.backend='opencv-audio-visual-correlation'
    def analyze(self, video:bytes, wav:bytes)->dict:
        try:
            import cv2
        except Exception as exc: raise RuntimeError('opencv-python-headless is required') from exc
        with tempfile.NamedTemporaryFile(suffix='.mp4',delete=False) as f: f.write(video); vp=f.name
        try:
            cap=cv2.VideoCapture(vp); fps=cap.get(cv2.CAP_PROP_FPS) or 25; values=[]; prev=None
            cascade=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
            while True:
                ok,frame=cap.read()
                if not ok: break
                gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY); faces=cascade.detectMultiScale(gray,1.2,4)
                if len(faces):
                    x,y,w,h=max(faces,key=lambda r:r[2]*r[3]); mouth=gray[y+int(.58*h):y+int(.95*h),x+int(.18*w):x+int(.82*w)]
                    mouth=cv2.resize(mouth,(96,48))
                    val=0.0 if prev is None else float(np.mean(cv2.absdiff(mouth,prev))/255.0); prev=mouth
                else: val=0.0
                values.append(val)
            cap.release()
            x,sr=read_wav_bytes(wav); x=resample_linear(x,sr,16000)
            hop=max(1,int(16000/fps)); energy=[float(np.sqrt(np.mean(x[i:i+hop]**2))) for i in range(0,len(x),hop) if len(x[i:i+hop])]
            n=min(len(values),len(energy))
            if n<10: return {'sync_confidence':0.0,'offset_frames':0,'backend':self.backend,'high_risk':True,'warning':'insufficient_frames'}
            a=np.asarray(values[:n]); b=np.asarray(energy[:n]); a=(a-a.mean())/(a.std()+1e-6); b=(b-b.mean())/(b.std()+1e-6)
            best=(-9,-1.0)
            for lag in range(-8,9):
                aa=a[max(0,lag):n+min(0,lag)]; bb=b[max(0,-lag):n-min(0,lag)]
                if len(aa)>5:
                    c=float(np.mean(aa*bb))
                    if c>best[1]: best=(lag,c)
            conf=float(np.clip((best[1]+1)/2,0,1))
            return {'sync_confidence':round(conf,4),'offset_frames':best[0],'offset_ms':round(best[0]*1000/fps,1),'backend':self.backend,'high_risk':conf<settings.LIPSYNC_THRESHOLD}
        finally: os.unlink(vp)
