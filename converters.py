import csv
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, List, Optional
from xml.sax.saxutils import escape as xml_escape

import docx
import markdown
import openpyxl
from PIL import Image, ImageSequence
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from utils import (
    build_unique_output_path,
    detect_category,
    get_extension,
    setup_ffmpeg_binary,
)

try:
    import py7zr  # Opzionale: disponibile se compilato per l'architettura target
except ImportError:
    py7zr = None

ProgressCallback = Callable[[float, str], None]


class ConversionError(Exception):
    """Eccezione dedicata agli errori di conversione file."""


class ConversionEngine:
    """Motore unificato di conversione file ottimizzato per Android ARM64."""

    def __init__(self, assets_dir: Optional[str] = None) -> None:
        self.ffmpeg_path, self.ffmpeg_status = setup_ffmpeg_binary(assets_dir)
        self._cancel_requested = False
        self._active_process: Optional[subprocess.Popen] = None

    def request_cancel(self) -> None:
        """Richiede l'interruzione cooperativa della conversione corrente."""
        self._cancel_requested = True
        if self._active_process and self._active_process.poll() is None:
            try:
                self._active_process.terminate()
            except Exception:
                pass

    def reset_cancel(self) -> None:
        self._cancel_requested = False
        self._active_process = None

    def convert_file(
        self,
        input_path: str,
        target_format: str,
        output_dir: str,
        on_progress: Optional[ProgressCallback] = None,
    ) -> str:
        """Smista la conversione al motore appropriato e restituisce il percorso del file creato."""
        if self._cancel_requested:
            raise ConversionError("Operazione annullata dall'utente.")

        src = Path(input_path)
        if not src.is_file():
            raise ConversionError(f"File sorgente non trovato: {input_path}")

        category = detect_category(input_path)
        target_fmt = target_format.strip().upper()
        output_path = build_unique_output_path(input_path, target_fmt, output_dir)

        if on_progress:
            on_progress(0.05, f"Avvio conversione [{category}] -> {target_fmt}...")

        if category == "Immagine":
            self._convert_image(src, output_path, target_fmt, on_progress)
        elif category == "Documento":
            self._convert_document(src, output_path, target_fmt, on_progress)
        elif category == "Archivio":
            self._convert_archive(src, output_path, target_fmt, on_progress)
        elif category in ("Video", "Audio"):
            self._convert_media(src, output_path, target_fmt, category, on_progress)
        else:
            raise ConversionError(f"Formato file non supportato: {src.suffix}")

        if on_progress:
            on_progress(1.0, f"Completato: {output_path.name}")

        return str(output_path)

    # -------------------------------------------------------------------------
    # 1. MOTORE IMMAGINI (Pillow)
    # -------------------------------------------------------------------------
    def _convert_image(
        self,
        src: Path,
        dst: Path,
        target_fmt: str,
        on_progress: Optional[ProgressCallback],
    ) -> None:
        try:
            with Image.open(src) as img:
                if on_progress:
                    on_progress(0.35, "Elaborazione raster e profili colore...")

                # Gestione GIF animata -> GIF animata
                if target_fmt == "GIF" and getattr(img, "is_animated", False):
                    frames = [frame.copy().convert("RGBA") for frame in ImageSequence.Iterator(img)]
                    duration = img.info.get("duration", 80)
                    frames[0].save(
                        dst,
                        format="GIF",
                        save_all=True,
                        append_images=frames[1:],
                        duration=duration,
                        loop=0,
                    )
                    return

                # Formati che non supportano canale Alpha (trasparenza)
                if target_fmt in ("JPG", "JPEG", "PDF", "BMP"):
                    if img.mode in ("RGBA", "LA", "P"):
                        rgba = img.convert("RGBA")
                        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                        working_img = Image.alpha_composite(white_bg, rgba).convert("RGB")
                    else:
                        working_img = img.convert("RGB")
                else:
                    working_img = img.convert("RGBA") if img.mode == "P" else img.copy()

                if on_progress:
                    on_progress(0.75, f"Salvataggio immagine in {target_fmt}...")

                if target_fmt in ("JPG", "JPEG"):
                    working_img.save(dst, format="JPEG", quality=92, optimize=True)
                elif target_fmt == "WEBP":
                    working_img.save(dst, format="WEBP", quality=90, method=4)
                elif target_fmt == "ICO":
                    ico_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
                    working_img.save(dst, format="ICO", sizes=ico_sizes)
                elif target_fmt == "PDF":
                    working_img.save(dst, format="PDF", resolution=150.0)
                else:
                    working_img.save(dst, format=target_fmt)
        except Exception as exc:
            raise ConversionError(f"Errore conversione immagine: {exc}") from exc

    # -------------------------------------------------------------------------
    # 2. MOTORE DOCUMENTI & TABELLE (Pure Python: docx, openpyxl, pypdf, reportlab)
    # -------------------------------------------------------------------------
    def _convert_document(
        self,
        src: Path,
        dst: Path,
        target_fmt: str,
        on_progress: Optional[ProgressCallback],
    ) -> None:
        src_ext = get_extension(str(src))
        try:
            if on_progress:
                on_progress(0.25, "Estrazione struttura documento...")

            # Caso tabellare: XLSX <-> CSV / JSON / TXT / PDF
            if src_ext in ("xlsx", "csv"):
                rows = self._read_tabular_rows(src, src_ext)
                if on_progress:
                    on_progress(0.65, f"Esportazione tabella in {target_fmt}...")

                if target_fmt == "CSV":
                    with open(dst, "w", newline="", encoding="utf-8") as f:
                        writer = csv.writer(f)
                        writer.writerows(rows)
                    return

                if target_fmt == "XLSX":
                    wb = openpyxl.Workbook()
                    ws = wb.active
                    ws.title = "Foglio1"
                    for r in rows:
                        ws.append(r)
                    wb.save(dst)
                    return

                if target_fmt == "JSON":
                    headers = rows[0] if rows else []
                    data_rows = rows[1:] if len(rows) > 1 else []
                    records = [
                        {
                            str(headers[i] if i < len(headers) and headers[i] else f"col_{i+1}"): (
                                row[i] if i < len(row) else ""
                            )
                            for i in range(max(len(headers), len(row)))
                        }
                        for row in data_rows
                    ]
                    dst.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
                    return

                if target_fmt == "PDF":
                    self._render_table_to_pdf(rows, dst, title=src.stem)
                    return

                # Fallback testuale (TXT / MD / HTML / DOCX)
                plain_text = "\n".join("\t".join(str(c) for c in r) for r in rows)
                self._write_text_document(plain_text, dst, target_fmt, title=src.stem)
                return

            # Caso testuale / strutturato: PDF, DOCX, TXT, MD, HTML, JSON
            text_content = self._extract_document_text(src, src_ext)
            if on_progress:
                on_progress(0.65, f"Generazione documento {target_fmt}...")

            if target_fmt in ("XLSX", "CSV"):
                lines = [[line] for line in text_content.splitlines() if line.strip()]
                if target_fmt == "CSV":
                    with open(dst, "w", newline="", encoding="utf-8") as f:
                        csv.writer(f).writerows(lines)
                else:
                    wb = openpyxl.Workbook()
                    ws = wb.active
                    for row in lines:
                        ws.append(row)
                    wb.save(dst)
                return

            self._write_text_document(text_content, dst, target_fmt, title=src.stem)

        except ConversionError:
            raise
        except Exception as exc:
            raise ConversionError(f"Errore conversione documento: {exc}") from exc

    def _read_tabular_rows(self, src: Path, src_ext: str) -> List[List[str]]:
        if src_ext == "csv":
            with open(src, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
                return [[str(cell) for cell in row] for row in csv.reader(f)]
        wb = openpyxl.load_workbook(src, data_only=True)
        ws = wb.active
        rows: List[List[str]] = []
        for row in ws.iter_rows(values_only=True):
            rows.append(["" if cell is None else str(cell) for cell in row])
        return rows

    def _extract_document_text(self, src: Path, src_ext: str) -> str:
        if src_ext == "pdf":
            reader = PdfReader(str(src))
            pages_text = []
            for idx, page in enumerate(reader.pages, start=1):
                extracted = page.extract_text() or ""
                pages_text.append(extracted.strip())
            return "\n\n".join(p for p in pages_text if p)

        if src_ext == "docx":
            doc = docx.Document(str(src))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            return "\n\n".join(parts)

        if src_ext in ("html", "htm"):
            raw = src.read_text(encoding="utf-8", errors="replace")
            cleaned = re.sub(r"<style[^>]*>.*?</style>", "", raw, flags=re.DOTALL | re.IGNORECASE)
            cleaned = re.sub(r"<script[^>]*>.*?</script>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
            cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"</p>|</div>|</h[1-6]>|</li>", "\n", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"<[^>]+>", "", cleaned)
            return re.sub(r"\n{3,}", "\n\n", cleaned).strip()

        return src.read_text(encoding="utf-8", errors="replace")

    def _write_text_document(self, text: str, dst: Path, target_fmt: str, title: str) -> None:
        if target_fmt in ("TXT", "MD"):
            dst.write_text(text, encoding="utf-8")
            return

        if target_fmt == "HTML":
            html_body = markdown.markdown(text, extensions=["tables", "fenced_code"])
            full_html = (
                "<!DOCTYPE html>\n<html lang='it'>\n<head>\n"
                "<meta charset='utf-8'>\n"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>\n"
                f"<title>{xml_escape(title)}</title>\n"
                "<style>body{font-family:sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;line-height:1.6;}</style>\n"
                f"</head>\n<body>\n{html_body}\n</body>\n</html>"
            )
            dst.write_text(full_html, encoding="utf-8")
            return

        if target_fmt == "DOCX":
            doc = docx.Document()
            doc.add_heading(title, level=1)
            for block in text.split("\n\n"):
                if block.strip():
                    doc.add_paragraph(block.strip())
            doc.save(str(dst))
            return

        if target_fmt == "PDF":
            self._render_text_to_pdf(text, dst, title=title)
            return

        if target_fmt == "JSON":
            payload = {
                "title": title,
                "paragraphs": [p.strip() for p in text.split("\n\n") if p.strip()],
            }
            dst.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return

        raise ConversionError(f"Formato documento di destinazione non gestito: {target_fmt}")

    def _render_text_to_pdf(self, text: str, dst: Path, title: str) -> None:
        pdf = SimpleDocTemplate(
            str(dst),
            pagesize=A4,
            leftMargin=18 * mm,
            rightMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
            title=title,
        )
        styles = getSampleStyleSheet()
        body_style = ParagraphStyle(
            "OmniBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10.5,
            leading=15,
            spaceAfter=8,
        )
        story = [Paragraph(xml_escape(title), styles["Title"]), Spacer(1, 6 * mm)]
        paragraphs = text.split("\n\n") if "\n\n" in text else text.splitlines()
        for para in paragraphs:
            clean = para.strip()
            if clean:
                safe_html = xml_escape(clean).replace("\n", "<br/>")
                story.append(Paragraph(safe_html, body_style))
        if len(story) == 2:
            story.append(Paragraph("(Documento vuoto)", body_style))
        pdf.build(story)

    def _render_table_to_pdf(self, rows: List[List[str]], dst: Path, title: str) -> None:
        pdf = SimpleDocTemplate(
            str(dst),
            pagesize=A4,
            leftMargin=12 * mm,
            rightMargin=12 * mm,
            topMargin=15 * mm,
            bottomMargin=15 * mm,
            title=title,
        )
        styles = getSampleStyleSheet()
        story = [Paragraph(xml_escape(title), styles["Title"]), Spacer(1, 5 * mm)]

        if not rows:
            story.append(Paragraph("(Tabella vuota)", styles["Normal"]))
            pdf.build(story)
            return

        # Limita larghezza colonne per evitare overflow su pagina mobile/A4
        max_cols = max(len(r) for r in rows)
        normalized = [
            [r[c][:60] if c < len(r) else "" for c in range(max_cols)]
            for r in rows[:500]
        ]
        table = Table(normalized, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ]
            )
        )
        story.append(table)
        pdf.build(story)

    # -------------------------------------------------------------------------
    # 3. MOTORE ARCHIVI (zipfile, tarfile, py7zr opzionale)
    # -------------------------------------------------------------------------
    def _convert_archive(
        self,
        src: Path,
        dst: Path,
        target_fmt: str,
        on_progress: Optional[ProgressCallback],
    ) -> None:
        src_ext = get_extension(str(src))
        with tempfile.TemporaryDirectory(prefix="omniconvert_arc_") as tmp_dir:
            extract_dir = Path(tmp_dir)
            if on_progress:
                on_progress(0.25, "Estrazione archivio sorgente in area temporanea...")

            self._extract_archive_safely(src, src_ext, extract_dir)

            if on_progress:
                on_progress(0.65, f"Ricompressione archivio in {target_fmt}...")

            if target_fmt == "ZIP":
                with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                    for item in extract_dir.rglob("*"):
                        if item.is_file():
                            zf.write(item, item.relative_to(extract_dir))
                return

            tar_modes = {
                "TAR": "w",
                "TAR.GZ": "w:gz",
                "TAR.BZ2": "w:bz2",
                "TAR.XZ": "w:xz",
            }
            if target_fmt in tar_modes:
                with tarfile.open(dst, tar_modes[target_fmt]) as tf:
                    for item in extract_dir.iterdir():
                        tf.add(item, arcname=item.name)
                return

            raise ConversionError(f"Formato archivio di output non supportato: {target_fmt}")

    def _extract_archive_safely(self, src: Path, src_ext: str, extract_dir: Path) -> None:
        base_resolved = extract_dir.resolve()

        def _is_safe_member(member_name: str) -> bool:
            target = (extract_dir / member_name).resolve()
            return str(target).startswith(str(base_resolved))

        if src_ext == "zip":
            with zipfile.ZipFile(src, "r") as zf:
                for member in zf.namelist():
                    if not _is_safe_member(member):
                        raise ConversionError(f"Percorso non sicuro rilevato nello ZIP: {member}")
                zf.extractall(extract_dir)
            return

        if src_ext in ("tar", "gz", "tgz", "bz2", "xz", "tar.gz", "tar.bz2", "tar.xz"):
            with tarfile.open(src, "r:*") as tf:
                for member in tf.getmembers():
                    if not _is_safe_member(member.name):
                        raise ConversionError(f"Percorso non sicuro rilevato nel TAR: {member.name}")
                tf.extractall(extract_dir)
            return

        if src_ext == "7z":
            if py7zr is None:
                raise ConversionError(
                    "I file .7z richiedono librerie native non incluse nella build ARM64. "
                    "Usa archivi .zip, .tar, .tar.gz, .tar.bz2 o .tar.xz."
                )
            with py7zr.SevenZipFile(src, mode="r") as archive:
                archive.extractall(path=extract_dir)
            return

        raise ConversionError(f"Formato archivio sorgente non supportato: {src_ext}")

    # -------------------------------------------------------------------------
    # 4. MOTORE AUDIO / VIDEO (FFmpeg statico ARM64 senza flag Windows)
    # -------------------------------------------------------------------------
    def _convert_media(
        self,
        src: Path,
        dst: Path,
        target_fmt: str,
        category: str,
        on_progress: Optional[ProgressCallback],
    ) -> None:
        if not self.ffmpeg_path or not os.path.isfile(self.ffmpeg_path):
            raise ConversionError(
                "FFmpeg ARM64 non disponibile. Verifica che il binario sia presente in "
                "assets/bin/ffmpeg o jniLibs/arm64-v8a/libffmpeg.so."
            )

        cmd = self._build_ffmpeg_command(src, dst, target_fmt, category)
        duration_sec = self._probe_media_duration(src)
        time_pattern = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")

        try:
            # Nessun flag Windows (CREATE_NO_WINDOW rimosso per compatibilità POSIX/Android)
            self._active_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

            stderr_tail: List[str] = []
            assert self._active_process.stderr is not None

            for line in self._active_process.stderr:
                if self._cancel_requested:
                    self._active_process.terminate()
                    raise ConversionError("Conversione multimediale annullata.")

                stripped = line.strip()
                if stripped:
                    stderr_tail.append(stripped)
                    if len(stderr_tail) > 15:
                        stderr_tail.pop(0)

                if on_progress and duration_sec and duration_sec > 0:
                    match = time_pattern.search(stripped)
                    if match:
                        hours = float(match.group(1))
                        minutes = float(match.group(2))
                        seconds = float(match.group(3))
                        elapsed = hours * 3600.0 + minutes * 60.0 + seconds
                        ratio = min(0.95, max(0.10, elapsed / duration_sec))
                        on_progress(ratio, f"Codifica FFmpeg in corso ({int(ratio * 100)}%)...")

            return_code = self._active_process.wait()
            if return_code != 0:
                detail = "\n".join(stderr_tail[-4:]) if stderr_tail else "Errore sconosciuto FFmpeg"
                raise ConversionError(f"FFmpeg ha restituito codice {return_code}:\n{detail}")

        except ConversionError:
            raise
        except PermissionError as exc:
            raise ConversionError(
                "Permesso di esecuzione negato su FFmpeg (Android 10+ W^X). "
                "Assicurati di pacchettizzare il binario come jniLibs/arm64-v8a/libffmpeg.so."
            ) from exc
        except Exception as exc:
            raise ConversionError(f"Errore esecuzione FFmpeg: {exc}") from exc
        finally:
            self._active_process = None

    def _probe_media_duration(self, src: Path) -> Optional[float]:
        """Stima la durata totale in secondi tramite ffmpeg -i per la barra di avanzamento."""
        if not self.ffmpeg_path:
            return None
        try:
            proc = subprocess.run(
                [self.ffmpeg_path, "-hide_banner", "-i", str(src)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
            if match:
                return (
                    float(match.group(1)) * 3600.0
                    + float(match.group(2)) * 60.0
                    + float(match.group(3))
                )
        except Exception:
            pass
        return None

    def _build_ffmpeg_command(
        self, src: Path, dst: Path, target_fmt: str, category: str
    ) -> List[str]:
        base = [self.ffmpeg_path, "-y", "-hide_banner", "-i", str(src)]

        # Conversione Video -> GIF animata ad alta qualità
        if target_fmt == "GIF":
            return base + [
                "-vf",
                "fps=12,scale=480:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse",
                "-loop",
                "0",
                str(dst),
            ]

        # Formati solo Audio (o estrazione traccia audio da Video)
        audio_codecs = {
            "MP3": ["-vn", "-c:a", "libmp3lame", "-q:a", "2"],
            "WAV": ["-vn", "-c:a", "pcm_s16le"],
            "AAC": ["-vn", "-c:a", "aac", "-b:a", "192k"],
            "M4A": ["-vn", "-c:a", "aac", "-b:a", "192k"],
            "FLAC": ["-vn", "-c:a", "flac"],
            "OGG": ["-vn", "-c:a", "libvorbis", "-q:a", "5"],
            "OPUS": ["-vn", "-c:a", "libopus", "-b:a", "128k"],
        }
        if target_fmt in audio_codecs:
            return base + audio_codecs[target_fmt] + [str(dst)]

        # Formati Video standard ottimizzati per ARM64 (preset fast per efficienza energetica mobile)
        video_codecs = {
            "MP4": ["-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"],
            "MKV": ["-c:v", "libx264", "-preset", "fast", "-crf", "23", "-c:a", "aac", "-b:a", "160k"],
            "MOV": ["-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k"],
            "WEBM": ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-deadline", "realtime", "-cpu-used", "4", "-c:a", "libopus", "-b:a", "128k"],
            "AVI": ["-c:v", "mpeg4", "-q:v", "5", "-c:a", "libmp3lame", "-q:a", "3"],
        }
        if target_fmt in video_codecs:
            return base + video_codecs[target_fmt] + [str(dst)]

        if category == "Video":
            return base + ["-c:v", "libx264", "-preset", "fast", "-crf", "23", str(dst)]
        return base + [str(dst)]