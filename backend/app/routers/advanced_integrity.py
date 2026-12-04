from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
import httpx
from app.security import get_current_user
from app.config import settings
from app import models
router=APIRouter(prefix='/api/advanced-integrity',tags=['Advanced Integrity'])
BASE=settings.INTEGRITY_ENGINE_URL.rstrip('/')

@router.get('/health')
def health(user:models.User=Depends(get_current_user)):
    try: return httpx.get(f'{BASE}/health',timeout=10).json()
    except Exception as exc: raise HTTPException(503,f'Integrity engine unavailable: {exc}')

@router.post('/speaker-verify')
async def speaker_verify(reference:UploadFile=File(...),candidate:UploadFile=File(...),user:models.User=Depends(get_current_user)):
    files={'reference':(reference.filename,await reference.read(),reference.content_type),'candidate':(candidate.filename,await candidate.read(),candidate.content_type)}
    async with httpx.AsyncClient(timeout=120) as client:
        r=await client.post(f'{BASE}/speaker/verify',files=files); r.raise_for_status(); return r.json()
