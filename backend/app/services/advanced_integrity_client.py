import os, httpx
BASE=os.getenv('INTEGRITY_ENGINE_URL','http://integrity-engine:8100').rstrip('/')

def health():
    with httpx.Client(timeout=10) as client: return client.get(f'{BASE}/health').json()

def fuse(payload:dict):
    with httpx.Client(timeout=20) as client:
        response=client.post(f'{BASE}/integrity/fuse',json=payload); response.raise_for_status(); return response.json()
