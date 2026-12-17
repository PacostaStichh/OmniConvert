# OmniConvert (Archiviato)

> [!WARNING]
> **Questo progetto è stato archiviato e non è più mantenuto.**
> **OmniConvert** è stato sostituito da **[WebConvert](https://github.com/PacostaStichh/WebConvert)** — la nuova versione web 100% client-side, veloce e privata, direttamente nel browser senza alcuna installazione.
>
> 👉 **Vai al nuovo repository:** [https://github.com/PacostaStichh/WebConvert](https://github.com/PacostaStichh/WebConvert)

---

Convertitore universale cross-platform per Windows 11 e Android. Permette di convertire localmente video, audio, immagini, documenti e archivi tramite interfaccia grafica moderna (CustomTkinter / Flet) e FFmpeg integrato, senza necessità di connessione o dipendenze esterne.

> **Novità — Disponibile anche su Android!**  
> OmniConvert è ora disponibile anche per smartphone Android (`v1.0.0-android`)! Puoi scaricare il pacchetto `.apk` direttamente dalla sezione [Releases](https://github.com/PacostaStichh/OmniConvert/releases/tag/v1.0.0-android).

---

## Download Rapido (Consigliato)

Non vuoi configurare l'ambiente di sviluppo? Scarica direttamente la versione compilata:

1. Vai alla pagina delle **[Releases di GitHub](https://github.com/PacostaStichh/OmniConvert/releases/tag/v1.0.0)**.
2. Scarica l'ultimo file **`OmniConvert.exe`** dagli *Assets* della release più recente.
3. Avvia il file con un doppio clic (nessuna installazione richiesta; `FFmpeg` e tutte le dipendenze sono già inclusi).

---

## Funzionalità Principali

- **Rilevamento dinamico dei formati:** identifica automaticamente la categoria dei file caricati (Video, Audio, Immagine, Documento, Archivio) e popola i formati di destinazione compatibili.
- **Conversione Batch & Multithreading:** elaborazione simultanea di più file tramite `ThreadPoolExecutor` senza bloccare l'interfaccia grafica.
- **Drag & Drop nativo:** trascinamento diretto di file e intere cartelle nella finestra dell'applicazione (`tkinterdnd2`).
- **Esecuzione silente (Headless):** invocazione di `ffmpeg` su Windows senza apertura di finestre console (`CREATE_NO_WINDOW`).
- **Standalone `.exe`:** pacchettizzato in un singolo file eseguibile con `FFmpeg` e risorse grafiche integrate tramite `PyInstaller`.

---

## Formati Supportati

| Categoria | Input Supportati | Output Disponibili | Motore |
| :--- | :--- | :--- | :--- |
| **Video** | `.mp4`, `.mkv`, `.avi`, `.mov`, `.webm`, `.flv`, `.wmv`, `.m4v`, `.mpeg`, `.mpg`, `.ts` | `MP4`, `MKV`, `WEBM`, `MOV`, `AVI`, `GIF`, `MP3` (estrazione), `WAV` (estrazione) | `FFmpeg` |
| **Audio** | `.mp3`, `.wav`, `.flac`, `.aac`, `.ogg`, `.m4a`, `.wma`, `.opus`, `.aiff` | `MP3`, `WAV`, `FLAC`, `AAC`, `OGG`, `M4A`, `OPUS` | `FFmpeg` |
| **Immagini** | `.png`, `.jpg`, `.jpeg`, `.webp`, `.ico`, `.bmp`, `.tiff`, `.tif`, `.gif` | `PNG`, `JPG`, `WEBP`, `ICO` (multi-risoluzione), `BMP`, `TIFF`, `GIF`, `PDF` | `Pillow` |
| **Documenti** | `.pdf`, `.docx`, `.txt`, `.md`, `.html`, `.htm`, `.csv`, `.xlsx` | `PDF`, `DOCX`, `TXT`, `MD`, `HTML`, `CSV`, `XLSX` | `PyMuPDF`, `python-docx`, `openpyxl`, `markdown` |
| **Archivi** | `.zip`, `.tar`, `.tar.gz`, `.tgz`, `.gz`, `.7z` | `ZIP`, `TAR.GZ`, `TAR`, `7Z` | `zipfile`, `tarfile`, `py7zr` |

---

## Requisiti (Solo per Esecuzione da Sorgente)

- **Sistema Operativo:** Windows 11 / Windows 10 (64-bit)
- **Python:** 3.11 o superiore
- **FFmpeg:** binario statico `ffmpeg.exe` per Windows (scaricabile da [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) o [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds/releases))

---

## Installazione ed Esecuzione da Sorgente

1. **Clona il repository:**
   ```powershell
   git clone https://github.com/PacostaStichh/OmniConvert.git
   cd OmniConvert
   ```
