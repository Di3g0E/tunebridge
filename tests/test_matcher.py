"""Pruebas unitarias para el emparejamiento y utilidades de TuneBridge."""

from pathlib import Path

from tunebridge.matcher import sanitize_filename, score_candidate
from tunebridge.spotify_client import (
    TrackInfo,
    extract_playlist_id,
    get_tracks_from_csv,
    parse_embed_playlist_html,
)


def _sample_track(title: str = "Midnight City", duration_ms: int = 243_000) -> TrackInfo:
    return TrackInfo(
        spotify_id="track123",
        title=title,
        artists=["M83"],
        album="Hurry Up, We're Dreaming",
        album_artist="M83",
        release_year="2011",
        track_number=2,
        duration_ms=duration_ms,
        cover_url=None,
    )


def test_extract_playlist_id_formats() -> None:
    assert (
        extract_playlist_id("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc")
        == "37i9dQZF1DXcBWIGoYBM5M"
    )
    assert extract_playlist_id("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M") == "37i9dQZF1DXcBWIGoYBM5M"
    assert extract_playlist_id("37i9dQZF1DXcBWIGoYBM5M") == "37i9dQZF1DXcBWIGoYBM5M"
    assert extract_playlist_id("liked") == "liked"


def test_sanitize_filename_removes_windows_invalid_chars() -> None:
    assert sanitize_filename('AC/DC: Back *In* "Black"? <1>') == "AC_DC_ Back _In_ _Black__ _1_"
    assert sanitize_filename("   ...   ") == "track"


def test_score_candidate_prefers_topic_audio_with_matching_duration() -> None:
    track = _sample_track()
    topic_audio = {
        "title": "Midnight City",
        "channel": "M83 - Topic",
        "description": "Provided to YouTube by Mute",
        "duration": 244,
    }
    long_live_video = {
        "title": "M83 - Midnight City (Live at Coachella)",
        "channel": "RandomConcertChannel",
        "description": "Recorded live",
        "duration": 390,
    }

    assert score_candidate(track, topic_audio) > score_candidate(track, long_live_video)


def test_score_candidate_allows_remix_when_spotify_title_is_remix() -> None:
    track = _sample_track(title="Midnight City (Eric Prydz Remix)", duration_ms=360_000)
    remix_candidate = {
        "title": "M83 - Midnight City (Eric Prydz Remix)",
        "channel": "M83",
        "description": "",
        "duration": 361,
    }
    short_original = {
        "title": "Midnight City",
        "channel": "M83 - Topic",
        "description": "",
        "duration": 243,
    }

    assert score_candidate(track, remix_candidate) > score_candidate(track, short_original)


def test_parse_embed_playlist_html() -> None:
    html = (
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{"state":{"data":{"entity":{"name":"Mi Mix","trackList":['
        '{"uri":"spotify:track:abc123","title":"Song A","subtitle":"Artist 1, Artist 2","duration":200000}'
        ']}}}}}}'
        "</script>"
    )
    name, tracks = parse_embed_playlist_html(html)
    assert name == "Mi Mix"
    assert len(tracks) == 1
    assert tracks[0].spotify_id == "abc123"
    assert tracks[0].artists == ["Artist 1", "Artist 2"]
    assert tracks[0].duration_ms == 200000


def test_get_tracks_from_csv(tmp_path: Path) -> None:
    csv_file = tmp_path / "exportify.csv"
    csv_file.write_text(
        "Track URI,Track Name,Artist Name(s),Album Name,Release Date,Duration (ms)\n"
        "spotify:track:xyz789,Track One,Artist X; Artist Y,Album Z,2024-05-01,185000\n",
        encoding="utf-8",
    )
    name, tracks = get_tracks_from_csv(csv_file)
    assert name == "exportify"
    assert len(tracks) == 1
    assert tracks[0].spotify_id == "xyz789"
    assert tracks[0].artists == ["Artist X", "Artist Y"]
    assert tracks[0].release_year == "2024"
    assert tracks[0].duration_ms == 185000
