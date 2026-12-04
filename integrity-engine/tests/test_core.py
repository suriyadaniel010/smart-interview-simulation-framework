import io,wave
import numpy as np
from app.audio import read_wav_bytes,basic_embedding,cosine
from app.analyzers.fusion import fuse
from app.conversation import TurnController
from app.media import build_compose_command

def wav(freq=220,seconds=2,sr=16000):
 t=np.arange(int(sr*seconds))/sr; x=(0.25*np.sin(2*np.pi*freq*t)*32767).astype(np.int16)
 b=io.BytesIO(); w=wave.open(b,'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(x.tobytes()); w.close(); return b.getvalue()

def test_audio_embedding_similarity():
 x,sr=read_wav_bytes(wav()); a=basic_embedding(x,sr); assert cosine(a,a)>0.999

def test_fusion_actions():
 assert fuse({'speaker_similarity':.95,'spoof_probability':.02,'sync_confidence':.9})['action']=='continue'
 assert fuse({'speaker_similarity':.1,'spoof_probability':.95,'sync_confidence':.1,'speaker_count':2,'face_match':.1,'liveness_confidence':.1,'tab_risk':1})['action']=='terminate_after_reverification'

def test_turn_barge_in():
 c=TurnController(); assert c.transition('interviewer_speaking')['accepted']; r=c.transition('candidate_speaking'); assert r['stop_tts']

def test_illegal_turn_rejected():
 c=TurnController(); assert not c.transition('evaluating')['accepted']

def test_ffmpeg_builder():
 cmd=build_compose_command('a.webm','b.webm','out.mp4'); assert cmd[0]=='ffmpeg' and any('hstack=inputs=2[v]' in part for part in cmd)
