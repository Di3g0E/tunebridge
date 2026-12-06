"""Búsqueda inteligente y puntuación de resultados de YouTube con yt-dlp."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import yt_dlp

from tunebridge.config import build_ytdlp_base_opts
from tunebridge.spotify_client import TrackInfo

_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE_RE = re.compile(r"\s+")

_UNDESIRED_KEYWORDS = (
    "live",
    "cover",
    "karaoke",
    "instrumental",
    "reaction",
    "remix",
    "nightcore",
    "slowed",
    "reverb",
    "sped up",
    "8d audio",
    "tutorial",
)


@dataclass(slots=True)
class YouTubeMatch:
    """Resultado seleccionado de YouTube para una canción de Spotify."""

    video_id: str
    url: str
    title: str
    channel: str
    duration_s: float
    score: float


def sanitize_filename(name: str, max_length: int = 160) -> str:
    """Limpia caracteres inválidos en Windows/macOS/Linux manteniendo legibilidad."""
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("_", name)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        return "track"
    return cleaned[:max_length].rstrip(" .")


def score_candidate(track: TrackInfo, candidate: dict[str, Any]) -> float:
    """Puntúa un candidato de YouTube según duración, canal y palabras clave."""
    score = 0.0
    title_lower = (candidate.get("title") or "").lower()
    channel_lower = (
        candidate.get("channel") or candidate.get("uploader") or ""
    ).lower()
    description_lower = (candidate.get("description") or "").lower()

    # 1. Coincidencia de duración (Spotify da duración exacta en ms)
    cand_duration = candidate.get("duration")
    if cand_duration is not None and track.duration_ms > 0:
        target_s = track.duration_ms / 1000.0
        diff = abs(float(cand_duration) - target_s)
        if diff <= 3.0:
            score += 45.0
        elif diff <= 8.0:
            score += 30.0
        elif diff <= 15.0:
            score += 10.0
        elif diff <= 35.0:
            score -= 15.0
        else:
            # Muy probablemente es un videoclip largo, directo o recopilación
            score -= 60.0

    # 2. Señales de audio oficial de estudio ("Topic" / "Official Audio")
    if channel_lower.endswith("- topic") or "provided to youtube" in description_lower:
        score += 35.0
    if "official audio" in title_lower or "audio oficial" in title_lower:
        score += 20.0
    if track.primary_artist.lower() in channel_lower:
        score += 12.0
    if track.title.lower() in title_lower:
        score += 15.0

    # 3. Penalizar versiones no deseadas salvo que la canción original las incluya
    spotify_title_lower = track.title.lower()
    for kw in _UNDESIRED_KEYWORDS:
        if kw in title_lower and kw not in spotify_title_lower:
            score -= 25.0

    return score


class _SilentLogger:
    """Logger silencioso para evitar ruido de yt-dlp durante búsquedas en paralelo."""

    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


def find_best_youtube_match(
    track: TrackInfo,
    max_results: int = 5,
    insecure: bool = False,
) -> YouTubeMatch | None:
    """Busca en YouTube usando yt-dlp y devuelve el candidato mejor puntuado."""
    query = f"ytsearch{max_results}:{track.search_query}"
    ydl_opts: dict[str, Any] = {
        **build_ytdlp_base_opts(insecure=insecure),
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "skip_download": True,
        "ignoreerrors": True,
        "logger": _SilentLogger(),
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(query, download=False)

    entries = [e for e in (info or {}).get("entries", []) if e and e.get("id")]
    if not entries:
        return None

    best_entry: dict[str, Any] | None = None
    best_score = float("-inf")

    for entry in entries:
        candidate_score = score_candidate(track, entry)
        if candidate_score > best_score:
            best_score = candidate_score
            best_entry = entry

    if best_entry is None:
        return None

    video_id = best_entry["id"]
    url = best_entry.get("webpage_url") or f"https://www.youtube.com/watch?v={video_id}"
    return YouTubeMatch(
        video_id=video_id,
        url=url,
        title=best_entry.get("title") or "",
        channel=best_entry.get("channel") or best_entry.get("uploader") or "",
        duration_s=float(best_entry.get("duration") or 0.0),
        score=best_score,
    )
