from __future__ import annotations
import tempfile, os
from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
from app.analyzers.speaker import SpeakerVerifier
from app.analyzers.antispoof import AntiSpoofAnalyzer
from app.analyzers.diarization import Diarizer
from app.analyzers.lipsync import LipSyncAnalyzer
from app.analyzers.fusion import fuse
from app.conversation import TurnController
from app.media import compose

app=FastAPI(title='Advanced Interview Integrity Engine',version='2.0.0')
speaker=SpeakerVerifier(); antispoof=AntiSpoofAnalyzer(); diarizer=Diarizer(); lipsync=LipSyncAnalyzer(); turns={}

@app.get('/health')
def health(): return {'status':'healthy','speaker_backend':speaker.backend,'antispoof_backend':antispoof.backend,'diarization_backend':diarizer.backend,'lipsync_backend':lipsync.backend}

@app.post('/speaker/verify')
async def verify(reference:UploadFile=File(...),candidate:UploadFile=File(...)):
    return speaker.verify(await reference.read(),await candidate.read())

@app.post('/speaker/windows')
async def speaker_windows(candidate:UploadFile=File(...),reference:UploadFile|None=File(None)):
    ref=await reference.read() if reference else None
    return speaker.multi_speaker(await candidate.read(),ref)

@app.post('/antispoof/analyze')
async def spoof(audio:UploadFile=File(...)): return antispoof.analyze(await audio.read())

@app.post('/diarization/analyze')
async def diarization(audio:UploadFile=File(...)): return diarizer.analyze(await audio.read())

@app.post('/lipsync/analyze')
async def lip(video:UploadFile=File(...),audio:UploadFile=File(...)): return lipsync.analyze(await video.read(),await audio.read())

class FusionRequest(BaseModel):
    speaker_similarity:float=1; spoof_probability:float=0; sync_confidence:float=1; speaker_count:int=1; face_match:float=1; liveness_confidence:float=1; tab_risk:float=0
@app.post('/integrity/fuse')
def integrity(payload:FusionRequest): return fuse(payload.model_dump())

class TurnRequest(BaseModel): session_id:str; next_state:str
@app.post('/conversation/transition')
def transition(payload:TurnRequest):
    ctl=turns.setdefault(payload.session_id,TurnController()); return ctl.transition(payload.next_state)

@app.post('/media/compose')
async def media_compose(candidate:UploadFile=File(...),interviewer:UploadFile=File(...),subtitles:UploadFile|None=File(None)):
    td=tempfile.mkdtemp(); cp=os.path.join(td,'candidate.webm'); ip=os.path.join(td,'interviewer.webm'); op=os.path.join(td,'combined.mp4')
    open(cp,'wb').write(await candidate.read()); open(ip,'wb').write(await interviewer.read()); sp=None
    if subtitles: sp=os.path.join(td,'captions.srt'); open(sp,'wb').write(await subtitles.read())
    result=compose(cp,ip,op,sp)
    if not result['ok']: raise HTTPException(500,result)
    return {'ok':True,'output_path':op,'note':'Production integration should move the file into shared object storage.'}
