"""Comprobación de integridad y limpieza de archivos temporales o corruptos."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from mutagen import File as MutagenFile

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".opus", ".webm"}
TEMP_SUFFIXES = (".part", ".ytdl", ".temp")


@dataclass(slots=True)
class CleanupSummary:
    """Resumen de la limpieza realizada en el directorio de descargas."""

    target_dir: Path
    scanned_files: int = 0
    valid_audio_files: int = 0
    removed_temp_files: list[Path] = field(default_factory=list)
    removed_corrupt_files: list[Path] = field(default_factory=list)
    removed_empty_dirs: list[Path] = field(default_factory=list)
    freed_bytes: int = 0

    @property
    def total_removed(self) -> int:
        return len(self.removed_temp_files) + len(self.removed_corrupt_files)


def is_temp_download_file(file_path: Path) -> bool:
    """Indica si un archivo corresponde a un temporal o descarga parcial de yt-dlp."""
    name_lower = file_path.name.lower()
    if any(name_lower.endswith(suffix) for suffix in TEMP_SUFFIXES):
        return True
    return ".part-" in name_lower


def _check_with_ffprobe(file_path: Path) -> bool:
    """Valida con ffprobe que el archivo tenga una pista de audio legible y duración > 0."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None:
        return True

    proc = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        ],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0:
        return False

    output = proc.stdout.strip()
    if not output:
        return False
    try:
        return float(output) > 0.0
    except ValueError:
        return False


def is_audio_file_valid(file_path: Path, use_ffprobe: bool = True) -> bool:
    """Comprueba que un archivo de audio exista, no esté vacío y sea decodificable."""
    if not file_path.is_file():
        return False

    try:
        if file_path.stat().st_size <= 0:
            return False
        parsed = MutagenFile(file_path)
    except Exception:  # noqa: BLE001
        return False

    if parsed is None or getattr(parsed, "info", None) is None:
        return False
    if float(getattr(parsed.info, "length", 0.0)) <= 0.0:
        return False

    if use_ffprobe and not _check_with_ffprobe(file_path):
        return False

    return True


def _remove_empty_subdirs(root_dir: Path, dry_run: bool) -> list[Path]:
    """Elimina subcarpetas vacías de abajo hacia arriba (sin borrar root_dir)."""
    removed: list[Path] = []
    subdirs = sorted(
        (p for p in root_dir.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for subdir in subdirs:
        try:
            if not any(subdir.iterdir()):
                if not dry_run:
                    subdir.rmdir()
                removed.append(subdir)
        except OSError:
            continue
    return removed


def clean_directory(
    target_dir: Path,
    dry_run: bool = False,
    use_ffprobe: bool = True,
) -> CleanupSummary:
    """Escanea target_dir y elimina temporales de yt-dlp, audios corruptos y carpetas vacías."""
    summary = CleanupSummary(target_dir=target_dir)
    if not target_dir.exists():
        return summary

    for item in sorted(target_dir.rglob("*")):
        if not item.is_file():
            continue
        summary.scanned_files += 1

        if is_temp_download_file(item):
            size = item.stat().st_size
            if not dry_run:
                item.unlink(missing_ok=True)
            summary.removed_temp_files.append(item)
            summary.freed_bytes += size
            continue

        if item.suffix.lower() in AUDIO_EXTENSIONS:
            if is_audio_file_valid(item, use_ffprobe=use_ffprobe):
                summary.valid_audio_files += 1
            else:
                size = item.stat().st_size
                if not dry_run:
                    item.unlink(missing_ok=True)
                summary.removed_corrupt_files.append(item)
                summary.freed_bytes += size

    summary.removed_empty_dirs = _remove_empty_subdirs(target_dir, dry_run=dry_run)
    return summary
