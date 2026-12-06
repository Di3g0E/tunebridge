# TuneBridge

**TuneBridge** es una herramienta de línea de comandos (CLI) en Python que permite descargar en formato **MP3** (o **M4A/Opus**) las canciones de tus listas de reproducción de **Spotify** buscándolas automáticamente en **YouTube** mediante **`yt-dlp`**.

Funciona tanto conectando tu cuenta de Spotify vía **OAuth2** (para listas públicas, privadas y *Tus me gusta* si dispones de Spotify Premium en la cuenta de la app Developer) como **sin cuenta Premium** usando URLs de playlists públicas o archivos CSV exportados (p. ej. con Exportify).

## Características principales

- **Tres modos de entrada**:
  - Cuenta de Spotify vía OAuth2 (selector interactivo de playlists o `--playlist liked`).
  - Playlists públicas sin necesidad de API key ni Spotify Premium (`--playlist URL`).
  - Archivos CSV exportados (`--csv archivo.csv`), ideal para listas privadas o *Tus me gusta* sin Premium.
- **Emparejamiento inteligente en YouTube**: compara la duración exacta de Spotify (`duration_ms`) con los 5 primeros resultados, prioriza canales `- Topic` / `Official Audio` y penaliza directos, covers o remixes no deseados.
- **Descarga paralela e incremental**: procesa varias canciones a la vez (`--workers`) y guarda un historial (`.tunebridge_archive.txt`) para omitir en futuras ejecuciones las canciones ya descargadas.
- **Metadatos oficiales**: incrusta título, artista, álbum, año, número de pista y carátula desde Spotify usando `mutagen`.
- **Autolimpieza y verificación de integridad (`--clean`)**: detecta y elimina archivos corruptos/vacíos (validados con `mutagen` + `ffprobe`), temporales `.part` y carpetas vacías.

---

## Flujo de ejecución

Cuando ejecutas `uv run tunebridge`, el programa sigue exactamente estas fases:

```text
  [1. Validación inicial]
     │  Comprueba ffmpeg/ffprobe en el PATH (salvo en --dry-run)
     ▼
  [2. Origen de canciones]
     ├── ¿Se pasó --csv? ──────────► Lee el CSV exportado (p. ej. Exportify)
     └── ¿Spotify (.env)?
           ├── OAuth2 OK ──────────► Lista tus playlists (o lee --playlist / liked)
           └── Error 403 Premium ──► Fallback automático a playlist pública (embed HTML)
     │
     ▼
  [3. Pool paralelo (ThreadPoolExecutor, --workers N)]
     │  Para cada canción:
     ├── ¿Ya está en .tunebridge_archive.txt o existe el archivo? ──► Omitida
     ├── Búsqueda ytsearch5 en YouTube (con Node.js como runtime JS)
     ├── Puntuación inteligente (duración ±3s, canal "- Topic", sin live/cover/remix)
     ├── Descarga de mejor audio con yt-dlp + conversión con FFmpeg
     ├── Etiquetado ID3/MP4 con mutagen (título, artista, álbum, año, carátula)
     └── Registro del spotify_id en .tunebridge_archive.txt
     │
     ▼
  [4. Resumen final]
     Muestra cuántas canciones se descargaron, omitieron o fallaron.
```

### Detalle paso a paso

1. **Comprobación de entorno (`cli.py`, `config.py`)**:
   - Lee los argumentos de línea de comandos y las variables de entorno (`.env`).
   - Verifica que `ffmpeg` y `ffprobe` estén disponibles en el `PATH` (a menos que uses `--dry-run`).
2. **Obtención de la lista de canciones (`spotify_client.py`)**:
   - **Opción A (`--csv`)**: carga directamente título, artistas, álbum, año y duración desde un CSV (compatible con Exportify).
   - **Opción B (Spotify OAuth2)**: inicia sesión en tu cuenta con `spotipy` (la primera vez abre el navegador y guarda el token en `.cache-tunebridge`). Si no pasas `--playlist`, te muestra una tabla interactiva con tus listas y *Tus me gusta*.
   - **Opción C (Fallback automático sin Premium)**: si Spotify devuelve `403` porque la cuenta propietaria de la app Developer no tiene Spotify Premium (o si no configuraste `.env`), TuneBridge extrae la lista directamente desde la página pública `open.spotify.com/embed/playlist/<ID>`.
3. **Emparejamiento inteligente en YouTube (`matcher.py`)**:
   - Lanza hasta `N` hilos simultáneos (`--workers`, por defecto `4`).
   - Para cada pista busca los 5 primeros resultados (`ytsearch5: Artista - Título audio`) usando la API en memoria de `yt-dlp` y habilitando `node` si está en el `PATH`.
   - Puntúa cada candidato comparando su duración contra `duration_ms` de Spotify, priorizando canales `- Topic` / `Official Audio` y penalizando directos, covers o remixes (salvo que el título original sea un remix).
4. **Descarga, conversión y etiquetado (`downloader.py`)**:
   - Comprueba `.tunebridge_archive.txt` y la existencia del archivo en `downloads/<Nombre de la playlist>/` para saltar pistas ya descargadas.
   - Descarga el mejor flujo de audio y lo convierte con FFmpeg al formato elegido (`mp3` por defecto, o `m4a`/`opus`).
   - Incrusta etiquetas (título, artista, álbum, año, número de pista y carátula desde Spotify) usando `mutagen`.
   - Guarda el `spotify_id` en `.tunebridge_archive.txt` de forma segura entre hilos.

---

## Requisitos previos

1. **[uv](https://docs.astral.sh/uv/)** (gestor de entornos y dependencias Python).
2. **FFmpeg** instalado en el `PATH` (necesario para convertir a `.mp3` e incrustar metadatos):
   ```powershell
   winget install Gyan.FFmpeg
   ```
   *(Reinicia la terminal después de instalarlo).*
3. **Node.js** (opcional, pero recomendado: `yt-dlp` lo usa automáticamente para extraer formatos de YouTube sin avisos).
4. **Credenciales de Spotify Developer** *(opcional si solo vas a descargar playlists públicas o usar `--csv`; necesario para OAuth2 con cuentas que tengan Spotify Premium)*:
   - Entra en [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) y crea una app.
   - En **Redirect URIs**, añade exactamente:
     ```text
     http://127.0.0.1:8888/callback
     ```
   - Copia tu **Client ID** y **Client Secret**.

---

## Instalación

```powershell
git clone https://github.com/Di3g0E/tunebridge.git
cd tunebridge
copy .env.example .env   # En Linux/macOS: cp .env.example .env
# (Opcional si usas OAuth2) Edita .env con tu SPOTIPY_CLIENT_ID y SPOTIPY_CLIENT_SECRET
uv sync --extra dev
```

---

## Instrucciones de uso

### 1. Con cuenta de Spotify (OAuth2 con Premium)
```powershell
# Modo interactivo: muestra una tabla con todas tus playlists y "Tus me gusta"
uv run tunebridge

# Descargar "Tus me gusta" directamente
uv run tunebridge --playlist liked
```

### 2. Playlists públicas (funciona con y sin Spotify Premium)
```powershell
uv run tunebridge --playlist "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
```

### 3. Desde un archivo CSV (para playlists privadas o *Tus me gusta* sin Premium)
Exporta tu lista en [Exportify](https://exportify.net/) y pásala con `--csv`:
```powershell
uv run tunebridge --csv "C:\ruta\a\mi_playlist.csv"
```

### Opciones disponibles

| Opción | Descripción | Valor por defecto |
| --- | --- | --- |
| `-p`, `--playlist` | URL, URI, ID de playlist o `liked` | Interactivo |
| `--csv` | Ruta a un CSV exportado (p. ej. Exportify) | — |
| `-o`, `--output` | Carpeta de destino | `./downloads` |
| `-f`, `--format` | Formato de salida: `mp3`, `m4a` u `opus` | `mp3` |
| `-w`, `--workers` | Descargas simultáneas en paralelo | `4` |
| `--dry-run` | Simula la búsqueda en YouTube sin descargar | Desactivado |
| `--force` | Vuelve a descargar aunque ya esté en el historial | Desactivado |
| `--no-metadata` | No incrusta etiquetas ni carátula | Desactivado |
| `--insecure` | Omite verificación TLS en `yt-dlp` (proxies) | Desactivado |
| `--clean` | Verifica audios y elimina corruptos/temporales/carpetas vacías | Desactivado |

Ejemplos combinados:
```powershell
# Descarga rápida con 6 hilos en formato opus (sin recodificar)
uv run tunebridge --playlist "URL_PLAYLIST" --workers 6 --format opus

# Comprobar qué vídeos de YouTube elegiría antes de descargar
uv run tunebridge --playlist "URL_PLAYLIST" --dry-run

# Limpiar temporales (.part), audios corruptos y carpetas vacías en ./downloads
uv run tunebridge --clean
```

---

## ¿Por qué este enfoque es más eficiente que `ytsearch1` secuencial?

1. **API en memoria de `yt-dlp` + paralelismo (`ThreadPoolExecutor`)**: evita lanzar un subproceso de Python nuevo por cada canción y descarga/convierte varias pistas a la vez.
2. **Emparejamiento por duración exacta y canales *"Topic"***: Spotify proporciona `duration_ms`. TuneBridge evalúa los 5 primeros resultados de YouTube y penaliza videoclips largos, directos, covers o remixes no deseados.
3. **Historial incremental (`.tunebridge_archive.txt`)**: si añades nuevas canciones a tu playlist y vuelves a ejecutar el script, omite al instante las que ya descargaste.
4. **Opción sin transcodificación (`--format opus` / `m4a`)**: YouTube no almacena MP3 nativo; convertir a MP3 requiere recodificar con FFmpeg. Si tu reproductor soporta Opus o M4A, ahorrarás CPU y evitarás pérdida generacional.

---

## Tests

```powershell
uv run pytest
```

## Estructura del proyecto

```text
tunebridge/
├── src/tunebridge/
│   ├── cli.py             # Interfaz de línea de comandos y menú interactivo
│   ├── config.py          # Carga de .env, validación de FFmpeg y opciones de yt-dlp
│   ├── spotify_client.py  # Cliente OAuth2, lector público (embed) y parser CSV
│   ├── matcher.py         # Búsqueda ytsearch5 y puntuación por duración/canal
│   ├── downloader.py      # Descarga paralela con yt-dlp y etiquetado con mutagen
│   └── cleaner.py         # Verificación de integridad (mutagen/ffprobe) y limpieza
├── tests/
│   ├── test_matcher.py
│   └── test_cleaner.py
├── .env.example
├── pyproject.toml
└── LICENSE
```

## Aviso de uso responsable

Este proyecto se distribuye bajo licencia [MIT](LICENSE) con fines educativos y de uso personal. Respeta los derechos de autor y los términos de servicio de las plataformas correspondientes.
