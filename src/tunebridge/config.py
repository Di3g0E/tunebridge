"""Configuración y validación de entorno para TuneBridge."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv

AudioFormat = Literal["mp3", "m4a", "opus"]

DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"


@dataclass(slots=True)
class SpotifyCredentials:
    """Credenciales OAuth2 de Spotify."""

    client_id: str
    client_secret: str
    redirect_uri: str = DEFAULT_REDIRECT_URI


@dataclass(slots=True)
class DownloadConfig:
    """Parámetros de descarga y conversión."""

    output_dir: Path = Path("./downloads")
    audio_format: AudioFormat = "mp3"
    audio_quality: str = "0"  # 0 = mejor calidad VBR en yt-dlp/ffmpeg (~245-320 kbps)
    workers: int = 4
    skip_existing: bool = True
    embed_metadata: bool = True
    dry_run: bool = False
    insecure: bool = False


def load_credentials(env_file: Path | None = None) -> SpotifyCredentials:
    """Carga las credenciales de Spotify desde .env o variables de entorno."""
    if env_file is not None:
        load_dotenv(dotenv_path=env_file)
    else:
        load_dotenv()

    client_id = os.getenv("SPOTIPY_CLIENT_ID", "").strip()
    client_secret = os.getenv("SPOTIPY_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("SPOTIPY_REDIRECT_URI", DEFAULT_REDIRECT_URI).strip()

    if not client_id or client_id == "tu_client_id_aqui":
        raise ValueError(
            "Falta SPOTIPY_CLIENT_ID. Copia .env.example a .env y añade tus credenciales "
            "desde https://developer.spotify.com/dashboard."
        )
    if not client_secret or client_secret == "tu_client_secret_aqui":
        raise ValueError(
            "Falta SPOTIPY_CLIENT_SECRET. Copia .env.example a .env y añade tu Client Secret."
        )

    return SpotifyCredentials(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri or DEFAULT_REDIRECT_URI,
    )


def check_ffmpeg_available() -> bool:
    """Comprueba si ffmpeg y ffprobe están disponibles en PATH."""
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def build_ytdlp_base_opts(insecure: bool = False) -> dict[str, Any]:
    """Construye opciones base compartidas para yt-dlp (runtime JS y TLS)."""
    opts: dict[str, Any] = {}
    if shutil.which("node") is not None:
        opts["js_runtimes"] = {"node": {}}
    if insecure:
        opts["nocheckcertificate"] = True
    return opts
