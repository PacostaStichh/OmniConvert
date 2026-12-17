import csv
import gzip
import html
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path

import docx
import markdown
import openpyxl
import py7zr
import pymupdf
from PIL import Image, ImageOps

from utils import detect_category, get_ffmpeg_path, reserved_output_path


class ConversionError(Exception):
    pass


class ConversionCancelled(ConversionError):
    pass


@dataclass
class _ExtractedDocument:
    paragraphs: list[str]
    tables: list[list[list[str]]]
    raw_text: str
    is_tabular_only: bool = False


_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ConversionEngine:

    def convert_file(
        self,
        src: Path,
        output_dir: Path,
        target_format: str,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        self._check_cancelled(cancel_event, src)

        if not src.is_file():
            raise ConversionError(f"File sorgente non trovato: {src.name}")

        category = detect_category(src)
        if not category:
            raise ConversionError(f"Formato non supportato: {src.suffix}")

        output_dir.mkdir(parents=True, exist_ok=True)
        normalized_target = target_format.split(" ")[0].strip().upper()

        if category in ("Video", "Audio"):
            return self._convert_media(src, output_dir, normalized_target, cancel_event)
        if category == "Immagine":
            return self._convert_image(src, output_dir, normalized_target, cancel_event)
        if category == "Documento":
            return self._convert_document(src, output_dir, normalized_target, cancel_event)
        if category == "Archivio":
            return self._convert_archive(src, output_dir, normalized_target, cancel_event)

        raise ConversionError(f"Categoria non gestita: {category}")

    @staticmethod
    def _check_cancelled(cancel_event: threading.Event | None, src: Path) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise ConversionCancelled(f"Conversione annullata: {src.name}")

    @staticmethod
    def _cleanup_partial_output(dst: Path, src: Path) -> None:
        try:
            if dst.resolve(strict=False) != src.resolve(strict=False) and dst.exists():
                dst.unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def _sanitize_xml(text: str) -> str:
        return _XML_ILLEGAL_RE.sub("", text)

    @staticmethod
    def _extract_ffmpeg_error(stderr_text: str) -> str:
        lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
        if not lines:
            return "Errore sconosciuto durante l'esecuzione di FFmpeg."

        for line in reversed(lines):
            lower = line.lower()
            if lower == "conversion failed!":
                continue
            if lower.startswith("error opening output file"):
                continue
            return line

        for line in reversed(lines):
            if line.lower() != "conversion failed!":
                return line

        return lines[-1]

    # ------------------------------------------------------------------
    # Media (Video / Audio) via FFmpeg
    # ------------------------------------------------------------------
    def _convert_media(
        self,
        src: Path,
        output_dir: Path,
        target_fmt: str,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        self._check_cancelled(cancel_event, src)
        try:
            ffmpeg_bin = get_ffmpeg_path()
        except FileNotFoundError as exc:
            raise ConversionError(str(exc)) from exc

        codec_map: dict[str, list[str]] = {
            "MP4": [
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-pix_fmt", "yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-crf", "23",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
            ],
            "MKV": [
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-pix_fmt", "yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-crf", "23",
                "-c:a", "aac", "-b:a", "192k",
            ],
            "MOV": [
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-pix_fmt", "yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-crf", "23",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
            ],
            "WEBM": ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus", "-b:a", "128k"],
            "AVI": ["-c:v", "mpeg4", "-q:v", "5", "-c:a", "libmp3lame", "-b:a", "192k"],
            "GIF": ["-vf", "fps=15,scale=640:-2:flags=lanczos", "-loop", "0"],
            "MP3": ["-vn", "-c:a", "libmp3lame", "-b:a", "192k"],
            "WAV": ["-vn", "-c:a", "pcm_s16le"],
            "FLAC": ["-vn", "-c:a", "flac"],
            "AAC": ["-vn", "-c:a", "aac", "-b:a", "192k"],
            "OGG": ["-vn", "-c:a", "libvorbis", "-q:a", "5"],
            "M4A": ["-vn", "-c:a", "aac", "-b:a", "192k"],
            "OPUS": ["-vn", "-c:a", "libopus", "-b:a", "128k"],
        }

        if target_fmt not in codec_map:
            raise ConversionError(f"Formato multimediale di destinazione non supportato: {target_fmt}")

        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

        with reserved_output_path(src, output_dir, target_fmt.lower()) as dst:
            cmd = [ffmpeg_bin, "-y", "-i", str(src), *codec_map[target_fmt], str(dst)]
            process: subprocess.Popen[str] | None = None
            try:
                with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stderr_tmp:
                    process = subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=stderr_tmp,
                        creationflags=creationflags,
                    )

                    while process.poll() is None:
                        if cancel_event is not None and cancel_event.is_set():
                            process.terminate()
                            try:
                                process.wait(timeout=2.0)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait()
                            self._cleanup_partial_output(dst, src)
                            raise ConversionCancelled(f"Conversione annullata: {src.name}")
                        try:
                            process.wait(timeout=0.2)
                        except subprocess.TimeoutExpired:
                            pass

                    if cancel_event is not None and cancel_event.is_set():
                        self._cleanup_partial_output(dst, src)
                        raise ConversionCancelled(f"Conversione annullata: {src.name}")

                    stderr_tmp.seek(0)
                    stderr_text = stderr_tmp.read()

                if process.returncode != 0 or not dst.is_file():
                    self._cleanup_partial_output(dst, src)
                    detail = self._extract_ffmpeg_error(stderr_text)
                    raise ConversionError(f"FFmpeg ({src.name}): {detail}")

                return dst
            except ConversionCancelled:
                raise
            except ConversionError:
                self._cleanup_partial_output(dst, src)
                raise
            except Exception as exc:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait()
                self._cleanup_partial_output(dst, src)
                raise ConversionError(f"FFmpeg ({src.name}): {exc}") from exc

    # ------------------------------------------------------------------
    # Images via Pillow
    # ------------------------------------------------------------------
    def _convert_image(
        self,
        src: Path,
        output_dir: Path,
        target_fmt: str,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        self._check_cancelled(cancel_event, src)
        pil_format = "JPEG" if target_fmt == "JPG" else target_fmt

        with reserved_output_path(src, output_dir, target_fmt.lower()) as dst:
            try:
                with Image.open(src) as raw_img:
                    self._check_cancelled(cancel_event, src)

                    is_animated = (
                        getattr(raw_img, "is_animated", False)
                        and getattr(raw_img, "n_frames", 1) > 1
                    )
                    if is_animated and pil_format in ("GIF", "WEBP"):
                        frames: list[Image.Image] = []
                        durations: list[int] = []
                        default_duration = int(raw_img.info.get("duration", 100) or 100)
                        for frame_idx in range(raw_img.n_frames):
                            self._check_cancelled(cancel_event, src)
                            raw_img.seek(frame_idx)
                            durations.append(int(raw_img.info.get("duration", default_duration) or default_duration))
                            frames.append(raw_img.convert("RGBA"))

                        save_kwargs: dict = {
                            "save_all": True,
                            "append_images": frames[1:],
                            "duration": durations,
                            "loop": raw_img.info.get("loop", 0),
                        }
                        if pil_format == "WEBP":
                            save_kwargs["quality"] = 90
                        frames[0].save(dst, format=pil_format, **save_kwargs)
                        return dst

                    img = ImageOps.exif_transpose(raw_img)

                    if pil_format in ("JPEG", "BMP", "PDF"):
                        if img.has_transparency_data:
                            rgba = img.convert("RGBA")
                            background = Image.new("RGB", rgba.size, (255, 255, 255))
                            background.paste(rgba, mask=rgba.getchannel("A"))
                            img_to_save = background
                        else:
                            img_to_save = img.convert("RGB")
                    elif pil_format == "ICO":
                        img_to_save = img.convert("RGBA")
                        base_sizes = [(256, 256), (128, 128), (64, 64), (32, 32), (16, 16)]
                        icon_sizes = [
                            (w, h)
                            for (w, h) in base_sizes
                            if w <= img_to_save.width and h <= img_to_save.height
                        ]
                        if not icon_sizes:
                            icon_sizes = [(min(img_to_save.width, 256), min(img_to_save.height, 256))]
                        img_to_save.save(dst, format="ICO", sizes=icon_sizes)
                        return dst
                    elif pil_format == "PNG":
                        if img.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "I;16", "I;16B", "I;16L"}:
                            img_to_save = img.convert("RGBA" if img.has_transparency_data else "RGB")
                        else:
                            img_to_save = img
                    elif pil_format == "GIF":
                        if img.mode not in {"1", "L", "P", "RGB", "RGBA"}:
                            img_to_save = img.convert("RGBA" if img.has_transparency_data else "RGB")
                        else:
                            img_to_save = img
                    elif pil_format == "WEBP":
                        if img.mode not in {"RGB", "RGBA"}:
                            img_to_save = img.convert("RGBA" if img.has_transparency_data else "RGB")
                        else:
                            img_to_save = img
                    elif pil_format == "TIFF":
                        if img.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "CMYK", "I;16", "F"}:
                            img_to_save = img.convert("RGBA" if img.has_transparency_data else "RGB")
                        else:
                            img_to_save = img
                    else:
                        raise ConversionError(f"Formato immagine di destinazione non supportato: {target_fmt}")

                    save_kwargs = {}
                    if pil_format == "JPEG":
                        save_kwargs = {"quality": 92, "optimize": True}
                    elif pil_format == "WEBP":
                        save_kwargs = {"quality": 90}

                    img_to_save.save(dst, format=pil_format, **save_kwargs)
                return dst
            except ConversionCancelled:
                self._cleanup_partial_output(dst, src)
                raise
            except ConversionError:
                self._cleanup_partial_output(dst, src)
                raise
            except Exception as exc:
                self._cleanup_partial_output(dst, src)
                raise ConversionError(f"Errore immagine ({src.name}): {exc}") from exc

    # ------------------------------------------------------------------
    # Documents (PDF, DOCX, TXT, MD, HTML, CSV, XLSX)
    # ------------------------------------------------------------------
    def _convert_document(
        self,
        src: Path,
        output_dir: Path,
        target_fmt: str,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        self._check_cancelled(cancel_event, src)
        src_ext = src.suffix.lower()

        with reserved_output_path(src, output_dir, target_fmt.lower()) as dst:
            try:
                extracted = self._extract_document_data(src, src_ext)
                self._check_cancelled(cancel_event, src)

                if target_fmt == "TXT":
                    dst.write_text(extracted.raw_text, encoding="utf-8")

                elif target_fmt == "MD":
                    if src_ext == ".md":
                        md_output = extracted.raw_text
                    else:
                        md_parts: list[str] = []
                        if not extracted.is_tabular_only:
                            para_text = "\n\n".join(p for p in extracted.paragraphs if p.strip())
                            if para_text:
                                md_parts.append(para_text)
                        for table_rows in extracted.tables:
                            md_table = self._rows_to_markdown(table_rows)
                            if md_table:
                                md_parts.append(md_table)
                        md_output = "\n\n".join(md_parts)
                    dst.write_text(md_output, encoding="utf-8")

                elif target_fmt == "HTML":
                    html_doc = self._build_html_document(src.stem, extracted, src_ext)
                    dst.write_text(html_doc, encoding="utf-8")

                elif target_fmt == "DOCX":
                    doc = docx.Document()
                    if not extracted.is_tabular_only:
                        para_lines = (
                            extracted.raw_text.splitlines()
                            if not extracted.tables
                            else extracted.paragraphs
                        )
                        for paragraph in para_lines:
                            doc.add_paragraph(self._sanitize_xml(paragraph))
                    for table_rows in extracted.tables:
                        col_count = max((len(r) for r in table_rows), default=0)
                        if col_count == 0:
                            continue
                        table = doc.add_table(rows=len(table_rows), cols=col_count)
                        table.style = "Table Grid"
                        for r_idx, row in enumerate(table_rows):
                            for c_idx, val in enumerate(row):
                                table.cell(r_idx, c_idx).text = self._sanitize_xml(str(val))
                    doc.save(str(dst))

                elif target_fmt == "PDF":
                    html_doc = self._build_html_document(src.stem, extracted, src_ext)
                    self._render_html_to_pdf(html_doc, dst)

                elif target_fmt == "CSV":
                    flat_rows = [row for table in extracted.tables for row in table]
                    table_rows = (
                        flat_rows
                        if flat_rows
                        else [[line] for line in extracted.raw_text.splitlines() if line.strip()]
                    )
                    with dst.open("w", newline="", encoding="utf-8-sig") as f:
                        writer = csv.writer(f)
                        writer.writerows(table_rows)

                elif target_fmt == "XLSX":
                    wb = openpyxl.Workbook()
                    try:
                        ws = wb.active
                        ws.title = "Dati Convertiti"
                        flat_rows = [row for table in extracted.tables for row in table]
                        table_rows = (
                            flat_rows
                            if flat_rows
                            else [[line] for line in extracted.raw_text.splitlines() if line.strip()]
                        )
                        for row in table_rows:
                            ws.append([self._sanitize_xml(str(cell)) for cell in row])
                        wb.save(str(dst))
                    finally:
                        wb.close()

                else:
                    raise ConversionError(f"Formato documento di destinazione non supportato: {target_fmt}")

                return dst
            except ConversionCancelled:
                self._cleanup_partial_output(dst, src)
                raise
            except ConversionError:
                self._cleanup_partial_output(dst, src)
                raise
            except Exception as exc:
                self._cleanup_partial_output(dst, src)
                raise ConversionError(f"Errore documento ({src.name}): {exc}") from exc

    def _extract_document_data(self, src: Path, src_ext: str) -> _ExtractedDocument:
        if src_ext == ".pdf":
            pages_text: list[str] = []
            with pymupdf.open(str(src)) as pdf_doc:
                for page in pdf_doc:
                    pages_text.append(page.get_text("text"))
            raw_text = "\n\n".join(pages_text).strip()
            return _ExtractedDocument(
                paragraphs=raw_text.splitlines(),
                tables=[],
                raw_text=raw_text,
                is_tabular_only=False,
            )

        if src_ext == ".docx":
            doc = docx.Document(str(src))
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            tables: list[list[list[str]]] = []
            for table in doc.tables:
                table_rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
                if table_rows:
                    tables.append(table_rows)

            text_parts: list[str] = []
            if paragraphs:
                text_parts.append("\n".join(paragraphs))
            for table_rows in tables:
                text_parts.append("\n".join(" | ".join(r) for r in table_rows))

            return _ExtractedDocument(
                paragraphs=paragraphs,
                tables=tables,
                raw_text="\n\n".join(text_parts),
                is_tabular_only=(not paragraphs and bool(tables)),
            )

        if src_ext in (".txt", ".md"):
            content = src.read_text(encoding="utf-8", errors="replace")
            return _ExtractedDocument(
                paragraphs=content.splitlines(),
                tables=[],
                raw_text=content,
                is_tabular_only=False,
            )

        if src_ext in (".html", ".htm"):
            raw_html = src.read_text(encoding="utf-8", errors="replace")
            no_script = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", raw_html, flags=re.DOTALL | re.IGNORECASE)
            stripped = re.sub(r"<[^>]+>", "\n", no_script)
            paragraphs = [line.strip() for line in html.unescape(stripped).splitlines() if line.strip()]
            return _ExtractedDocument(
                paragraphs=paragraphs,
                tables=[],
                raw_text="\n".join(paragraphs),
                is_tabular_only=False,
            )

        if src_ext == ".csv":
            with src.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
                rows = list(csv.reader(f))
            text = "\n".join(", ".join(r) for r in rows)
            return _ExtractedDocument(
                paragraphs=[],
                tables=[rows] if rows else [],
                raw_text=text,
                is_tabular_only=True,
            )

        if src_ext == ".xlsx":
            wb = openpyxl.load_workbook(str(src), data_only=True)
            try:
                ws = wb.active
                if ws is not None:
                    rows = [
                        ["" if cell is None else str(cell) for cell in row]
                        for row in ws.iter_rows(values_only=True)
                    ]
                else:
                    rows = []
            finally:
                wb.close()
            text = "\n".join(", ".join(r) for r in rows)
            return _ExtractedDocument(
                paragraphs=[],
                tables=[rows] if rows else [],
                raw_text=text,
                is_tabular_only=True,
            )

        raise ConversionError(f"Estensione sorgente non supportata: {src_ext}")

    @staticmethod
    def _rows_to_markdown(rows: list[list[str]]) -> str:
        col_count = max((len(r) for r in rows), default=0)
        if col_count == 0:
            return ""
        padded = [r + [""] * (col_count - len(r)) for r in rows]

        def _esc(cell: str) -> str:
            return str(cell).replace("|", "\\|").replace("\n", " ")

        header = "| " + " | ".join(_esc(cell) for cell in padded[0]) + " |"
        separator = "| " + " | ".join("---" for _ in range(col_count)) + " |"
        body = ["| " + " | ".join(_esc(cell) for cell in r) + " |" for r in padded[1:]]
        return "\n".join([header, separator, *body])

    @staticmethod
    def _build_html_document(title: str, extracted: _ExtractedDocument, src_ext: str) -> str:
        if src_ext == ".md":
            body_html = markdown.markdown(extracted.raw_text, extensions=["tables", "fenced_code"])
        else:
            parts: list[str] = []
            if not extracted.is_tabular_only:
                for line in extracted.paragraphs:
                    if line.strip():
                        parts.append(f"<p>{html.escape(line)}</p>")

            for table_rows in extracted.tables:
                col_count = max((len(r) for r in table_rows), default=0)
                if col_count == 0:
                    continue
                tr_list: list[str] = []
                for idx, row in enumerate(table_rows):
                    padded = row + [""] * (col_count - len(row))
                    tag = "th" if idx == 0 else "td"
                    cells = "".join(f"<{tag}>{html.escape(str(c))}</{tag}>" for c in padded)
                    tr_list.append(f"<tr>{cells}</tr>")
                parts.append(f"<table>{''.join(tr_list)}</table>")

            body_html = "".join(parts) or "<p></p>"

        return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 11pt; line-height: 1.5; color: #1a1a1a; word-wrap: break-word; overflow-wrap: break-word; }}
  p {{ margin: 0 0 8pt 0; }}
  table {{ border-collapse: collapse; width: 100%; margin: 10pt 0; }}
  th, td {{ border: 1px solid #cccccc; padding: 6pt 8pt; text-align: left; word-wrap: break-word; overflow-wrap: break-word; }}
  th {{ background-color: #f0f2f5; font-weight: bold; }}
  pre, code {{ font-family: Consolas, monospace; background: #f4f4f4; padding: 2pt 4pt; }}
</style>
</head>
<body>
{body_html}
</body>
</html>"""

    @staticmethod
    def _render_html_to_pdf(html_content: str, dst: Path) -> None:
        story = pymupdf.Story(html=html_content)
        mediabox = pymupdf.paper_rect("a4")
        where = mediabox + (36, 36, -36, -36)
        max_pages = 5000
        with pymupdf.DocumentWriter(str(dst)) as writer:
            more = True
            pages = 0
            while more and pages < max_pages:
                device = writer.begin_page(mediabox)
                more, _ = story.place(where)
                story.draw(device, None)
                writer.end_page()
                pages += 1

    # ------------------------------------------------------------------
    # Archives (ZIP, TAR, TAR.GZ, TGZ, GZ, 7Z)
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_archive_members(names: list[str], extract_dir: Path) -> None:
        extract_root = extract_dir.resolve()
        for member_name in names:
            clean_name = member_name.replace("\\", "/")
            if clean_name.startswith("/") or (len(clean_name) > 1 and clean_name[1] == ":"):
                raise ConversionError(f"Percorso non sicuro nell'archivio: {member_name}")
            resolved = (extract_root / clean_name).resolve()
            if not resolved.is_relative_to(extract_root):
                raise ConversionError(f"Percorso non sicuro nell'archivio: {member_name}")

    def _convert_archive(
        self,
        src: Path,
        output_dir: Path,
        target_fmt: str,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        self._check_cancelled(cancel_event, src)
        ext_map = {"ZIP": "zip", "TAR": "tar", "TAR.GZ": "tar.gz", "7Z": "7z"}
        if target_fmt not in ext_map:
            raise ConversionError(f"Formato archivio di destinazione non supportato: {target_fmt}")
        out_ext = ext_map[target_fmt]
        name_lower = src.name.lower()

        with reserved_output_path(src, output_dir, out_ext) as dst:
            try:
                with tempfile.TemporaryDirectory() as tmp_dir:
                    extract_dir = Path(tmp_dir)

                    if name_lower.endswith(".zip"):
                        with zipfile.ZipFile(src, "r") as zf:
                            self._validate_archive_members(zf.namelist(), extract_dir)
                            zf.extractall(extract_dir)
                    elif name_lower.endswith((".tar", ".tar.gz", ".tgz")):
                        with tarfile.open(src, "r:*") as tf:
                            tf.extractall(extract_dir, filter="data")
                    elif name_lower.endswith(".gz"):
                        try:
                            with tarfile.open(src, "r:*") as tf:
                                tf.extractall(extract_dir, filter="data")
                        except tarfile.ReadError:
                            inner_name = Path(src.stem).name or "decompressed"
                            with gzip.open(src, "rb") as gf, (extract_dir / inner_name).open("wb") as out_f:
                                shutil.copyfileobj(gf, out_f)
                    elif name_lower.endswith(".7z"):
                        with py7zr.SevenZipFile(src, mode="r") as sz:
                            self._validate_archive_members(sz.getnames(), extract_dir)
                            sz.extractall(path=extract_dir)
                    else:
                        raise ConversionError(f"Formato archivio sorgente non supportato: {src.name}")

                    self._check_cancelled(cancel_event, src)

                    if target_fmt == "ZIP":
                        with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                            for item in extract_dir.rglob("*"):
                                self._check_cancelled(cancel_event, src)
                                rel = item.relative_to(extract_dir).as_posix()
                                if item.is_file():
                                    zf.write(item, rel)
                                elif item.is_dir() and not any(item.iterdir()):
                                    zf.writestr(rel.rstrip("/") + "/", "")

                    elif target_fmt == "TAR":
                        with tarfile.open(dst, "w") as tf:
                            for item in extract_dir.iterdir():
                                self._check_cancelled(cancel_event, src)
                                tf.add(item, arcname=item.name)

                    elif target_fmt == "TAR.GZ":
                        with tarfile.open(dst, "w:gz") as tf:
                            for item in extract_dir.iterdir():
                                self._check_cancelled(cancel_event, src)
                                tf.add(item, arcname=item.name)

                    elif target_fmt == "7Z":
                        with py7zr.SevenZipFile(dst, mode="w") as sz:
                            for item in extract_dir.rglob("*"):
                                self._check_cancelled(cancel_event, src)
                                if item.is_file() or (item.is_dir() and not any(item.iterdir())):
                                    sz.write(item, arcname=item.relative_to(extract_dir).as_posix())

                return dst
            except ConversionCancelled:
                self._cleanup_partial_output(dst, src)
                raise
            except ConversionError:
                self._cleanup_partial_output(dst, src)
                raise
            except Exception as exc:
                self._cleanup_partial_output(dst, src)
                raise ConversionError(f"Errore archivio ({src.name}): {exc}") from exc
