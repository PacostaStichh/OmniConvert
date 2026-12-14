import csv
import html
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

import docx
import fitz           
import markdown
import openpyxl
import py7zr
from PIL import Image

from utils import detect_category, get_ffmpeg_path, resolve_output_path


class ConversionError(Exception):
    pass

class ConversionEngine:

    def convert_file(self, src: Path, output_dir: Path, target_format: str) -> Path:
        if not src.is_file():
            raise ConversionError(f"File sorgente non trovato: {src.name}")

        category = detect_category(src)
        if not category:
            raise ConversionError(f"Formato non supportato: {src.suffix}")

        output_dir.mkdir(parents=True, exist_ok=True)
        normalized_target = target_format.split(" ")[0].strip().upper()

        if category in ("Video", "Audio"):
            return self._convert_media(src, output_dir, normalized_target)
        if category == "Immagine":
            return self._convert_image(src, output_dir, normalized_target)
        if category == "Documento":
            return self._convert_document(src, output_dir, normalized_target)
        if category == "Archivio":
            return self._convert_archive(src, output_dir, normalized_target)

        raise ConversionError(f"Categoria non gestita: {category}")

                                                                               
                                        
                                                                               
    def _convert_media(self, src: Path, output_dir: Path, target_fmt: str) -> Path:
        try:
            ffmpeg_bin = get_ffmpeg_path()
        except FileNotFoundError as exc:
            raise ConversionError(str(exc)) from exc

        dst = resolve_output_path(src, output_dir, target_fmt.lower())
        cmd = [ffmpeg_bin, "-y", "-i", str(src)]

        codec_map: dict[str, list[str]] = {
            "MP4": ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-b:a", "192k"],
            "MKV": ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-b:a", "192k"],
            "MOV": ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-b:a", "192k"],
            "WEBM": ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus", "-b:a", "128k"],
            "AVI": ["-c:v", "mpeg4", "-q:v", "5", "-c:a", "libmp3lame", "-b:a", "192k"],
            "GIF": ["-vf", "fps=15,scale=640:-1:flags=lanczos", "-loop", "0"],
            "MP3": ["-vn", "-c:a", "libmp3lame", "-b:a", "192k"],
            "WAV": ["-vn", "-c:a", "pcm_s16le"],
            "FLAC": ["-vn", "-c:a", "flac"],
            "AAC": ["-vn", "-c:a", "aac", "-b:a", "192k"],
            "OGG": ["-vn", "-c:a", "libvorbis", "-q:a", "5"],
            "M4A": ["-vn", "-c:a", "aac", "-b:a", "192k"],
            "OPUS": ["-vn", "-c:a", "libopus", "-b:a", "128k"],
        }

        cmd.extend(codec_map.get(target_fmt, []))
        cmd.append(str(dst))

        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        process = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )

        if process.returncode != 0 or not dst.is_file():
            err_lines = [line.strip() for line in process.stderr.splitlines() if line.strip()]
            detail = err_lines[-1] if err_lines else "Errore sconosciuto durante l'esecuzione di FFmpeg."
            raise ConversionError(f"FFmpeg ({src.name}): {detail}")

        return dst

                                                                               
                          
                                                                               
    def _convert_image(self, src: Path, output_dir: Path, target_fmt: str) -> Path:
        dst = resolve_output_path(src, output_dir, target_fmt.lower())
        pil_format = "JPEG" if target_fmt == "JPG" else target_fmt

        try:
            with Image.open(src) as img:
                                                                                 
                if pil_format in ("JPEG", "BMP", "PDF"):
                    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                        rgba = img.convert("RGBA")
                        background = Image.new("RGB", rgba.size, (255, 255, 255))
                        background.paste(rgba, mask=rgba.split()[3])
                        img_to_save = background
                    else:
                        img_to_save = img.convert("RGB")
                elif pil_format == "ICO":
                    img_to_save = img.convert("RGBA")
                    icon_sizes = [(256, 256), (128, 128), (64, 64), (32, 32), (16, 16)]
                    img_to_save.save(dst, format="ICO", sizes=icon_sizes)
                    return dst
                else:
                    img_to_save = img

                save_kwargs: dict = {}
                if pil_format == "JPEG":
                    save_kwargs = {"quality": 92, "optimize": True}
                elif pil_format == "WEBP":
                    save_kwargs = {"quality": 90}

                img_to_save.save(dst, format=pil_format, **save_kwargs)
        except Exception as exc:
            raise ConversionError(f"Errore immagine ({src.name}): {exc}") from exc

        return dst

                                                                               
                                                                       
                                                                               
    def _convert_document(self, src: Path, output_dir: Path, target_fmt: str) -> Path:
        dst = resolve_output_path(src, output_dir, target_fmt.lower())
        src_ext = src.suffix.lower()

        try:
                                                                                  
            plain_text, rows = self._extract_document_data(src, src_ext)

            if target_fmt == "TXT":
                dst.write_text(plain_text, encoding="utf-8")

            elif target_fmt == "MD":
                if rows:
                    md_output = self._rows_to_markdown(rows)
                else:
                    md_output = plain_text
                dst.write_text(md_output, encoding="utf-8")

            elif target_fmt == "HTML":
                html_doc = self._build_html_document(src.stem, plain_text, rows, src_ext)
                dst.write_text(html_doc, encoding="utf-8")

            elif target_fmt == "DOCX":
                doc = docx.Document()
                if rows:
                    table = doc.add_table(rows=len(rows), cols=max(len(r) for r in rows))
                    table.style = "Table Grid"
                    for r_idx, row in enumerate(rows):
                        for c_idx, val in enumerate(row):
                            table.cell(r_idx, c_idx).text = str(val)
                else:
                    for paragraph in plain_text.splitlines():
                        doc.add_paragraph(paragraph)
                doc.save(str(dst))

            elif target_fmt == "PDF":
                html_doc = self._build_html_document(src.stem, plain_text, rows, src_ext)
                self._render_html_to_pdf(html_doc, dst)

            elif target_fmt == "CSV":
                table_rows = rows if rows else [[line] for line in plain_text.splitlines() if line.strip()]
                with dst.open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerows(table_rows)

            elif target_fmt == "XLSX":
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Dati Convertiti"
                table_rows = rows if rows else [[line] for line in plain_text.splitlines() if line.strip()]
                for row in table_rows:
                    ws.append([str(cell) for cell in row])
                wb.save(str(dst))

            else:
                raise ConversionError(f"Formato documento di destinazione non supportato: {target_fmt}")

        except ConversionError:
            raise
        except Exception as exc:
            raise ConversionError(f"Errore documento ({src.name}): {exc}") from exc

        return dst

    def _extract_document_data(self, src: Path, src_ext: str) -> tuple[str, list[list[str]]]:
        if src_ext == ".pdf":
            pages_text: list[str] = []
            with fitz.open(str(src)) as pdf_doc:
                for page in pdf_doc:
                    pages_text.append(page.get_text("text"))
            return "\n\n".join(pages_text).strip(), []

        if src_ext == ".docx":
            doc = docx.Document(str(src))
            lines = [p.text for p in doc.paragraphs if p.text.strip()]
            extracted_rows: list[list[str]] = []
            for table in doc.tables:
                for row in table.rows:
                    extracted_rows.append([cell.text.strip() for cell in row.cells])
            if not lines and extracted_rows:
                lines = [" | ".join(r) for r in extracted_rows]
            return "\n".join(lines), extracted_rows

        if src_ext in (".txt", ".md"):
            content = src.read_text(encoding="utf-8", errors="replace")
            return content, []

        if src_ext in (".html", ".htm"):
            raw_html = src.read_text(encoding="utf-8", errors="replace")
            no_script = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", raw_html, flags=re.DOTALL | re.IGNORECASE)
            stripped = re.sub(r"<[^>]+>", "\n", no_script)
            cleaned = "\n".join(line.strip() for line in html.unescape(stripped).splitlines() if line.strip())
            return cleaned, []

        if src_ext == ".csv":
            with src.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
                rows = list(csv.reader(f))
            text = "\n".join(", ".join(r) for r in rows)
            return text, rows

        if src_ext == ".xlsx":
            wb = openpyxl.load_workbook(str(src), data_only=True)
            ws = wb.active
            rows = [
                ["" if cell is None else str(cell) for cell in row]
                for row in ws.iter_rows(values_only=True)
            ]
            text = "\n".join(", ".join(r) for r in rows)
            return text, rows

        raise ConversionError(f"Estensione sorgente non supportata: {src_ext}")

    @staticmethod
    def _rows_to_markdown(rows: list[list[str]]) -> str:
        if not rows:
            return ""
        col_count = max(len(r) for r in rows)
        padded = [r + [""] * (col_count - len(r)) for r in rows]
        header = "| " + " | ".join(cell.replace("\n", " ") for cell in padded[0]) + " |"
        separator = "| " + " | ".join("---" for _ in range(col_count)) + " |"
        body = ["| " + " | ".join(cell.replace("\n", " ") for cell in r) + " |" for r in padded[1:]]
        return "\n".join([header, separator, *body])

    @staticmethod
    def _build_html_document(title: str, plain_text: str, rows: list[list[str]], src_ext: str) -> str:
        if src_ext == ".md":
            body_html = markdown.markdown(plain_text, extensions=["tables", "fenced_code"])
        elif rows:
            tr_list = []
            for idx, row in enumerate(rows):
                tag = "th" if idx == 0 else "td"
                cells = "".join(f"<{tag}>{html.escape(str(c))}</{tag}>" for c in row)
                tr_list.append(f"<tr>{cells}</tr>")
            body_html = f"<table>{''.join(tr_list)}</table>"
        else:
            paragraphs = "".join(f"<p>{html.escape(line)}</p>" for line in plain_text.splitlines() if line.strip())
            body_html = paragraphs or "<p></p>"

        return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 11pt; line-height: 1.5; color: #1a1a1a; }}
  p {{ margin: 0 0 8pt 0; }}
  table {{ border-collapse: collapse; width: 100%; margin: 10pt 0; }}
  th, td {{ border: 1px solid #cccccc; padding: 6pt 8pt; text-align: left; }}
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
        story = fitz.Story(html=html_content)
        writer = fitz.DocumentWriter(str(dst))
        mediabox = fitz.paper_rect("a4")
        where = mediabox + (36, 36, -36, -36)
        more = True
        while more:
            device = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(device, None)
            writer.end_page()
        writer.close()

                                                                               
                                       
                                                                               
    def _convert_archive(self, src: Path, output_dir: Path, target_fmt: str) -> Path:
        ext_map = {"ZIP": "zip", "TAR": "tar", "TAR.GZ": "tar.gz", "7Z": "7z"}
        out_ext = ext_map.get(target_fmt, target_fmt.lower())
        dst = resolve_output_path(src, output_dir, out_ext)
        name_lower = src.name.lower()

        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                extract_dir = Path(tmp_dir)

                            
                if name_lower.endswith(".zip"):
                    with zipfile.ZipFile(src, "r") as zf:
                        zf.extractall(extract_dir)
                elif name_lower.endswith((".tar", ".tar.gz", ".tgz", ".gz")):
                    with tarfile.open(src, "r:*") as tf:
                        tf.extractall(extract_dir, filter="data")
                elif name_lower.endswith(".7z"):
                    with py7zr.SevenZipFile(src, mode="r") as sz:
                        sz.extractall(path=extract_dir)
                else:
                    raise ConversionError(f"Formato archivio sorgente non supportato: {src.name}")

                                                  
                if target_fmt == "ZIP":
                    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                        for item in extract_dir.rglob("*"):
                            if item.is_file():
                                zf.write(item, item.relative_to(extract_dir))

                elif target_fmt == "TAR":
                    with tarfile.open(dst, "w") as tf:
                        for item in extract_dir.iterdir():
                            tf.add(item, arcname=item.name)

                elif target_fmt == "TAR.GZ":
                    with tarfile.open(dst, "w:gz") as tf:
                        for item in extract_dir.iterdir():
                            tf.add(item, arcname=item.name)

                elif target_fmt == "7Z":
                    with py7zr.SevenZipFile(dst, mode="w") as sz:
                        for item in extract_dir.rglob("*"):
                            if item.is_file():
                                sz.write(item, arcname=str(item.relative_to(extract_dir)))
                else:
                    raise ConversionError(f"Formato archivio di destinazione non supportato: {target_fmt}")

        except ConversionError:
            raise
        except Exception as exc:
            raise ConversionError(f"Errore archivio ({src.name}): {exc}") from exc

        return dst