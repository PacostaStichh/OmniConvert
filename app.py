import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except Exception:
    DND_FILES = None
    TkinterDnD = None
    DND_AVAILABLE = False

from converters import ConversionEngine, ConversionError
from utils import CATEGORY_OUTPUT_FORMATS, detect_category, format_bytes, resource_path

BaseWindowClass = ctk.CTk


class ConverterApp(BaseWindowClass):

    def __init__(self) -> None:
        super().__init__()

                                                                     
        self._dnd_enabled = False
        if DND_AVAILABLE and TkinterDnD is not None:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self._dnd_enabled = True
            except Exception:
                self._dnd_enabled = False

        self.title("OmniConvert")
        self.geometry("1000x700")
        self.minsize(880, 620)
        self.configure(fg_color="#101216")

        icon_path = resource_path(os.path.join("assets", "icon.ico"))
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:
                pass

                            
        self.engine = ConversionEngine()
        self.selected_files: list[Path] = []
        self.active_category: str | None = None
        self.output_dir: Path = Path.home() / "Downloads" / "OmniConvert_Output"
        self.is_converting = False
        self.cancel_event = threading.Event()

        self._build_ui()
        self._log("Applicazione avviata. Seleziona o trascina i file da convertire.")

                                                                               
                                     
                                                                               
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

                   
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=0, column=0, padx=24, pady=(20, 12), sticky="ew")
        header_frame.grid_columnconfigure(1, weight=1)

        brand_mark = ctk.CTkFrame(
            header_frame,
            width=44,
            height=44,
            corner_radius=12,
            fg_color="#4F7FD9",
            border_width=0,
        )
        brand_mark.grid(row=0, column=0, rowspan=2, padx=(0, 12), sticky="w")
        brand_mark.grid_propagate(False)
        ctk.CTkLabel(
            brand_mark,
            text="O",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color="#FFFFFF",
        ).place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(
            header_frame,
            text="OmniConvert",
            font=ctk.CTkFont(family="Segoe UI", size=24, weight="bold"),
            text_color="#F4F6F8",
        ).grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(
            header_frame,
            text="Convertitore universale batch",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#8D949E",
        ).grid(row=1, column=1, sticky="w", pady=(2, 0))

        self.category_badge = ctk.CTkLabel(
            header_frame,
            text="Categoria: Nessun file",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color="#1A1D23",
            text_color="#AAB1BC",
            corner_radius=8,
            padx=12,
            pady=7,
        )
        self.category_badge.grid(row=0, column=2, rowspan=2, sticky="e")

                                                  
        drop_frame = ctk.CTkFrame(
            self,
            border_width=1,
            border_color="#343A44",
            fg_color="#171A20",
            corner_radius=14,
        )
        drop_frame.grid(row=1, column=0, padx=24, pady=(0, 10), sticky="ew")
        drop_frame.grid_columnconfigure((0, 1, 2), weight=1, uniform="drop-actions")

        dnd_hint = (
            "Trascina qui i file da convertire"
            if self._dnd_enabled
            else "Seleziona uno o più file oppure una cartella"
        )
        self.drop_label = ctk.CTkLabel(
            drop_frame,
            text="Aggiungi file",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color="#F4F6F8",
        )
        self.drop_label.grid(row=0, column=0, columnspan=3, padx=18, pady=(10, 0))

        ctk.CTkLabel(
            drop_frame,
            text=dnd_hint,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#8D949E",
        ).grid(row=1, column=0, columnspan=3, padx=18, pady=(2, 8))

        self.btn_add_files = ctk.CTkButton(
            drop_frame,
            text="Aggiungi File",
            command=self._select_files,
            height=38,
            corner_radius=8,
            fg_color="#4F7FD9",
            hover_color="#648FDE",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_add_files.grid(row=2, column=0, padx=(18, 6), pady=(0, 12), sticky="ew")

        self.btn_add_folder = ctk.CTkButton(
            drop_frame,
            text="Aggiungi Cartella",
            command=self._select_folder,
            height=38,
            corner_radius=8,
            fg_color="#252A32",
            hover_color="#303640",
            border_width=1,
            border_color="#343A44",
            text_color="#DDE1E7",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_add_folder.grid(row=2, column=1, padx=6, pady=(0, 12), sticky="ew")

        self.btn_clear = ctk.CTkButton(
            drop_frame,
            text="Svuota Lista",
            command=self._clear_files,
            height=38,
            corner_radius=8,
            fg_color="#252A32",
            hover_color="#303640",
            border_width=1,
            border_color="#343A44",
            text_color="#DDE1E7",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_clear.grid(row=2, column=2, padx=(6, 18), pady=(0, 12), sticky="ew")

        if self._dnd_enabled:
            drop_frame.drop_target_register(DND_FILES)
            drop_frame.dnd_bind("<<Drop>>", self._on_drop)

                                                    
        center_frame = ctk.CTkFrame(self, fg_color="transparent")
        center_frame.grid(row=2, column=0, padx=24, pady=(0, 10), sticky="nsew")
        center_frame.grid_columnconfigure(0, weight=3)
        center_frame.grid_columnconfigure(1, weight=2)
        center_frame.grid_rowconfigure(1, weight=1)

        queue_card = ctk.CTkFrame(
            center_frame,
            fg_color="#171A20",
            corner_radius=12,
            border_width=1,
            border_color="#343A44",
        )
        queue_card.grid(row=0, column=0, rowspan=2, sticky="nsew")
        queue_card.grid_columnconfigure(0, weight=1)
        queue_card.grid_rowconfigure(1, weight=1)

        queue_header = ctk.CTkFrame(queue_card, fg_color="transparent")
        queue_header.grid(row=0, column=0, padx=14, pady=(10, 6), sticky="ew")
        queue_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            queue_header,
            text="Coda di conversione",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#DDE1E7",
        ).grid(row=0, column=0, sticky="w")
        self.file_count_label = ctk.CTkLabel(
            queue_header,
            text="0 file",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#8D949E",
        )
        self.file_count_label.grid(row=0, column=1, sticky="e")

        self.file_list_box = ctk.CTkTextbox(
            queue_card,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color="#111318",
            text_color="#CDD3DC",
            border_width=0,
            corner_radius=8,
            wrap="none",
        )
        self.file_list_box.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.file_list_box.configure(state="disabled")

        log_card = ctk.CTkFrame(
            center_frame,
            fg_color="#171A20",
            corner_radius=12,
            border_width=1,
            border_color="#343A44",
        )
        log_card.grid(row=0, column=1, rowspan=2, padx=(10, 0), sticky="nsew")
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(
            log_card,
            text="Attività",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#DDE1E7",
        ).grid(row=0, column=0, padx=14, pady=(10, 6), sticky="w")

        self.log_box = ctk.CTkTextbox(
            log_card,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color="#111318",
            text_color="#CDD3DC",
            border_width=0,
            corner_radius=8,
            wrap="word",
        )
        self.log_box.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.log_box.configure(state="disabled")

                                                             
        controls_frame = ctk.CTkFrame(
            self,
            corner_radius=12,
            fg_color="#171A20",
            border_width=1,
            border_color="#343A44",
        )
        controls_frame.grid(row=3, column=0, padx=24, pady=(0, 10), sticky="ew")
        controls_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            controls_frame,
            text="Formato",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#AAB1BC",
        ).grid(row=0, column=0, padx=(14, 8), pady=(10, 10), sticky="w")

        self.format_var = ctk.StringVar(value="Seleziona file...")
        self.format_menu = ctk.CTkOptionMenu(
            controls_frame,
            variable=self.format_var,
            values=["Seleziona file..."],
            state="disabled",
            width=200,
            height=34,
            corner_radius=8,
            fg_color="#252A32",
            button_color="#303640",
            button_hover_color="#3A414C",
            dropdown_fg_color="#252A32",
            dropdown_hover_color="#303640",
        )
        self.format_menu.grid(row=0, column=1, padx=6, pady=(10, 10), sticky="w")

        ctk.CTkLabel(
            controls_frame,
            text="Parallelo",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#AAB1BC",
        ).grid(row=0, column=2, padx=(12, 6), pady=(10, 10), sticky="e")

        default_workers = str(min(4, max(1, (os.cpu_count() or 2) // 2)))
        self.workers_var = ctk.StringVar(value=default_workers)
        self.workers_menu = ctk.CTkOptionMenu(
            controls_frame,
            variable=self.workers_var,
            values=["1", "2", "4", "6", "8"],
            width=70,
            height=34,
            corner_radius=8,
            fg_color="#252A32",
            button_color="#303640",
            button_hover_color="#3A414C",
            dropdown_fg_color="#252A32",
            dropdown_hover_color="#303640",
        )
        self.workers_menu.grid(row=0, column=3, padx=(0, 14), pady=(10, 10), sticky="e")

                              
        ctk.CTkLabel(
            controls_frame,
            text="Destinazione",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#AAB1BC",
        ).grid(row=1, column=0, padx=(14, 8), pady=(0, 10), sticky="w")

        self.output_dir_label = ctk.CTkLabel(
            controls_frame,
            text=str(self.output_dir),
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#B3BAC5",
            anchor="w",
        )
        self.output_dir_label.grid(row=1, column=1, columnspan=2, padx=6, pady=(0, 10), sticky="ew")

        self.btn_choose_out = ctk.CTkButton(
            controls_frame,
            text="Cambia Cartella",
            command=self._choose_output_dir,
            width=132,
            height=34,
            corner_radius=8,
            fg_color="#252A32",
            hover_color="#303640",
            border_width=1,
            border_color="#343A44",
            text_color="#DDE1E7",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        )
        self.btn_choose_out.grid(row=1, column=3, padx=(6, 14), pady=(0, 10), sticky="e")

                                                  
        footer_frame = ctk.CTkFrame(self, fg_color="transparent")
        footer_frame.grid(row=4, column=0, padx=24, pady=(0, 18), sticky="ew")
        footer_frame.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(
            footer_frame,
            height=8,
            corner_radius=4,
            fg_color="#252A32",
            progress_color="#4F7FD9",
        )
        self.progress_bar.grid(row=0, column=0, columnspan=3, pady=(0, 8), sticky="ew")
        self.progress_bar.set(0.0)

        self.status_label = ctk.CTkLabel(
            footer_frame,
            text="Pronto.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#8D949E",
        )
        self.status_label.grid(row=1, column=0, sticky="w")

        self.btn_open_output = ctk.CTkButton(
            footer_frame,
            text="Apri Cartella Output",
            command=self._open_output_folder,
            height=40,
            corner_radius=8,
            fg_color="#252A32",
            hover_color="#303640",
            border_width=1,
            border_color="#343A44",
            text_color="#DDE1E7",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_open_output.grid(row=1, column=1, padx=(10, 8), sticky="e")

        self.btn_convert = ctk.CTkButton(
            footer_frame,
            text="Avvia Conversione",
            command=self._toggle_conversion,
            height=40,
            width=180,
            corner_radius=8,
            fg_color="#4F7FD9",
            hover_color="#648FDE",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
        )
        self.btn_convert.grid(row=1, column=2, sticky="e")

                                                                               
                                                  
                                                                               
    def _on_drop(self, event) -> None:
        if self.is_converting:
            return
        raw_paths = self.tk.splitlist(event.data)
        paths: list[Path] = []
        for raw in raw_paths:
            p = Path(raw)
            if p.is_dir():
                paths.extend(item for item in p.rglob("*") if item.is_file())
            elif p.is_file():
                paths.append(p)
        self._ingest_files(paths)

    def _select_files(self) -> None:
        if self.is_converting:
            return
        chosen = filedialog.askopenfilenames(title="Seleziona uno o più file da convertire")
        if chosen:
            self._ingest_files([Path(p) for p in chosen])

    def _select_folder(self) -> None:
        if self.is_converting:
            return
        folder = filedialog.askdirectory(title="Seleziona una cartella")
        if folder:
            files = [p for p in Path(folder).iterdir() if p.is_file()]
            self._ingest_files(files)

    def _ingest_files(self, paths: list[Path]) -> None:
        added = 0
        skipped_unsupported = 0
        skipped_mismatch = 0

        for path in paths:
            if path in self.selected_files:
                continue

            category = detect_category(path)
            if not category:
                skipped_unsupported += 1
                continue

            if self.active_category is None:
                self.active_category = category

            if category != self.active_category:
                skipped_mismatch += 1
                continue

            self.selected_files.append(path)
            added += 1

        if added > 0:
            self._log(f"Aggiunti {added} file ({self.active_category}).")
        if skipped_unsupported > 0:
            self._log(f"Ignorati {skipped_unsupported} file non supportati.")
        if skipped_mismatch > 0:
            self._log(
                f"Ignorati {skipped_mismatch} file di categoria diversa da '{self.active_category}'. "
                "Svuota la lista per cambiare tipologia."
            )

        self._refresh_file_list()
        self._update_format_menu()

    def _clear_files(self) -> None:
        if self.is_converting:
            return
        self.selected_files.clear()
        self.active_category = None
        self.progress_bar.set(0.0)
        self.status_label.configure(text="Lista svuotata. Pronto.")
        self._refresh_file_list()
        self._update_format_menu()
        self._log("Coda di conversione svuotata.")

    def _update_format_menu(self) -> None:
        if not self.active_category or not self.selected_files:
            self.category_badge.configure(text="Categoria: Nessun file")
            self.category_badge.configure(fg_color="#1A1D23", text_color="#AAB1BC")
            self.format_menu.configure(values=["Seleziona file..."], state="disabled")
            self.format_var.set("Seleziona file...")
            return

        formats = CATEGORY_OUTPUT_FORMATS[self.active_category]
        self.category_badge.configure(
            text=f"{self.active_category}  •  {len(self.selected_files)} file",
            fg_color="#25334A",
            text_color="#BFD0F3",
        )
        self.format_menu.configure(values=formats, state="normal")
        if self.format_var.get() not in formats:
            self.format_var.set(formats[0])

    def _refresh_file_list(self) -> None:
        self.file_list_box.configure(state="normal")
        self.file_list_box.delete("1.0", "end")
        if not self.selected_files:
            self.file_list_box.insert("end", "Nessun file in coda.\n")
            self.file_count_label.configure(text="0 file")
        else:
            total_size = sum(fpath.stat().st_size for fpath in self.selected_files if fpath.exists())
            self.file_count_label.configure(
                text=f"{len(self.selected_files)} file  •  {format_bytes(total_size)}"
            )
            for idx, fpath in enumerate(self.selected_files, start=1):
                size_str = format_bytes(fpath.stat().st_size) if fpath.exists() else "?"
                self.file_list_box.insert("end", f"{idx:02d}. {fpath.name}  [{size_str}]\n")
        self.file_list_box.configure(state="disabled")

    def _choose_output_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Seleziona la cartella di destinazione")
        if chosen:
            self.output_dir = Path(chosen)
            self.output_dir_label.configure(text=str(self.output_dir))
            self._log(f"Cartella output impostata su: {self.output_dir}")

    def _open_output_folder(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self.output_dir))

                                                                               
                                   
                                                                               
    def _toggle_conversion(self) -> None:
        if self.is_converting:
            self.cancel_event.set()
            self.btn_convert.configure(state="disabled", text="Annullamento...")
            self._log("Richiesto annullamento delle operazioni rimanenti...")
            return

        if not self.selected_files or not self.active_category:
            self._log("ERRORE: Nessun file selezionato per la conversione.")
            return

        target_format = self.format_var.get()
        workers = int(self.workers_var.get())
        files_snapshot = list(self.selected_files)

        self.is_converting = True
        self.cancel_event.clear()
        self.progress_bar.set(0.0)
        self._set_controls_locked(True)
        self.btn_convert.configure(
            text="Annulla",
            fg_color="#a83232",
            hover_color="#c43b3b",
            state="normal",
        )
        self._log(f"Avvio conversione batch di {len(files_snapshot)} file verso {target_format}...")

        thread = threading.Thread(
            target=self._run_batch_worker,
            args=(files_snapshot, self.output_dir, target_format, workers),
            daemon=True,
        )
        thread.start()

    def _run_batch_worker(
        self,
        files: list[Path],
        output_dir: Path,
        target_format: str,
        max_workers: int,
    ) -> None:
        total = len(files)
        completed = 0
        succeeded = 0
        failed = 0

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_file = {
                executor.submit(self.engine.convert_file, fpath, output_dir, target_format): fpath
                for fpath in files
            }

            for future in as_completed(future_to_file):
                src_file = future_to_file[future]

                if self.cancel_event.is_set():
                    for pending in future_to_file:
                        pending.cancel()
                    break

                try:
                    out_file = future.result()
                    succeeded += 1
                    self.after(0, self._log, f"[OK] {src_file.name} -> {out_file.name}")
                except ConversionError as exc:
                    failed += 1
                    self.after(0, self._log, f"[ERRORE] {exc}")
                except Exception as exc:
                    failed += 1
                    self.after(0, self._log, f"[ERRORE IMPREVISTO] {src_file.name}: {exc}")

                completed += 1
                progress = completed / total
                self.after(0, self._update_progress, progress, completed, total)

        self.after(0, self._on_batch_finished, succeeded, failed, self.cancel_event.is_set())

    def _update_progress(self, progress: float, completed: int, total: int) -> None:
        self.progress_bar.set(progress)
        self.status_label.configure(text=f"Avanzamento: {completed} / {total} file completati")

    def _on_batch_finished(self, succeeded: int, failed: int, was_cancelled: bool) -> None:
        self.is_converting = False
        self._set_controls_locked(False)
        self.btn_convert.configure(
            text="Avvia Conversione",
            fg_color="#4F7FD9",
            hover_color="#648FDE",
            state="normal",
        )

        if was_cancelled:
            summary = f"Conversione interrotta. Completati: {succeeded}, Errori: {failed}."
        else:
            summary = f"Processo terminato! Riusciti: {succeeded}, Errori: {failed}."

        self.status_label.configure(text=summary)
        self._log(summary)

    def _set_controls_locked(self, locked: bool) -> None:
        state = "disabled" if locked else "normal"
        self.btn_add_files.configure(state=state)
        self.btn_add_folder.configure(state=state)
        self.btn_clear.configure(state=state)
        self.btn_choose_out.configure(state=state)
        self.format_menu.configure(state=state)
        self.workers_menu.configure(state=state)

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{timestamp}] {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")