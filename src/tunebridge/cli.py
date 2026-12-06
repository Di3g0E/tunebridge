"""Interfaz de línea de comandos para TuneBridge."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.prompt import Prompt
from rich.table import Table
from spotipy.exceptions import SpotifyException

from tunebridge.cleaner import clean_directory
from tunebridge.config import (
    AudioFormat,
    DownloadConfig,
    check_ffmpeg_available,
    load_credentials,
)
from tunebridge.downloader import TrackDownloadStatus, download_playlist
from tunebridge.spotify_client import (
    PlaylistSummary,
    TrackInfo,
    create_spotify_client,
    extract_playlist_id,
    get_current_user_name,
    get_playlist_tracks,
    get_public_playlist_tracks_via_embed,
    get_tracks_from_csv,
    list_user_playlists,
)

console = Console()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tunebridge",
        description="Conecta tu cuenta de Spotify y descarga tus playlists desde YouTube con yt-dlp.",
    )
    parser.add_argument(
        "-p",
        "--playlist",
        help="URL, URI o ID de la playlist de Spotify (o 'liked' para Tus me gusta). "
        "Si se omite, muestra tus playlists para elegir una.",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        help="Ruta a un archivo CSV exportado (p. ej. desde Exportify) para descargar sin usar la API de Spotify.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path(os.getenv("TUNEBRIDGE_OUTPUT_DIR", "./downloads")),
        help="Carpeta donde guardar las canciones (por defecto: ./downloads).",
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=["mp3", "m4a", "opus"],
        default=os.getenv("TUNEBRIDGE_FORMAT", "mp3"),
        help="Formato de salida: mp3 (por defecto), m4a o opus (más rápido sin recodificar).",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=int,
        default=int(os.getenv("TUNEBRIDGE_WORKERS", "4")),
        help="Número de descargas simultáneas (por defecto: 4).",
    )
    parser.add_argument(
        "--no-metadata",
        action="store_true",
        help="No incrustar metadatos ni carátula de Spotify en el archivo final.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Volver a descargar aunque la canción ya exista en el archivo de historial.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula la búsqueda en YouTube sin descargar ni convertir archivos.",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Desactiva la verificación de certificados TLS en yt-dlp (útil tras proxies corporativos).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Comprueba los audios descargados y elimina archivos corruptos, temporales (.part) y carpetas vacías.",
    )
    return parser


def _select_playlist_interactively(playlists: list[PlaylistSummary]) -> str:
    """Muestra una tabla con las playlists del usuario y pide elegir una."""
    table = Table(title="Tus listas de reproducción en Spotify")
    table.add_column("#", style="cyan", justify="right")
    table.add_column("Nombre", style="bold white")
    table.add_column("Propietario", style="green")
    table.add_column("Canciones", justify="right", style="magenta")
    table.add_column("Visibilidad", style="dim")

    table.add_row("0", "Tus me gusta (Liked Songs)", "Tu cuenta", "-", "Privada")
    for idx, pl in enumerate(playlists, start=1):
        vis = "Pública" if pl.public else "Privada"
        table.add_row(str(idx), pl.name, pl.owner, str(pl.track_count), vis)

    console.print(table)
    console.print(
        "[dim]Escribe el número de la lista o pega directamente una URL / ID de playlist.[/dim]"
    )

    choice = Prompt.ask("Selección", default="0").strip()
    if choice == "0":
        return "liked"
    if choice.isdigit():
        index = int(choice) - 1
        if 0 <= index < len(playlists):
            return playlists[index].id
    return choice


def _load_tracks_from_sources(
    playlist_arg: str | None,
    csv_arg: Path | None,
) -> tuple[str, list[TrackInfo]]:
    """Obtiene las canciones desde CSV, Spotify API (OAuth2) o modo público sin Premium."""
    if csv_arg is not None:
        console.print(f"[cyan]Leyendo canciones desde CSV:[/cyan] {csv_arg}")
        return get_tracks_from_csv(csv_arg)

    try:
        credentials = load_credentials()
    except ValueError as exc:
        if playlist_arg and extract_playlist_id(playlist_arg) != "liked":
            console.print(
                f"[yellow]Aviso:[/yellow] {exc}\n"
                "[cyan]Usando lectura pública directa de la playlist...[/cyan]"
            )
            return get_public_playlist_tracks_via_embed(playlist_arg)
        raise

    try:
        console.print("[cyan]Conectando con tu cuenta de Spotify...[/cyan]")
        sp = create_spotify_client(credentials)
        user_name = get_current_user_name(sp)
        console.print(f"[green]Sesión iniciada como:[/green] [bold]{user_name}[/bold]")

        playlist_input = playlist_arg
        if not playlist_input:
            playlists = list_user_playlists(sp)
            playlist_input = _select_playlist_interactively(playlists)

        console.print("[cyan]Obteniendo canciones de la lista...[/cyan]")
        return get_playlist_tracks(sp, playlist_input)
    except SpotifyException as exc:
        is_premium_block = exc.http_status == 403 and "premium" in str(exc).lower()
        if is_premium_block:
            console.print(
                "[yellow]Spotify bloqueó la API oficial (403):[/yellow] "
                "Spotify ahora exige tener [bold]Spotify Premium activo[/bold] en la cuenta "
                "propietaria de la app Developer.\n"
                "[cyan]Alternativa sin Premium:[/cyan] puedes descargar cualquier playlist pública "
                "pegando su URL/ID, o usar [green]--csv archivo.csv[/green] (exportado con Exportify)."
            )
            fallback_input = playlist_arg
            if not fallback_input or extract_playlist_id(fallback_input) == "liked":
                fallback_input = Prompt.ask(
                    "Pega la URL o ID de una playlist pública de Spotify (o Enter para salir)",
                    default="",
                ).strip()
                if not fallback_input:
                    raise ValueError("Operación cancelada al requerirse playlist pública o CSV.") from exc
            console.print("[cyan]Leyendo playlist pública sin API...[/cyan]")
            return get_public_playlist_tracks_via_embed(fallback_input)
        raise


def _run_cleanup(output_dir: Path, dry_run: bool) -> int:
    """Ejecuta la limpieza y verificación de integridad sobre output_dir."""
    mode = "Simulando limpieza" if dry_run else "Comprobando y limpiando"
    console.print(f"[cyan]{mode} en:[/cyan] {output_dir}")
    summary = clean_directory(output_dir, dry_run=dry_run)

    for path in summary.removed_temp_files:
        console.print(f"[yellow]Temporal:[/yellow] {path}")
    for path in summary.removed_corrupt_files:
        console.print(f"[red]Corrupto:[/red] {path}")
    for path in summary.removed_empty_dirs:
        console.print(f"[dim]Carpeta vacía:[/dim] {path}")

    freed_mb = summary.freed_bytes / (1024 * 1024)
    console.print(
        f"\n[bold green]Revisión completada[/bold green]\n"
        f"  Archivos escaneados: {summary.scanned_files} | "
        f"Audios válidos: [green]{summary.valid_audio_files}[/green] | "
        f"Temporales eliminados: [yellow]{len(summary.removed_temp_files)}[/yellow] | "
        f"Corruptos eliminados: [red]{len(summary.removed_corrupt_files)}[/red] | "
        f"Carpetas vacías: {len(summary.removed_empty_dirs)} | "
        f"Espacio liberado: {freed_mb:.2f} MB"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.clean:
        return _run_cleanup(args.output, dry_run=args.dry_run)

    if not args.dry_run and not check_ffmpeg_available():
        console.print(
            "[bold red]Error:[/bold red] No se encontró [cyan]ffmpeg[/cyan] o [cyan]ffprobe[/cyan] en el PATH.\n"
            "yt-dlp necesita FFmpeg para convertir a MP3 e incrustar metadatos.\n"
            "En Windows puedes instalarlo fácilmente con:\n"
            "  [green]winget install Gyan.FFmpeg[/green]"
        )
        return 1

    try:
        playlist_name, tracks = _load_tracks_from_sources(args.playlist, args.csv)
    except (ValueError, FileNotFoundError, SpotifyException) as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        return 1

    if not tracks:
        console.print("[yellow]La lista no contiene canciones descargables.[/yellow]")
        return 0

    console.print(
        f"[bold]{playlist_name}[/bold]: {len(tracks)} canciones encontradas "
        f"(formato: [cyan]{args.format}[/cyan], hilos: [cyan]{args.workers}[/cyan])."
    )

    audio_format: AudioFormat = args.format
    config = DownloadConfig(
        output_dir=args.output,
        audio_format=audio_format,
        workers=max(1, args.workers),
        skip_existing=not args.force,
        embed_metadata=not args.no_metadata,
        dry_run=args.dry_run,
        insecure=args.insecure,
    )

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task_id = progress.add_task("Procesando canciones...", total=len(tracks))

        def _on_done(result: TrackDownloadStatus) -> None:
            label = f"{result.track.primary_artist} - {result.track.title}"
            if result.status == "downloaded":
                progress.console.print(f"[green]✓[/green] {label}")
            elif result.status == "skipped":
                progress.console.print(f"[dim]↷ Omitida (ya existe): {label}[/dim]")
            elif result.status == "dry_run":
                match_title = result.youtube_match.title if result.youtube_match else "?"
                progress.console.print(f"[blue]• Match:[/blue] {label} → {match_title}")
            else:
                progress.console.print(f"[red]✗ Error:[/red] {label} ({result.error})")
            progress.advance(task_id)

        summary = download_playlist(playlist_name, tracks, config, on_track_done=_on_done)

    console.print()
    console.print(
        f"[bold green]Completado[/bold green] en [cyan]{summary.output_folder}[/cyan]\n"
        f"  Descargadas: [green]{summary.downloaded}[/green] | "
        f"Omitidas: [yellow]{summary.skipped}[/yellow] | "
        f"Simuladas: [blue]{summary.dry_run}[/blue] | "
        f"Errores: [red]{summary.failed}[/red]"
    )
    return 0 if summary.failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
