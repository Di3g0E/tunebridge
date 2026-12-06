"""Descarga concurrente de audio con yt-dlp y etiquetado con metadatos de Spotify."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx
import yt_dlp
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TRCK, error as ID3Error
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover

from tunebridge.cleaner import is_audio_file_valid
from tunebridge.config import DownloadConfig, build_ytdlp_base_opts
from tunebridge.matcher import YouTubeMatch, find_best_youtube_match, sanitize_filename
from tunebridge.spotify_client import TrackInfo


@dataclass(slots=True)
class TrackDownloadStatus:
    """Resultado individual de una canción."""

    track: TrackInfo
    status: str  # "downloaded" | "skipped" | "dry_run" | "failed"
    output_path: Path | None = None
    youtube_match: YouTubeMatch | None = None
    error: str | None = None


@dataclass(slots=True)
class BatchDownloadSummary:
    """Resumen agregado de toda la playlist."""

    playlist_name: str
    output_folder: Path
    total: int
    downloaded: int = 0
    skipped: int = 0
    dry_run: int = 0
    failed: int = 0
    failures: list[TrackDownloadStatus] = field(default_factory=list)


class _QuietYtdlpLogger:
    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


def _load_archive_ids(archive_file: Path) -> set[str]:
    if not archive_file.exists():
        return set()
    return {
        line.strip()
        for line in archive_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def _fetch_cover_bytes(cover_url: str | None) -> bytes | None:
    if not cover_url:
        return None
    try:
        response = httpx.get(cover_url, timeout=10.0, follow_redirects=True)
        if response.status_code == 200 and response.content:
            return response.content
    except httpx.HTTPError:
        return None
    return None


def _embed_spotify_metadata(
    file_path: Path,
    track: TrackInfo,
    audio_format: str,
) -> None:
    """Inyecta título, artista, álbum, año y carátula oficiales de Spotify."""
    if not file_path.exists():
        return

    cover_bytes = _fetch_cover_bytes(track.cover_url)

    if audio_format == "mp3":
        audio = MP3(file_path)
        try:
            audio.add_tags()
        except ID3Error:
            pass
        tags: ID3 = audio.tags  # type: ignore[assignment]
        tags.delall("TIT2")
        tags.delall("TPE1")
        tags.delall("TALB")
        tags.delall("TPE2")
        tags.delall("TRCK")
        tags.delall("TDRC")
        tags.delall("APIC")

        tags.add(TIT2(encoding=3, text=track.title))
        tags.add(TPE1(encoding=3, text=track.artists_display))
        if track.album:
            tags.add(TALB(encoding=3, text=track.album))
        if track.album_artist:
            tags.add(TPE2(encoding=3, text=track.album_artist))
        if track.track_number > 0:
            tags.add(TRCK(encoding=3, text=str(track.track_number)))
        if track.release_year:
            tags.add(TDRC(encoding=3, text=track.release_year))
        if cover_bytes:
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/jpeg",
                    type=3,
                    desc="Cover",
                    data=cover_bytes,
                )
            )
        audio.save()
        return

    if audio_format == "m4a":
        mp4 = MP4(file_path)
        mp4["\xa9nam"] = [track.title]
        mp4["\xa9ART"] = [track.artists_display]
        if track.album:
            mp4["\xa9alb"] = [track.album]
        if track.album_artist:
            mp4["aART"] = [track.album_artist]
        if track.release_year:
            mp4["\xa9day"] = [track.release_year]
        if track.track_number > 0:
            mp4["trkn"] = [(track.track_number, 0)]
        if cover_bytes:
            mp4["covr"] = [MP4Cover(cover_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
        mp4.save()


def _download_single_track(
    track: TrackInfo,
    playlist_dir: Path,
    config: DownloadConfig,
    archived_ids: set[str],
    archive_file: Path,
    archive_lock: threading.Lock,
) -> TrackDownloadStatus:
    """Busca y descarga una única canción."""
    filename_stem = sanitize_filename(f"{track.primary_artist} - {track.title}")
    expected_output = playlist_dir / f"{filename_stem}.{config.audio_format}"

    if config.skip_existing:
        if expected_output.exists():
            if is_audio_file_valid(expected_output):
                return TrackDownloadStatus(
                    track=track,
                    status="skipped",
                    output_path=expected_output,
                )
            expected_output.unlink(missing_ok=True)
        elif track.spotify_id in archived_ids:
            return TrackDownloadStatus(
                track=track,
                status="skipped",
                output_path=expected_output,
            )

    try:
        match = find_best_youtube_match(track, insecure=config.insecure)
        if match is None:
            return TrackDownloadStatus(
                track=track,
                status="failed",
                error="No se encontraron resultados en YouTube.",
            )

        if config.dry_run:
            return TrackDownloadStatus(
                track=track,
                status="dry_run",
                output_path=expected_output,
                youtube_match=match,
            )

        outtmpl = str(playlist_dir / f"{filename_stem}.%(ext)s")
        ydl_opts: dict[str, Any] = {
            **build_ytdlp_base_opts(insecure=config.insecure),
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "concurrent_fragment_downloads": 4,
            "logger": _QuietYtdlpLogger(),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": config.audio_format,
                    "preferredquality": config.audio_quality,
                }
            ],
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([match.url])

        if config.embed_metadata:
            _embed_spotify_metadata(expected_output, track, config.audio_format)

        with archive_lock:
            archived_ids.add(track.spotify_id)
            with archive_file.open("a", encoding="utf-8") as fh:
                fh.write(f"{track.spotify_id}\n")

        return TrackDownloadStatus(
            track=track,
            status="downloaded",
            output_path=expected_output,
            youtube_match=match,
        )
    except Exception as exc:  # noqa: BLE001
        return TrackDownloadStatus(
            track=track,
            status="failed",
            error=str(exc),
        )


def download_playlist(
    playlist_name: str,
    tracks: list[TrackInfo],
    config: DownloadConfig,
    on_track_done: Callable[[TrackDownloadStatus], None] | None = None,
) -> BatchDownloadSummary:
    """Descarga todas las canciones de la playlist en paralelo."""
    playlist_folder = config.output_dir / sanitize_filename(playlist_name)
    if not config.dry_run:
        playlist_folder.mkdir(parents=True, exist_ok=True)

    archive_file = playlist_folder / ".tunebridge_archive.txt"
    archived_ids = _load_archive_ids(archive_file)
    archive_lock = threading.Lock()

    summary = BatchDownloadSummary(
        playlist_name=playlist_name,
        output_folder=playlist_folder,
        total=len(tracks),
    )

    if not tracks:
        return summary

    workers = max(1, min(config.workers, len(tracks)))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(
                _download_single_track,
                track,
                playlist_folder,
                config,
                archived_ids,
                archive_file,
                archive_lock,
            )
            for track in tracks
        ]

        for future in as_completed(futures):
            result = future.result()
            if result.status == "downloaded":
                summary.downloaded += 1
            elif result.status == "skipped":
                summary.skipped += 1
            elif result.status == "dry_run":
                summary.dry_run += 1
            else:
                summary.failed += 1
                summary.failures.append(result)

            if on_track_done is not None:
                on_track_done(result)

    return summary
