from __future__ import annotations

import logging
import httpx
from config import settings

logger = logging.getLogger(__name__)

# ── Tour narration script ──────────────────────────────────────────────────────
TOUR_SCRIPT = """
Welcome to THRESHOLD — a climate intelligence platform built on public ocean data to flag ecological tipping points early.

What you're seeing is the War Room: a live three-dimensional globe showing eight of the world's most critically stressed marine and coastal ecosystems. Each pulsing ring is a monitored region. The color spectrum tells the story — teal for stable, shifting through yellow and orange, to red for critical.

The glowing points on the ocean show the latest measured readings for each region: sea surface temperature, temperature anomaly and degree heating weeks from NOAA Coral Reef Watch, with Open-Meteo sea temperature where no reef station exists. Where a value is not measured, THRESHOLD shows no data instead of a guess.

In the top right corner, the Critical Anomaly badge shows the monitored region with the highest current score, and a projection of how many days remain before it reaches the threshold at its current trend.

Navigate to Triage to see the full priority queue. Every monitored region with data is ranked by a score built on IPCC, NOAA and EPA thresholds, and each score shows how much of its inputs were actually measured. ThresholdNet, our neural network, runs only when every input it needs is available.

Click into any Region Brief for its stress signals, sea temperature anomalies, heat stress, the global CO2 background from Mauna Loa, and the funding gap.

The Counterfactual Engine asks what it would have cost to act sooner, using real historical events. Cost figures appear only where a sourced estimate exists.

The Funding Gap Radar compares each region's score with its funding and with real news attention measured by GDELT, to show where stressed ecosystems get the least notice.

And finally, the Threshold Fund is where data becomes action. Every contribution triggers a Stripe payment and an immutable record on the Solana blockchain — publicly verifiable by anyone, no crypto wallet required.

THRESHOLD was built because the data has been telling us the same story for years. The question is not whether the thresholds will be crossed. The question is whether we act before — or after.

Let's begin.
""".strip()

# Per-step narration scripts
STEP_SCRIPTS: list[str] = [
    'Welcome to THRESHOLD. This three-dimensional globe shows eight threatened marine ecosystems, scored from public ocean data. Each pulsing ring is a monitored region; regions without measured data are shown as no data.',
    'The Critical Anomaly badge shows the region with the highest current score and a projection of how many days remain before it reaches the threshold at its current trend.',
    "These data feeds power every score you see: NOAA Coral Reef Watch for sea temperature and heat stress, Open-Meteo marine temperature, Mauna Loa CO2 from NOAA, GDELT news volume and tone, and ProPublica's nonprofit records to verify every charity.",
    'The Triage Queue ranks every region with data by urgency. Scores use IPCC, NOAA and EPA thresholds, and each one shows how much of its inputs were measured. ThresholdNet, our neural network, runs only when all of its inputs are available.',
    'Each region has a brief: stress signals, sea surface temperature and its anomaly, degree heating weeks, the global CO2 background, and the funding gap. Inputs no source measures for that region are shown as missing.',
    'The Counterfactual Engine looks at real historical events and asks what acting sooner would have cost. Cost figures appear only where a sourced estimate exists.',
    "The Funding Gap Radar compares each region's score with its funding and with real news attention measured by GDELT, to show where stressed ecosystems get the least notice.",
    'The Threshold Fund is where data becomes action. Select an active funding round, donate by card, and we write a Solana devnet record on your behalf. Publicly verifiable by anyone. No crypto wallet required.',
]

# In-memory audio cache keyed by step index (-1 = full narration)
_AUDIO_CACHE: dict[int, bytes] = {}


async def generate_audio(text: str, cache_key: int) -> bytes:
    if cache_key in _AUDIO_CACHE:
        logger.info(f"Returning cached audio for key={cache_key}.")
        return _AUDIO_CACHE[cache_key]

    if not settings.elevenlabs_api_key:
        raise ValueError("ELEVENLABS_API_KEY is not configured.")

    logger.info(f"Generating audio via ElevenLabs (key={cache_key}, chars={len(text)})...")
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{settings.elevenlabs_voice_id}",
            headers={
                "xi-api-key": settings.elevenlabs_api_key,
                "Content-Type": "application/json",
            },
            json={
                "text": text,
                "model_id": "eleven_turbo_v2_5",
                "voice_settings": {
                    "stability": 0.48,
                    "similarity_boost": 0.78,
                    "style": 0.18,
                    "use_speaker_boost": True,
                },
            },
        )
        if not resp.is_success:
            err_body = resp.text
            logger.error(f"ElevenLabs API error {resp.status_code}: {err_body}")
            raise RuntimeError(f"ElevenLabs {resp.status_code}: {err_body[:300]}")
        _AUDIO_CACHE[cache_key] = resp.content
        logger.info(f"Audio cached for key={cache_key} ({len(resp.content)} bytes).")
        return _AUDIO_CACHE[cache_key]


async def generate_tour_audio() -> bytes:
    """Full narration (legacy single-file endpoint)."""
    return await generate_audio(TOUR_SCRIPT, cache_key=-1)
