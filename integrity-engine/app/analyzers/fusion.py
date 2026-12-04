
def fuse(payload:dict)->dict:
    sim=float(payload.get('speaker_similarity',1)); spoof=float(payload.get('spoof_probability',0)); lip=float(payload.get('sync_confidence',1)); speakers=int(payload.get('speaker_count',1)); face=float(payload.get('face_match',1)); liveness=float(payload.get('liveness_confidence',1)); tab=float(payload.get('tab_risk',0))
    risk=(1-sim)*28 + spoof*25 + (1-lip)*20 + (1-face)*10 + (1-liveness)*8 + min(1,max(0,speakers-1))*6 + tab*3
    risk=round(max(0,min(100,risk)),2)
    if risk>=80: action='terminate_after_reverification'
    elif risk>=60: action='live_reverification'
    elif risk>=35: action='warn_and_log'
    else: action='continue'
    return {'integrity_risk':risk,'integrity_score':round(100-risk,2),'action':action,'evidence':{'speaker_similarity':sim,'spoof_probability':spoof,'sync_confidence':lip,'speaker_count':speakers,'face_match':face,'liveness_confidence':liveness,'tab_risk':tab}}
