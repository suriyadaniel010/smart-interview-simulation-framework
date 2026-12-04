from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    DEVICE: str = 'auto'
    MODEL_CACHE: str = '/models'
    HF_TOKEN: str = ''
    SPEECHBRAIN_MODEL: str = 'speechbrain/spkrec-ecapa-voxceleb'
    PYANNOTE_MODEL: str = 'pyannote/speaker-diarization-community-1'
    ANTISPOOF_MODEL_PATH: str = '/models/antispoof/model.pt'
    SYNCNET_MODEL_PATH: str = '/models/syncnet/model.pt'
    FACE_MODEL_NAME: str = 'buffalo_l'
    SPEAKER_THRESHOLD: float = 0.70
    SPOOF_THRESHOLD: float = 0.65
    LIPSYNC_THRESHOLD: float = 0.45
    MAX_UPLOAD_MB: int = 200

settings = Settings()
