"""Cliente de Spotify con OAuth2 para leer playlists privadas, públicas y Canciones que te gustan."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import spotipy
from spotipy.oauth2 import SpotifyOAuth

from tunebridge.config import SpotifyCredentials

SPOTIFY_SCOPES = " ".join(
    [
        "playlist-read-private",
        "playlist-read-collaborative",
        "user-library-read",
    ]
)

_PLAYLIST_URL_RE = re.compile(
    r"(?:https?://open\.spotify\.com/playlist/|spotify:playlist:)([A-Za-z0-9]+)"
)
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>'
)


@dataclass(slots=True)
class PlaylistSummary:
    """Resumen de una playlist del usuario."""

    id: str
    name: str
    owner: str
    track_count: int
    public: bool | None


@dataclass(slots=True)
class TrackInfo:
    """Metadatos normalizados de una canción de Spotify."""

    spotify_id: str
    title: str
    artists: list[str]
    album: str
    album_artist: str
    release_year: str
    track_number: int
    duration_ms: int
    cover_url: str | None
    isrc: str | None = None

    @property
    def primary_artist(self) -> str:
        return self.artists[0] if self.artists else "Desconocido"

    @property
    def artists_display(self) -> str:
        return ", ".join(self.artists) if self.artists else "Desconocido"

    @property
    def search_query(self) -> str:
        """Consulta optimizada para encontrar el audio oficial en YouTube."""
        return f"{self.primary_artist} - {self.title} audio"


def extract_playlist_id(playlist_input: str) -> str:
    """Extrae el ID de playlist desde URL, URI de Spotify, ID directo o 'liked'."""
    cleaned = playlist_input.strip()
    if cleaned.lower() in {"liked", "me", "tus-me-gusta", "favorites"}:
        return "liked"
    match = _PLAYLIST_URL_RE.search(cleaned)
    if match:
        return match.group(1)
    # Quitar parámetros de consulta si alguien pegó solo el ID con ?si=...
    return cleaned.split("?")[0].strip("/")


def create_spotify_client(
    credentials: SpotifyCredentials,
    cache_path: str = ".cache-tunebridge",
) -> spotipy.Spotify:
    """Crea un cliente autenticado de Spotify usando OAuth2 (abre navegador la primera vez)."""
    auth_manager = SpotifyOAuth(
        client_id=credentials.client_id,
        client_secret=credentials.client_secret,
        redirect_uri=credentials.redirect_uri,
        scope=SPOTIFY_SCOPES,
        cache_path=cache_path,
        open_browser=True,
    )
    return spotipy.Spotify(auth_manager=auth_manager)


def get_current_user_name(sp: spotipy.Spotify) -> str:
    """Devuelve el nombre visible o ID del usuario conectado."""
    profile = sp.current_user()
    return profile.get("display_name") or profile.get("id") or "Usuario"


def list_user_playlists(sp: spotipy.Spotify) -> list[PlaylistSummary]:
    """Obtiene todas las playlists de la cuenta conectada."""
    playlists: list[PlaylistSummary] = []
    results = sp.current_user_playlists(limit=50)

    while results:
        for item in results.get("items", []):
            if not item:
                continue
            tracks_info = item.get("tracks") or {}
            owner_info = item.get("owner") or {}
            playlists.append(
                PlaylistSummary(
                    id=item["id"],
                    name=item.get("name") or "Sin nombre",
                    owner=owner_info.get("display_name") or owner_info.get("id") or "",
                    track_count=int(tracks_info.get("total") or 0),
                    public=item.get("public"),
                )
            )
        results = sp.next(results) if results.get("next") else None

    return playlists


def _parse_track(raw_track: dict[str, Any] | None) -> TrackInfo | None:
    """Convierte un objeto track de la API de Spotify en TrackInfo."""
    if not raw_track:
        return None
    # Ignorar episodios de podcast o pistas locales sin ID
    if raw_track.get("is_local") or raw_track.get("type") not in (None, "track"):
        return None
    track_id = raw_track.get("id")
    title = (raw_track.get("name") or "").strip()
    if not track_id or not title:
        return None

    artists = [
        a["name"].strip()
        for a in (raw_track.get("artists") or [])
        if a and a.get("name")
    ]
    album_obj = raw_track.get("album") or {}
    album_artists = [
        a["name"].strip()
        for a in (album_obj.get("artists") or [])
        if a and a.get("name")
    ]
    images = album_obj.get("images") or []
    cover_url = images[0].get("url") if images else None
    release_date = album_obj.get("release_date") or ""
    release_year = release_date[:4] if len(release_date) >= 4 else ""
    external_ids = raw_track.get("external_ids") or {}

    return TrackInfo(
        spotify_id=track_id,
        title=title,
        artists=artists or ["Desconocido"],
        album=album_obj.get("name") or "",
        album_artist=album_artists[0] if album_artists else (artists[0] if artists else ""),
        release_year=release_year,
        track_number=int(raw_track.get("track_number") or 0),
        duration_ms=int(raw_track.get("duration_ms") or 0),
        cover_url=cover_url,
        isrc=external_ids.get("isrc"),
    )


def get_playlist_tracks(
    sp: spotipy.Spotify,
    playlist_input: str,
) -> tuple[str, list[TrackInfo]]:
    """Obtiene el nombre de la playlist y todas sus canciones válidas."""
    playlist_id = extract_playlist_id(playlist_input)
    tracks: list[TrackInfo] = []

    if playlist_id == "liked":
        playlist_name = "Tus me gusta"
        results = sp.current_user_saved_tracks(limit=50)
        while results:
            for item in results.get("items", []):
                parsed = _parse_track((item or {}).get("track"))
                if parsed:
                    tracks.append(parsed)
            results = sp.next(results) if results.get("next") else None
        return playlist_name, tracks

    playlist_meta = sp.playlist(playlist_id, fields="name")
    playlist_name = playlist_meta.get("name") or playlist_id

    results = sp.playlist_items(playlist_id, limit=100, additional_types=("track",))
    while results:
        for item in results.get("items", []):
            parsed = _parse_track((item or {}).get("track"))
            if parsed:
                tracks.append(parsed)
        results = sp.next(results) if results.get("next") else None

    return playlist_name, tracks


def parse_embed_playlist_html(html: str, fallback_id: str = "playlist") -> tuple[str, list[TrackInfo]]:
    """Extrae nombre y canciones desde el HTML de open.spotify.com/embed/playlist/..."""
    match = _NEXT_DATA_RE.search(html)
    if not match:
        raise ValueError(
            "No se encontraron datos de canciones en la página pública de Spotify. "
            "Asegúrate de que la playlist sea pública y la URL sea correcta."
        )

    payload = json.loads(match.group(1))
    entity = (
        payload.get("props", {})
        .get("pageProps", {})
        .get("state", {})
        .get("data", {})
        .get("entity", {})
    )
    playlist_name = (entity.get("name") or fallback_id).strip()
    raw_tracks = entity.get("trackList") or []

    tracks: list[TrackInfo] = []
    for idx, item in enumerate(raw_tracks, start=1):
        title = (item.get("title") or "").strip()
        if not title:
            continue
        uri = item.get("uri") or ""
        spotify_id = uri.split(":")[-1] if ":" in uri else f"embed_{idx}_{title[:20]}"
        subtitle = (item.get("subtitle") or "").strip()
        artists = [a.strip() for a in subtitle.split(",") if a.strip()] or ["Desconocido"]
        tracks.append(
            TrackInfo(
                spotify_id=spotify_id,
                title=title,
                artists=artists,
                album="",
                album_artist=artists[0],
                release_year="",
                track_number=idx,
                duration_ms=int(item.get("duration") or 0),
                cover_url=None,
            )
        )

    return playlist_name, tracks


def get_public_playlist_tracks_via_embed(playlist_input: str) -> tuple[str, list[TrackInfo]]:
    """Lee una playlist pública de Spotify sin requerir cuenta Premium ni API key."""
    playlist_id = extract_playlist_id(playlist_input)
    if playlist_id == "liked":
        raise ValueError(
            "Las canciones de 'Tus me gusta' son privadas y no pueden leerse sin la API oficial. "
            "Exporta tus canciones a CSV (p. ej. con Exportify) y usa --csv."
        )

    url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
    response = httpx.get(
        url,
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    if response.status_code == 404:
        raise ValueError(
            f"Playlist '{playlist_id}' no encontrada o privada. "
            "Hazla pública en Spotify para poder leerla sin API Premium."
        )
    response.raise_for_status()
    return parse_embed_playlist_html(response.text, fallback_id=playlist_id)


def get_tracks_from_csv(csv_path: Path) -> tuple[str, list[TrackInfo]]:
    """Carga canciones desde un CSV exportado (compatible con Exportify y formatos simples)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"No existe el archivo CSV: {csv_path}")

    tracks: list[TrackInfo] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for idx, row in enumerate(reader, start=1):
            title = (
                row.get("Track Name")
                or row.get("title")
                or row.get("Title")
                or row.get("name")
                or ""
            ).strip()
            if not title:
                continue

            raw_artists = (
                row.get("Artist Name(s)")
                or row.get("Artist")
                or row.get("artists")
                or row.get("artist")
                or ""
            ).strip()
            artists = [a.strip() for a in raw_artists.replace(";", ",").split(",") if a.strip()]
            if not artists:
                artists = ["Desconocido"]

            uri = (row.get("Track URI") or row.get("spotify_id") or "").strip()
            spotify_id = uri.split(":")[-1] if ":" in uri else (uri or f"csv_{idx}_{title[:20]}")
            duration_raw = (row.get("Duration (ms)") or row.get("duration_ms") or "0").strip()
            duration_ms = int(duration_raw) if duration_raw.isdigit() else 0
            release_date = (row.get("Release Date") or "").strip()

            tracks.append(
                TrackInfo(
                    spotify_id=spotify_id,
                    title=title,
                    artists=artists,
                    album=(row.get("Album Name") or row.get("album") or "").strip(),
                    album_artist=artists[0],
                    release_year=release_date[:4] if len(release_date) >= 4 else "",
                    track_number=idx,
                    duration_ms=duration_ms,
                    cover_url=None,
                )
            )

    return csv_path.stem, tracks
