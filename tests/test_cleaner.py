"""Pruebas unitarias para la comprobación de integridad y limpieza de archivos."""

from pathlib import Path

from tunebridge.cleaner import clean_directory, is_audio_file_valid, is_temp_download_file


def test_is_temp_download_file() -> None:
    assert is_temp_download_file(Path("song.mp3.part")) is True
    assert is_temp_download_file(Path("song.webm.ytdl")) is True
    assert is_temp_download_file(Path("song.part-Frag1")) is True
    assert is_temp_download_file(Path("song.mp3")) is False


def test_is_audio_file_valid_rejects_empty_and_corrupt(tmp_path: Path) -> None:
    empty_mp3 = tmp_path / "empty.mp3"
    empty_mp3.write_bytes(b"")
    assert is_audio_file_valid(empty_mp3, use_ffprobe=False) is False

    corrupt_mp3 = tmp_path / "corrupt.mp3"
    corrupt_mp3.write_bytes(b"not a valid mp3 stream at all")
    assert is_audio_file_valid(corrupt_mp3, use_ffprobe=False) is False


def test_clean_directory_removes_temp_corrupt_and_empty_dirs(tmp_path: Path) -> None:
    playlist_dir = tmp_path / "MiPlaylist"
    playlist_dir.mkdir()
    empty_dir = tmp_path / "EmptyPlaylist"
    empty_dir.mkdir()

    temp_file = playlist_dir / "track.webm.part"
    temp_file.write_bytes(b"12345")
    corrupt_file = playlist_dir / "broken.mp3"
    corrupt_file.write_bytes(b"corrupt-bytes")
    archive_file = playlist_dir / ".tunebridge_archive.txt"
    archive_file.write_text("track123\n", encoding="utf-8")

    # Dry-run no debe borrar nada
    dry_summary = clean_directory(tmp_path, dry_run=True, use_ffprobe=False)
    assert len(dry_summary.removed_temp_files) == 1
    assert len(dry_summary.removed_corrupt_files) == 1
    assert len(dry_summary.removed_empty_dirs) == 1
    assert temp_file.exists()
    assert corrupt_file.exists()
    assert empty_dir.exists()

    # Ejecución real borra temporales, corruptos y carpetas vacías, pero conserva el archive
    summary = clean_directory(tmp_path, dry_run=False, use_ffprobe=False)
    assert summary.total_removed == 2
    assert summary.freed_bytes == len(b"12345") + len(b"corrupt-bytes")
    assert not temp_file.exists()
    assert not corrupt_file.exists()
    assert not empty_dir.exists()
    assert archive_file.exists()
