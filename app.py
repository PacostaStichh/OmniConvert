import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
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

from converters import ConversionCancelled, ConversionEngine, ConversionError
from utils import CATEGORY_OUTPUT_FORMATS, detect_category, format_bytes, resource_path

if DND_AVAILABLE and TkinterDnD is not None:
    class BaseWindowClass(ctk.CTk, TkinterDnD.DnDWrapper):
        pass
else:
    BaseWindowClass = ctk.CTk

PALETTE = {
    "bg": "#13181D",
    "surface": "#1B2229",
    "surface_alt": "#181F26",
    "inset": "#141A20",
    "control": "#232C35",
    "control_hover": "#2C3742",
    "border": "#2A3540",
    "accent": "#529987",
    "accent_hover": "#61AD9A",
    "accent_disabled": "#2B4641",
    "accent_border": "#3A5F57",
    "accent_soft": "#1E3431",
    "accent_soft_text": "#9ED8C8",
    "text": "#ECF2F1",
    "text_secondary": "#93A4AE",
    "text_muted": "#6C7E89",
    "danger": "#B85D56",
    "danger_hover": "#CA6E67",
}

MAX_VISIBLE_QUEUE_ROWS = 100


class ConverterApp(BaseWindowClass):

    def __init__(self) -> None:
        super().__init__()

        self._closing = False
        self._ui_queue: queue.SimpleQueue[tuple] = queue.SimpleQueue()
        self._ui_poll_id: str | None = None
        self._dnd_enabled = False
        if DND_AVAILABLE and TkinterDnD is not None:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self._dnd_enabled = True
            except Exception:
                self._dnd_enabled = False

        self.title("OmniConvert")
        self.geometry("1080x720")
        self.minsize(940, 640)
        self.configure(fg_color=PALETTE["bg"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)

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
        self._queue_remove_buttons: list[ctk.CTkButton] = []

        self._build_ui()
        self._refresh_file_list()
        self._update_format_menu()
        self._log("Applicazione avviata. Seleziona o trascina i file da convertire.")

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # ------------------------------------------------------------------
        # Row 0: Header
        # ------------------------------------------------------------------
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=0, column=0, padx=26, pady=(20, 14), sticky="ew")
        header_frame.grid_columnconfigure(1, weight=1)

        brand_mark = ctk.CTkFrame(
            header_frame,
            width=46,
            height=46,
            corner_radius=12,
            fg_color=PALETTE["accent"],
            border_width=0,
        )
        brand_mark.grid(row=0, column=0, rowspan=2, padx=(0, 14), sticky="w")
        brand_mark.grid_propagate(False)
        ctk.CTkLabel(
            brand_mark,
            text="OC",
            font=ctk.CTkFont(family="Segoe UI", size=17, weight="bold"),
            text_color="#FFFFFF",
        ).place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(
            header_frame,
            text="OmniConvert",
            font=ctk.CTkFont(family="Segoe UI", size=24, weight="bold"),
            text_color=PALETTE["text"],
        ).grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(
            header_frame,
            text="Conversione batch locale, semplice e veloce",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=PALETTE["text_secondary"],
        ).grid(row=1, column=1, sticky="w", pady=(1, 0))

        self.category_badge = ctk.CTkLabel(
            header_frame,
            text="In attesa di file",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=PALETTE["surface"],
            text_color=PALETTE["text_secondary"],
            corner_radius=10,
            padx=14,
            pady=8,
        )
        self.category_badge.grid(row=0, column=2, rowspan=2, sticky="e")

        # ------------------------------------------------------------------
        # Row 1: Two-Column Workspace
        # ------------------------------------------------------------------
        workspace = ctk.CTkFrame(self, fg_color="transparent")
        workspace.grid(row=1, column=0, padx=26, pady=(0, 12), sticky="nsew")
        workspace.grid_columnconfigure(0, weight=3, uniform="workspace-cols")
        workspace.grid_columnconfigure(1, weight=2, uniform="workspace-cols")
        workspace.grid_rowconfigure(0, weight=1)

        # Left column: Drop zone + Interactive queue
        left_col = ctk.CTkFrame(workspace, fg_color="transparent")
        left_col.grid(row=0, column=0, padx=(0, 8), sticky="nsew")
        left_col.grid_columnconfigure(0, weight=1)
        left_col.grid_rowconfigure(1, weight=1)

        drop_frame = ctk.CTkFrame(
            left_col,
            fg_color=PALETTE["surface"],
            border_width=1,
            border_color=PALETTE["accent_border"],
            corner_radius=14,
        )
        drop_frame.grid(row=0, column=0, pady=(0, 12), sticky="ew")
        drop_frame.grid_columnconfigure((0, 1, 2), weight=1, uniform="drop-actions")

        ctk.CTkLabel(
            drop_frame,
            text="1  AGGIUNGI FILE",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color=PALETTE["accent_soft"],
            text_color=PALETTE["accent_soft_text"],
            corner_radius=6,
            padx=8,
            pady=3,
        ).grid(row=0, column=0, columnspan=3, padx=18, pady=(14, 6), sticky="w")

        drop_title = (
            "Trascina qui file o cartelle"
            if self._dnd_enabled
            else "Seleziona file o cartelle"
        )
        self.drop_label = ctk.CTkLabel(
            drop_frame,
            text=drop_title,
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            text_color=PALETTE["text"],
        )
        self.drop_label.grid(row=1, column=0, columnspan=3, padx=18, sticky="w")

        self.drop_hint_label = ctk.CTkLabel(
            drop_frame,
            text="Video · Audio · Immagini · Documenti · Archivi",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=PALETTE["text_secondary"],
        )
        self.drop_hint_label.grid(row=2, column=0, columnspan=3, padx=18, pady=(2, 12), sticky="w")

        self.btn_add_files = ctk.CTkButton(
            drop_frame,
            text="Sfoglia File",
            command=self._select_files,
            height=38,
            corner_radius=9,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_add_files.grid(row=3, column=0, padx=(18, 5), pady=(0, 14), sticky="ew")

        self.btn_add_folder = ctk.CTkButton(
            drop_frame,
            text="Cartella",
            command=self._select_folder,
            height=38,
            corner_radius=9,
            fg_color=PALETTE["control"],
            hover_color=PALETTE["control_hover"],
            border_width=1,
            border_color=PALETTE["border"],
            text_color=PALETTE["text"],
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_add_folder.grid(row=3, column=1, padx=5, pady=(0, 14), sticky="ew")

        self.btn_clear = ctk.CTkButton(
            drop_frame,
            text="Svuota",
            command=self._clear_files,
            height=38,
            corner_radius=9,
            state="disabled",
            fg_color=PALETTE["control"],
            hover_color=PALETTE["control_hover"],
            border_width=1,
            border_color=PALETTE["border"],
            text_color=PALETTE["text_secondary"],
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.btn_clear.grid(row=3, column=2, padx=(5, 18), pady=(0, 14), sticky="ew")

        queue_card = ctk.CTkFrame(
            left_col,
            fg_color=PALETTE["surface"],
            corner_radius=14,
            border_width=1,
            border_color=PALETTE["border"],
        )
        queue_card.grid(row=1, column=0, sticky="nsew")
        queue_card.grid_columnconfigure(0, weight=1)
        queue_card.grid_rowconfigure(1, weight=1)

        queue_header = ctk.CTkFrame(queue_card, fg_color="transparent")
        queue_header.grid(row=0, column=0, padx=16, pady=(12, 8), sticky="ew")
        queue_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            queue_header,
            text="Coda di conversione",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=PALETTE["text"],
        ).grid(row=0, column=0, sticky="w")
        self.file_count_label = ctk.CTkLabel(
            queue_header,
            text="0 file",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=PALETTE["text_secondary"],
        )
        self.file_count_label.grid(row=0, column=1, sticky="e")

        self.file_list_frame = ctk.CTkScrollableFrame(
            queue_card,
            fg_color=PALETTE["inset"],
            corner_radius=10,
            scrollbar_button_color=PALETTE["control"],
            scrollbar_button_hover_color=PALETTE["control_hover"],
        )
        self.file_list_frame.grid(row=1, column=0, padx=14, pady=(0, 14), sticky="nsew")
        self.file_list_frame.grid_columnconfigure(0, weight=1)

        if self._dnd_enabled:
            registered: set[int] = set()
            self._register_drop_target(drop_frame, registered)
            self._register_drop_target(queue_card, registered)

        # Right column: Settings + Activity log
        right_col = ctk.CTkFrame(workspace, fg_color="transparent")
        right_col.grid(row=0, column=1, padx=(8, 0), sticky="nsew")
        right_col.grid_columnconfigure(0, weight=1)
        right_col.grid_rowconfigure(1, weight=1)

        settings_card = ctk.CTkFrame(
            right_col,
            fg_color=PALETTE["surface"],
            corner_radius=14,
            border_width=1,
            border_color=PALETTE["border"],
        )
        settings_card.grid(row=0, column=0, pady=(0, 12), sticky="ew")
        settings_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            settings_card,
            text="2  CONFIGURA OUTPUT",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color=PALETTE["accent_soft"],
            text_color=PALETTE["accent_soft_text"],
            corner_radius=6,
            padx=8,
            pady=3,
        ).grid(row=0, column=0, padx=16, pady=(14, 10), sticky="w")

        ctk.CTkLabel(
            settings_card,
            text="Formato di destinazione",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=PALETTE["text_secondary"],
        ).grid(row=1, column=0, padx=16, pady=(0, 4), sticky="w")

        self.format_var = ctk.StringVar(value="Seleziona file...")
        self.format_menu = ctk.CTkOptionMenu(
            settings_card,
            variable=self.format_var,
            values=["Seleziona file..."],
            command=lambda _choice: self._update_ready_status(),
            state="disabled",
            height=38,
            corner_radius=9,
            fg_color=PALETTE["control"],
            button_color=PALETTE["accent_border"],
            button_hover_color=PALETTE["accent"],
            dropdown_fg_color=PALETTE["surface"],
            dropdown_hover_color=PALETTE["control_hover"],
            text_color=PALETTE["text"],
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.format_menu.grid(row=2, column=0, padx=16, pady=(0, 12), sticky="ew")

        ctk.CTkLabel(
            settings_card,
            text="Elaborazione parallela (thread)",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=PALETTE["text_secondary"],
        ).grid(row=3, column=0, padx=16, pady=(0, 4), sticky="w")

        worker_options = ["1", "2", "4", "6", "8"]
        recommended = min(4, max(1, (os.cpu_count() or 2) // 2))
        default_workers = str(max((int(w) for w in worker_options if int(w) <= recommended), default=1))
        self.workers_var = ctk.StringVar(value=default_workers)
        self.workers_selector = ctk.CTkSegmentedButton(
            settings_card,
            values=worker_options,
            command=self._on_workers_changed,
            height=34,
            corner_radius=9,
            fg_color=PALETTE["inset"],
            selected_color=PALETTE["accent"],
            selected_hover_color=PALETTE["accent_hover"],
            unselected_color=PALETTE["control"],
            unselected_hover_color=PALETTE["control_hover"],
            text_color=PALETTE["text"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        )
        self.workers_selector.set(default_workers)
        self.workers_selector.grid(row=4, column=0, padx=16, pady=(0, 12), sticky="ew")

        ctk.CTkLabel(
            settings_card,
            text="Cartella di destinazione",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=PALETTE["text_secondary"],
        ).grid(row=5, column=0, padx=16, pady=(0, 4), sticky="w")

        path_box = ctk.CTkFrame(
            settings_card,
            fg_color=PALETTE["inset"],
            corner_radius=8,
            border_width=1,
            border_color=PALETTE["border"],
        )
        path_box.grid(row=6, column=0, padx=16, pady=(0, 8), sticky="ew")
        path_box.grid_columnconfigure(0, weight=1)

        self.output_dir_label = ctk.CTkLabel(
            path_box,
            text=self._format_path_preview(self.output_dir),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=PALETTE["text_secondary"],
            anchor="w",
        )
        self.output_dir_label.grid(row=0, column=0, padx=10, pady=7, sticky="ew")

        out_actions = ctk.CTkFrame(settings_card, fg_color="transparent")
        out_actions.grid(row=7, column=0, padx=16, pady=(0, 14), sticky="ew")
        out_actions.grid_columnconfigure((0, 1), weight=1, uniform="out-actions")

        self.btn_choose_out = ctk.CTkButton(
            out_actions,
            text="Cambia",
            command=self._choose_output_dir,
            height=34,
            corner_radius=8,
            fg_color=PALETTE["control"],
            hover_color=PALETTE["control_hover"],
            border_width=1,
            border_color=PALETTE["border"],
            text_color=PALETTE["text"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        )
        self.btn_choose_out.grid(row=0, column=0, padx=(0, 5), sticky="ew")

        self.btn_open_output = ctk.CTkButton(
            out_actions,
            text="Apri Cartella",
            command=self._open_output_folder,
            height=34,
            corner_radius=8,
            fg_color=PALETTE["control"],
            hover_color=PALETTE["control_hover"],
            border_width=1,
            border_color=PALETTE["border"],
            text_color=PALETTE["text"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        )
        self.btn_open_output.grid(row=0, column=1, padx=(5, 0), sticky="ew")

        log_card = ctk.CTkFrame(
            right_col,
            fg_color=PALETTE["surface"],
            corner_radius=14,
            border_width=1,
            border_color=PALETTE["border"],
        )
        log_card.grid(row=1, column=0, sticky="nsew")
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)

        log_header = ctk.CTkFrame(log_card, fg_color="transparent")
        log_header.grid(row=0, column=0, padx=16, pady=(12, 6), sticky="ew")
        log_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            log_header,
            text="Registro attività",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=PALETTE["text"],
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            log_header,
            text="Pulisci",
            command=self._clear_log,
            width=62,
            height=24,
            corner_radius=6,
            fg_color=PALETTE["control"],
            hover_color=PALETTE["control_hover"],
            text_color=PALETTE["text_secondary"],
            font=ctk.CTkFont(family="Segoe UI", size=11),
        ).grid(row=0, column=1, sticky="e")

        self.log_box = ctk.CTkTextbox(
            log_card,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color=PALETTE["inset"],
            text_color="#C4D2D8",
            border_width=0,
            corner_radius=10,
            wrap="word",
        )
        self.log_box.grid(row=1, column=0, padx=14, pady=(0, 14), sticky="nsew")
        self.log_box.configure(state="disabled")

        # ------------------------------------------------------------------
        # Row 2: Footer Bar
        # ------------------------------------------------------------------
        footer_frame = ctk.CTkFrame(
            self,
            fg_color=PALETTE["surface_alt"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        footer_frame.grid(row=2, column=0, padx=26, pady=(0, 20), sticky="ew")
        footer_frame.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(
            footer_frame,
            height=8,
            corner_radius=4,
            fg_color=PALETTE["control"],
            progress_color=PALETTE["accent"],
        )
        self.progress_bar.grid(row=0, column=0, columnspan=2, padx=16, pady=(12, 8), sticky="ew")
        self.progress_bar.set(0.0)

        self.status_label = ctk.CTkLabel(
            footer_frame,
            text="Pronto • Aggiungi uno o più file per iniziare",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=PALETTE["text_secondary"],
            anchor="w",
        )
        self.status_label.grid(row=1, column=0, padx=(16, 12), pady=(0, 12), sticky="ew")

        self.btn_convert = ctk.CTkButton(
            footer_frame,
            text="Avvia Conversione",
            command=self._toggle_conversion,
            height=42,
            width=200,
            corner_radius=10,
            state="disabled",
            fg_color=PALETTE["accent_disabled"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
        )
        self.btn_convert.grid(row=1, column=1, padx=(0, 16), pady=(0, 12), sticky="e")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _format_path_preview(path: Path, max_len: int = 44) -> str:
        text = str(path)
        if len(text) <= max_len:
            return text
        return "..." + text[-(max_len - 3):]

    def _on_workers_changed(self, value: str) -> None:
        self.workers_var.set(value)

    def _update_ready_status(self) -> None:
        if self.is_converting:
            return
        if not self.selected_files or not self.active_category:
            self.status_label.configure(text="Pronto • Aggiungi uno o più file per iniziare")
            return
        target = self.format_var.get()
        count = len(self.selected_files)
        noun = "file" if count == 1 else "file"
        self.status_label.configure(text=f"Pronto a convertire {count} {noun} in {target}")

    # ------------------------------------------------------------------
    # Drag & Drop and File Selection
    # ------------------------------------------------------------------
    def _register_drop_target(self, widget: tk.Misc, registered: set[int] | None = None) -> None:
        if registered is None:
            registered = set()

        candidates = [
            widget,
            getattr(widget, "_canvas", None),
            getattr(widget, "_textbox", None),
            getattr(widget, "_parent_canvas", None),
        ]
        for target in candidates:
            if target is None or id(target) in registered:
                continue
            if hasattr(target, "drop_target_register") and hasattr(target, "dnd_bind"):
                registered.add(id(target))
                try:
                    target.drop_target_register(DND_FILES)
                    target.dnd_bind("<<Drop>>", self._on_drop)
                except Exception:
                    pass

        for child in widget.winfo_children():
            self._register_drop_target(child, registered)

    @staticmethod
    def _collect_files_from_dir(directory: Path) -> list[Path]:
        files: list[Path] = []
        for root, _dirs, filenames in os.walk(directory, onerror=lambda _err: None):
            root_path = Path(root)
            for name in filenames:
                file_path = root_path / name
                if file_path.is_file():
                    files.append(file_path)
        return files

    @staticmethod
    def _file_key(path: Path) -> str:
        return os.path.normcase(os.path.normpath(str(path.resolve(strict=False))))

    def _on_drop(self, event) -> str:
        action = getattr(event, "action", "copy")
        if self.is_converting:
            return action
        raw_paths = self.tk.splitlist(event.data)
        paths: list[Path] = []
        for raw in raw_paths:
            p = Path(raw)
            if p.is_dir():
                paths.extend(self._collect_files_from_dir(p))
            elif p.is_file():
                paths.append(p)
        self._ingest_files(paths)
        return action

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
            self._ingest_files(self._collect_files_from_dir(Path(folder)))

    def _ingest_files(self, paths: list[Path]) -> None:
        added = 0
        skipped_unsupported = 0
        skipped_mismatch = 0
        seen_keys = {self._file_key(p) for p in self.selected_files}

        for path in paths:
            key = self._file_key(path)
            if key in seen_keys:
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

            seen_keys.add(key)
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
        self._update_ready_status()

    def _remove_file(self, index: int) -> None:
        if self.is_converting:
            return
        if 0 <= index < len(self.selected_files):
            removed = self.selected_files.pop(index)
            if not self.selected_files:
                self.active_category = None
                self.progress_bar.set(0.0)
            self._log(f"Rimosso dalla coda: {removed.name}")
            self._refresh_file_list()
            self._update_format_menu()
            self._update_ready_status()

    def _clear_files(self) -> None:
        if self.is_converting:
            return
        self.selected_files.clear()
        self.active_category = None
        self.progress_bar.set(0.0)
        self._refresh_file_list()
        self._update_format_menu()
        self._update_ready_status()
        self._log("Coda di conversione svuotata.")

    def _update_format_menu(self) -> None:
        has_files = bool(self.active_category and self.selected_files)
        if not has_files:
            self.category_badge.configure(
                text="In attesa di file",
                fg_color=PALETTE["surface"],
                text_color=PALETTE["text_secondary"],
            )
            self.drop_hint_label.configure(
                text="Video · Audio · Immagini · Documenti · Archivi"
            )
            self.format_menu.configure(values=["Seleziona file..."], state="disabled")
            self.format_var.set("Seleziona file...")
            if not self.is_converting:
                self.btn_clear.configure(state="disabled")
                self.btn_convert.configure(state="disabled", fg_color=PALETTE["accent_disabled"])
            return

        formats = CATEGORY_OUTPUT_FORMATS[self.active_category]
        self.category_badge.configure(
            text=f"{self.active_category}  •  {len(self.selected_files)} file",
            fg_color=PALETTE["accent_soft"],
            text_color=PALETTE["accent_soft_text"],
        )
        self.drop_hint_label.configure(
            text=f"Categoria attiva: {self.active_category} — puoi aggiungere altri file compatibili"
        )
        self.format_menu.configure(values=formats, state="normal")
        if self.format_var.get() not in formats:
            self.format_var.set(formats[0])
        if not self.is_converting:
            self.btn_clear.configure(state="normal")
            self.btn_convert.configure(state="normal", fg_color=PALETTE["accent"])

    def _refresh_file_list(self) -> None:
        for child in self.file_list_frame.winfo_children():
            child.destroy()
        self._queue_remove_buttons.clear()

        if not self.selected_files:
            self.file_count_label.configure(text="0 file")
            empty_wrap = ctk.CTkFrame(self.file_list_frame, fg_color="transparent")
            empty_wrap.grid(row=0, column=0, padx=18, pady=48, sticky="ew")
            empty_wrap.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(
                empty_wrap,
                text="Nessun file in coda",
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color=PALETTE["text"],
            ).grid(row=0, column=0, pady=(0, 4))

            ctk.CTkLabel(
                empty_wrap,
                text="Trascina i file nell'area sopra oppure clicca Sfoglia File",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=PALETTE["text_muted"],
            ).grid(row=1, column=0, pady=(0, 14))

            chips_row = ctk.CTkFrame(empty_wrap, fg_color="transparent")
            chips_row.grid(row=2, column=0)
            for idx, label in enumerate(("Video", "Audio", "Immagini", "Documenti", "Archivi")):
                ctk.CTkLabel(
                    chips_row,
                    text=label,
                    font=ctk.CTkFont(family="Segoe UI", size=11),
                    fg_color=PALETTE["control"],
                    text_color=PALETTE["text_secondary"],
                    corner_radius=8,
                    padx=10,
                    pady=4,
                ).grid(row=0, column=idx, padx=3)
            return

        file_entries: list[tuple[Path, int | None]] = []
        total_size = 0
        for fpath in self.selected_files:
            try:
                size = fpath.stat().st_size
                total_size += size
                file_entries.append((fpath, size))
            except OSError:
                file_entries.append((fpath, None))

        self.file_count_label.configure(
            text=f"{len(self.selected_files)} file  •  {format_bytes(total_size)}"
        )

        visible_entries = file_entries[:MAX_VISIBLE_QUEUE_ROWS]
        for idx, (fpath, size) in enumerate(visible_entries):
            row_card = ctk.CTkFrame(
                self.file_list_frame,
                fg_color=PALETTE["surface"],
                corner_radius=8,
                border_width=1,
                border_color=PALETTE["border"],
            )
            row_card.grid(row=idx, column=0, padx=4, pady=3, sticky="ew")
            row_card.grid_columnconfigure(1, weight=1)

            ext_text = (fpath.suffix.lstrip(".") or "FILE").upper()[:6]
            ctk.CTkLabel(
                row_card,
                text=ext_text,
                width=50,
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                fg_color=PALETTE["accent_soft"],
                text_color=PALETTE["accent_soft_text"],
                corner_radius=6,
                padx=6,
                pady=3,
            ).grid(row=0, column=0, padx=(10, 10), pady=8)

            display_name = fpath.name if len(fpath.name) <= 44 else fpath.name[:41] + "..."
            ctk.CTkLabel(
                row_card,
                text=display_name,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=PALETTE["text"],
                anchor="w",
            ).grid(row=0, column=1, pady=8, sticky="ew")

            size_str = format_bytes(size) if size is not None else "?"
            ctk.CTkLabel(
                row_card,
                text=size_str,
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=PALETTE["text_muted"],
            ).grid(row=0, column=2, padx=(8, 8), pady=8)

            btn_remove = ctk.CTkButton(
                row_card,
                text="✕",
                command=lambda i=idx: self._remove_file(i),
                width=26,
                height=26,
                corner_radius=6,
                state="disabled" if self.is_converting else "normal",
                fg_color="transparent",
                hover_color=PALETTE["control_hover"],
                text_color=PALETTE["text_secondary"],
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            )
            btn_remove.grid(row=0, column=3, padx=(0, 8), pady=6)
            self._queue_remove_buttons.append(btn_remove)

        if len(file_entries) > MAX_VISIBLE_QUEUE_ROWS:
            remaining = len(file_entries) - MAX_VISIBLE_QUEUE_ROWS
            ctk.CTkLabel(
                self.file_list_frame,
                text=f"+ altri {remaining} file in coda",
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=PALETTE["text_secondary"],
            ).grid(row=len(visible_entries), column=0, pady=8)

    def _choose_output_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Seleziona la cartella di destinazione")
        if chosen:
            self.output_dir = Path(chosen)
            self.output_dir_label.configure(text=self._format_path_preview(self.output_dir))
            self._log(f"Cartella output impostata su: {self.output_dir}")

    def _open_output_folder(self) -> None:
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(self.output_dir))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(self.output_dir)])
            else:
                subprocess.Popen(["xdg-open", str(self.output_dir)])
        except OSError as exc:
            self._log(f"[ERRORE] Impossibile aprire la cartella output: {exc}")

    def _clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    # ------------------------------------------------------------------
    # Conversion Batch & Lifecycle
    # ------------------------------------------------------------------
    def _on_close(self) -> None:
        self._closing = True
        self.cancel_event.set()
        if self._ui_poll_id is not None:
            try:
                self.after_cancel(self._ui_poll_id)
            except tk.TclError:
                pass
            self._ui_poll_id = None
        self.destroy()

    def _safe_after(self, callback, *args) -> None:
        if self._closing:
            return
        self._ui_queue.put((callback, args))

    def _schedule_ui_poll(self) -> None:
        if not self._closing and self._ui_poll_id is None:
            self._ui_poll_id = self.after(40, self._poll_ui_queue)

    def _poll_ui_queue(self) -> None:
        self._ui_poll_id = None
        if self._closing:
            return

        while not self._closing:
            try:
                callback, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            callback(*args)

        if not self._closing and (self.is_converting or not self._ui_queue.empty()):
            self._schedule_ui_poll()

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
            fg_color=PALETTE["danger"],
            hover_color=PALETTE["danger_hover"],
            state="normal",
        )
        self._log(f"Avvio conversione batch di {len(files_snapshot)} file verso {target_format}...")
        self._schedule_ui_poll()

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
                executor.submit(
                    self.engine.convert_file,
                    fpath,
                    output_dir,
                    target_format,
                    cancel_event=self.cancel_event,
                ): fpath
                for fpath in files
            }

            pending = set(future_to_file.keys())
            while pending:
                if self.cancel_event.is_set():
                    for future in list(pending):
                        if future.cancel():
                            pending.discard(future)

                if not pending:
                    break

                done, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for future in done:
                    src_file = future_to_file[future]
                    if future.cancelled():
                        continue

                    try:
                        out_file = future.result()
                        succeeded += 1
                        self._safe_after(self._log, f"[OK] {src_file.name} -> {out_file.name}")
                    except ConversionCancelled:
                        self._safe_after(self._log, f"[ANNULLATO] {src_file.name}")
                    except ConversionError as exc:
                        failed += 1
                        self._safe_after(self._log, f"[ERRORE] {exc}")
                    except Exception as exc:
                        failed += 1
                        self._safe_after(self._log, f"[ERRORE IMPREVISTO] {src_file.name}: {exc}")

                    completed += 1
                    progress = completed / total
                    self._safe_after(self._update_progress, progress, completed, total)

        self._safe_after(self._on_batch_finished, succeeded, failed, self.cancel_event.is_set())

    def _update_progress(self, progress: float, completed: int, total: int) -> None:
        self.progress_bar.set(progress)
        self.status_label.configure(text=f"Conversione in corso: {completed} / {total} file completati")

    def _on_batch_finished(self, succeeded: int, failed: int, was_cancelled: bool) -> None:
        self.is_converting = False
        self._set_controls_locked(False)

        has_files = bool(self.selected_files and self.active_category)
        self.btn_convert.configure(
            text="Avvia Conversione",
            fg_color=PALETTE["accent"] if has_files else PALETTE["accent_disabled"],
            hover_color=PALETTE["accent_hover"],
            state="normal" if has_files else "disabled",
        )

        if was_cancelled:
            summary = f"Conversione interrotta • Completati: {succeeded}, Errori: {failed}"
        else:
            summary = f"Completato • Riusciti: {succeeded}, Errori: {failed}"

        self.status_label.configure(text=summary)
        self._log(summary)

    def _set_controls_locked(self, locked: bool) -> None:
        state = "disabled" if locked else "normal"
        has_files = bool(self.selected_files and self.active_category)
        self.btn_add_files.configure(state=state)
        self.btn_add_folder.configure(state=state)
        self.btn_clear.configure(state="normal" if (not locked and has_files) else "disabled")
        self.btn_choose_out.configure(state=state)
        self.format_menu.configure(state="normal" if (not locked and has_files) else "disabled")
        self.workers_selector.configure(state=state)
        for btn in self._queue_remove_buttons:
            btn.configure(state=state)

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{timestamp}] {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
