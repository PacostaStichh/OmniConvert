import os
import platform
import shutil
import stat
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Mappatura estensioni -> Categoria logica
CATEGORY_EXTENSIONS: Dict[str, List[str]] = {
    "Video": ["mp4", "mkv", "avi", "mov", "webm", "flv", "wmv", "m4v", "3gp", "ts"],
    "Audio": ["mp3", "wav", "aac", "flac", "ogg", "m4a", "opus", "wma", "aiff"],
    "Immagine": ["png", "jpg", "jpeg", "webp", "ico", "bmp", "tiff", "tif", "gif"],
    "Documento": ["pdf", "docx", "txt", "md", "markdown", "html", "htm", "xlsx", "csv", "json"],
    "Archivio": ["zip", "tar", "gz", "tgz", "bz2", "xz", "7z"],
}

# Formati di destinazione compatibili per ciascuna categoria
TARGET_FORMATS: Dict[str, List[str]] = {
    "Video": ["MP4", "MKV", "WEBM", "MOV", "AVI", "GIF", "MP3", "WAV", "AAC", "FLAC", "OGG"],
    "Audio": ["MP3", "WAV", "AAC", "FLAC", "OGG", "M4A", "OPUS"],
    "Immagine": ["PNG", "JPG", "WEBP", "ICO", "BMP", "TIFF", "GIF", "PDF"],
    "Documento": ["PDF", "DOCX", "TXT", "MD", "HTML", "XLSX", "CSV", "JSON"],
    "Archivio": ["ZIP", "TAR", "TAR.GZ", "TAR.BZ2", "TAR.XZ"],
}


def is_android() -> bool:
    """Rileva se l'applicazione è in esecuzione su ambiente Android."""
    return (
        "ANDROID_ROOT" in os.environ
        or "ANDROID_DATA" in os.environ
        or "FLET_APP_STORAGE_DATA" in os.environ
        or "android" in platform.platform().lower()
    )


def get_extension(file_path: str) -> str:
    """Restituisce l'estensione normalizzata (gestendo anche .tar.gz / .tar.bz2 / .tar.xz)."""
    lower_name = Path(file_path).name.lower()
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if lower_name.endswith(compound):
            return compound.lstrip(".")
    return Path(file_path).suffix.lower().lstrip(".")


def detect_category(file_path: str) -> str:
    """Identifica automaticamente la categoria del file in base all'estensione."""
    ext = get_extension(file_path)
    if ext in ("tar.gz", "tar.bz2", "tar.xz"):
        return "Archivio"
    for category, extensions in CATEGORY_EXTENSIONS.items():
        if ext in extensions:
            return category
    return "Sconosciuto"


def get_compatible_formats(file_path: str) -> List[str]:
    """Restituisce la lista dei formati di output validi escludendo il formato sorgente."""
    category = detect_category(file_path)
    if category == "Sconosciuto":
        return []
    src_ext = get_extension(file_path).upper()
    if src_ext == "JPEG":
        src_ext = "JPG"
    if src_ext == "TIF":
        src_ext = "TIFF"
    if src_ext == "MARKDOWN":
        src_ext = "MD"
    if src_ext == "HTM":
        src_ext = "HTML"
    if src_ext == "TGZ":
        src_ext = "TAR.GZ"

    formats = TARGET_FORMATS.get(category, [])
    # Per immagini/video consentiamo comunque di ri-codificare anche nello stesso formato
    if category in ("Video", "Audio", "Immagine"):
        return list(formats)
    return [fmt for fmt in formats if fmt != src_ext]


def format_file_size(size_bytes: int) -> str:
    """Formatta la dimensione in byte in formato leggibile (KB, MB, GB)."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    for unit in ("KB", "MB", "GB"):
        size_bytes /= 1024.0
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}"
    return f"{size_bytes:.1f} TB"


def get_app_data_dir() -> Path:
    """Restituisce la directory interna persistente dell'app su Android o Desktop."""
    for env_key in ("FLET_APP_STORAGE_DATA", "ANDROID_PRIVATE", "HOME"):
        val = os.environ.get(env_key)
        if val:
            p = Path(val)
            p.mkdir(parents=True, exist_ok=True)
            return p
    fallback = Path.cwd() / "app_data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def get_default_output_dir() -> Path:
    """
    Risolve la directory di output predefinita rispettando lo Scoped Storage Android 11+:
    1. Tenta /storage/emulated/0/Download/OmniConvert se scrivibile.
    2. Ripiega sulla directory interna persistente dell'app (app_data/OmniConvert).
    """
    if is_android():
        public_download = Path("/storage/emulated/0/Download/OmniConvert")
        try:
            public_download.mkdir(parents=True, exist_ok=True)
            probe = public_download / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return public_download
        except Exception:
            pass

        internal_out = get_app_data_dir() / "OmniConvert"
        internal_out.mkdir(parents=True, exist_ok=True)
        return internal_out

    desktop_out = Path.home() / "Downloads" / "OmniConvert"
    desktop_out.mkdir(parents=True, exist_ok=True)
    return desktop_out


def build_unique_output_path(input_path: str, target_format: str, output_dir: str) -> Path:
    """Genera un percorso di destinazione univoco evitando sovrascritture accidentali."""
    out_folder = Path(output_dir)
    out_folder.mkdir(parents=True, exist_ok=True)

    src_name = Path(input_path).name
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if src_name.lower().endswith(compound):
            stem = src_name[: -len(compound)]
            break
    else:
        stem = Path(input_path).stem

    ext = target_format.lower()
    candidate = out_folder / f"{stem}.{ext}"
    counter = 1
    while candidate.exists():
        candidate = out_folder / f"{stem}_{counter}.{ext}"
        counter += 1
    return candidate


def setup_ffmpeg_binary(assets_dir: Optional[str] = None) -> Tuple[Optional[str], str]:
    """
    Localizza o estrae il binario FFmpeg ARM64 e imposta i permessi di esecuzione.
    Ordine di ricerca:
      1. ANDROID_NATIVE_LIBRARY_DIR/libffmpeg.so (W^X-safe per Android 10+ targetSdk >= 29)
      2. Estrazione da assets/bin/ffmpeg -> app_data/bin/ffmpeg con chmod 0o755
      3. FFmpeg di sistema nel PATH (desktop / sviluppo)
    """
    # 1. Percorso librerie native Android (jniLibs/arm64-v8a/libffmpeg.so)
    native_lib_dir = os.environ.get("ANDROID_NATIVE_LIBRARY_DIR")
    if native_lib_dir:
        lib_ffmpeg = Path(native_lib_dir) / "libffmpeg.so"
        if lib_ffmpeg.is_file():
            return str(lib_ffmpeg), f"FFmpeg nativo rilevato: {lib_ffmpeg}"

    # 2. Estrazione da assets/bin/ffmpeg verso app_data/bin/ffmpeg con chmod +x
    base_assets = Path(assets_dir) if assets_dir else Path(__file__).resolve().parent / "assets"
    bundled_ffmpeg = base_assets / "bin" / "ffmpeg"
    if bundled_ffmpeg.is_file():
        target_bin_dir = get_app_data_dir() / "bin"
        target_bin_dir.mkdir(parents=True, exist_ok=True)
        target_ffmpeg = target_bin_dir / "ffmpeg"

        try:
            needs_copy = (
                not target_ffmpeg.exists()
                or target_ffmpeg.stat().st_size != bundled_ffmpeg.stat().st_size
            )
            if needs_copy:
                shutil.copy2(bundled_ffmpeg, target_ffmpeg)

            current_mode = target_ffmpeg.stat().st_mode
            target_ffmpeg.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            return str(target_ffmpeg), f"FFmpeg estratto e reso eseguibile: {target_ffmpeg}"
        except Exception as exc:
            return None, f"Errore preparazione binario FFmpeg: {exc}"

    # 3. Fallback sul PATH di sistema (Windows/Linux/macOS)
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg, f"FFmpeg di sistema rilevato: {sys_ffmpeg}"

    return None, "Binario FFmpeg non trovato (inseriscilo in assets/bin/ffmpeg o jniLibs/arm64-v8a/libffmpeg.so)."