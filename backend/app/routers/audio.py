import os
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import settings

router = APIRouter(prefix="/api/audio", tags=["audio"])


@router.get("/{filename}")
def get_audio(filename: str):
    # basic path traversal guard
    if "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    filepath = os.path.join(settings.AUDIO_STORAGE_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="Audio file not found")
    # speech_service.synthesize_speech (espeak-ng, -w flag) always writes a
    # WAV file, but this was unconditionally served back as "audio/mpeg" --
    # a real MP3 would have been fine, but a WAV file labeled as MP3 makes
    # some browsers' <audio> decoder refuse to play it at all (onerror
    # fires immediately), which silently killed the interviewer's TTS
    # playback (and, since the avatar's lip-sync is driven by the played
    # audio's measured amplitude, its lip-sync too) on some browsers even
    # though the file itself was perfectly valid.
    ext = os.path.splitext(filename)[1].lower()
    media_type = "audio/wav" if ext == ".wav" else "audio/mpeg"
    return FileResponse(filepath, media_type=media_type)
