import contextlib
import os
import shutil
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "Video": {
        ".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".mpeg", ".mpg", ".ts"
    },
    "Audio": {
        ".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".opus", ".aiff"
    },
    "Immagine": {
        ".png", ".jpg", ".jpeg", ".webp", ".ico", ".bmp", ".tiff", ".tif", ".gif"
    },
    "Documento": {
        ".pdf", ".docx", ".txt", ".md", ".html", ".htm", ".csv", ".xlsx"
    },
    "Archivio": {
        ".zip", ".tar", ".gz", ".tgz", ".7z"
    },
}

CATEGORY_OUTPUT_FORMATS: dict[str, list[str]] = {
    "Video": ["MP4", "MKV", "WEBM", "MOV", "AVI", "GIF", "MP3 (Estrai Audio)", "WAV (Estrai Audio)"],
    "Audio": ["MP3", "WAV", "FLAC", "AAC", "OGG", "M4A", "OPUS"],
    "Immagine": ["PNG", "JPG", "WEBP", "ICO", "BMP", "TIFF", "GIF", "PDF"],
    "Documento": ["PDF", "DOCX", "TXT", "MD", "HTML", "CSV", "XLSX"],
    "Archivio": ["ZIP", "TAR.GZ", "TAR", "7Z"],
}


def resource_path(relative_path: str) -> Path:
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base_path / relative_path


def get_ffmpeg_path() -> str:
    bundled_ffmpeg = resource_path(os.path.join("assets", "bin", "ffmpeg.exe"))
    if bundled_ffmpeg.is_file():
        return str(bundled_ffmpeg)

    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    raise FileNotFoundError(
        "Binario 'ffmpeg.exe' non trovato. Posizionalo in 'assets/bin/ffmpeg.exe' o nel PATH di sistema."
    )


def detect_category(file_path: Path) -> str | None:
    name_lower = file_path.name.lower()
    if name_lower.endswith(".tar.gz"):
        return "Archivio"

    ext = file_path.suffix.lower()
    for category, extensions in CATEGORY_EXTENSIONS.items():
        if ext in extensions:
            return category
    return None


_OUTPUT_PATH_LOCK = threading.Lock()
_RESERVED_OUTPUT_PATHS: set[str] = set()


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path.resolve(strict=False))))


def resolve_output_path(src: Path, output_dir: Path, target_ext: str, *, reserve: bool = False) -> Path:
    clean_ext = target_ext.lower().lstrip(".")
    stem = src.stem
    if src.name.lower().endswith(".tar.gz"):
        stem = src.name[:-7]

    with _OUTPUT_PATH_LOCK:
        candidate = output_dir / f"{stem}.{clean_ext}"
        counter = 1
        while candidate.exists() or _path_key(candidate) in _RESERVED_OUTPUT_PATHS:
            candidate = output_dir / f"{stem}_{counter}.{clean_ext}"
            counter += 1
        if reserve:
            _RESERVED_OUTPUT_PATHS.add(_path_key(candidate))
        return candidate


def release_output_path(path: Path) -> None:
    with _OUTPUT_PATH_LOCK:
        _RESERVED_OUTPUT_PATHS.discard(_path_key(path))


@contextlib.contextmanager
def reserved_output_path(src: Path, output_dir: Path, target_ext: str) -> Iterator[Path]:
    """Reserve a unique output path for the duration of a conversion."""
    dst = resolve_output_path(src, output_dir, target_ext, reserve=True)
    try:
        yield dst
    finally:
        release_output_path(dst)


def format_bytes(size: int | float) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TB"