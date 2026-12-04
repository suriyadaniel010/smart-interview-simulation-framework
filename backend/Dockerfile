FROM python:3.11-slim

WORKDIR /app

# ffmpeg is required to remux uploaded interview recordings so they have a
# proper duration/seek index (see _remux_recording_for_seeking in
# app/routers/platform.py) -- without it, HR's replay page can download and
# play a recording but can't reliably jump to a specific timestamp in it.
# espeak-ng stays installed as an emergency fallback voice only (see
# app/services/speech_service.py) -- it is no longer the interviewer's
# actual voice.
# (Tried routing the interviewer through the mbrola engine here for a more
# distinct voice -- reverted. mbrola/mbrola-us2 live in Debian's contrib/
# non-free component, not enabled by default on this base image, and are
# not reliably available for every architecture either -- it failed to
# install entirely on a real arm64 build. Then tried an espeak-ng *variant*
# preset plus an EQ/compressor cleanup pass -- also reverted. Both of those
# were still fundamentally the same 1980s-style formant synthesizer under
# the hood, so no amount of EQ tuning on top could make it sound like a
# real, clearly-articulated voice -- it was tuning the wrong layer. The
# actual fix is a different *kind* of voice engine: Piper is a small neural
# text-to-speech model (CPU-only, no GPU or paid API needed) that produces
# genuinely natural, clearly-articulated speech instead of a synthesized
# buzz. It is pip-installed below via requirements.txt; this downloads its
# one voice model file at build time so every container already has it
# on disk and never needs internet access at interview time.)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    espeak-ng \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Piper voice model (en_US, "lessac", medium quality -- a clear, natural
# adult male voice, ~60MB). Fetched from Piper's own GitHub release rather
# than pip, since the model itself isn't a Python package. The download is
# wrapped so a network hiccup during `docker build` degrades gracefully
# instead of failing the whole build: if it can't fetch the model this time,
# synthesize_speech() automatically falls back to espeak-ng until a later
# rebuild succeeds in reaching it.
RUN mkdir -p /opt/piper-voices \
    && (curl -fL --retry 3 --retry-delay 2 -o /tmp/piper-voice.tar.gz \
          https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-lessac-medium.tar.gz \
        && python3 -c "import tarfile; tarfile.open('/tmp/piper-voice.tar.gz').extractall('/opt/piper-voices')" \
        && echo "Piper voice model installed." \
        || echo "WARNING: could not fetch the Piper voice model at build time -- interviewer will use the espeak-ng fallback voice until a rebuild can reach it.") \
    && rm -f /tmp/piper-voice.tar.gz

COPY . .

RUN mkdir -p storage/audio storage/reports storage/recordings
RUN chmod +x entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["./entrypoint.sh"]
