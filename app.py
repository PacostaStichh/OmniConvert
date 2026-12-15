import asyncio
import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import flet as ft

from converters import ConversionEngine, ConversionError
from utils import (
    detect_category,
    format_file_size,
    get_compatible_formats,
    get_default_output_dir,
)


@dataclass
class QueueItem:
    """Rappresenta un singolo file nella coda di conversione mobile."""

    input_path: str
    file_name: str
    size_bytes: int
    category: str
    compatible_formats: List[str]
    target_format: str
    status: str = "In attesa"  # In attesa | In corso | Completato | Errore
    output_path: Optional[str] = None
    error_message: Optional[str] = None


CATEGORY_COLORS: Dict[str, str] = {
    "Video": ft.Colors.DEEP_PURPLE_400,
    "Audio": ft.Colors.CYAN_400,
    "Immagine": ft.Colors.AMBER_400,
    "Documento": ft.Colors.BLUE_400,
    "Archivio": ft.Colors.TEAL_400,
    "Sconosciuto": ft.Colors.GREY_500,
}

CATEGORY_ICONS: Dict[str, str] = {
    "Video": ft.Icons.VIDEO_FILE_ROUNDED,
    "Audio": ft.Icons.AUDIO_FILE_ROUNDED,
    "Immagine": ft.Icons.IMAGE_ROUNDED,
    "Documento": ft.Icons.DESCRIPTION_ROUNDED,
    "Archivio": ft.Icons.FOLDER_ZIP_ROUNDED,
    "Sconosciuto": ft.Icons.INSERT_DRIVE_FILE_ROUNDED,
}


class OmniConvertApp:
    """Interfaccia Material Design 3 Mobile-First per OmniConvert Android."""

    def __init__(self, page: ft.Page, assets_dir: Optional[str] = None) -> None:
        self.page = page
        self.engine = ConversionEngine(assets_dir=assets_dir)
        self.queue: List[QueueItem] = []
        self.output_dir: str = str(get_default_output_dir())
        self.is_converting: bool = False
        self.log_lines: List[str] = []

        self._setup_page()
        self._init_pickers()
        self._build_ui()
        self._append_log(f"Sistema inizializzato. {self.engine.ffmpeg_status}")
        self._append_log(f"Cartella output: {self.output_dir}")

    def _setup_page(self) -> None:
        self.page.title = "OmniConvert"
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.theme = ft.Theme(
            color_scheme_seed=ft.Colors.INDIGO,
            use_material3=True,
        )
        self.page.bgcolor = "#0F1117"
        self.page.padding = 0
        self.page.scroll = ft.ScrollMode.AUTO

    def _init_pickers(self) -> None:
        self.files_picker = ft.FilePicker(on_result=self._on_files_picked)
        self.dir_picker = ft.FilePicker(on_result=self._on_directory_picked)
        self.page.overlay.extend([self.files_picker, self.dir_picker])

    def _build_ui(self) -> None:
        # AppBar superiore Material Design 3
        self.page.appbar = ft.AppBar(
            leading=ft.Icon(ft.Icons.SYNC_ALT_ROUNDED, color=ft.Colors.INDIGO_300),
            title=ft.Text("OmniConvert", weight=ft.FontWeight.BOLD, size=20),
            center_title=False,
            bgcolor="#161922",
            actions=[
                ft.IconButton(
                    icon=ft.Icons.DELETE_SWEEP_ROUNDED,
                    tooltip="Svuota coda",
                    on_click=self._on_clear_queue,
                ),
            ],
        )

        # Card percorso di destinazione (Scoped Storage)
        self.output_dir_text = ft.Text(
            value=self.output_dir,
            size=12,
            color=ft.Colors.GREY_300,
            max_lines=2,
            overflow=ft.TextOverflow.ELLIPSIS,
            expand=True,
        )
        storage_card = ft.Container(
            bgcolor="#161922",
            border_radius=14,
            padding=12,
            border=ft.border.all(1, "#262B38"),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.FOLDER_OPEN_ROUNDED, color=ft.Colors.INDIGO_300, size=22),
                    ft.Column(
                        spacing=2,
                        expand=True,
                        controls=[
                            ft.Text("Cartella di salvataggio", size=11, color=ft.Colors.GREY_500),
                            self.output_dir_text,
                        ],
                    ),
                    ft.OutlinedButton(
                        text="Cambia",
                        icon=ft.Icons.EDIT_LOCATION_ALT_OUTLINED,
                        on_click=lambda _: self.dir_picker.get_directory_path(
                            dialog_title="Seleziona cartella output"
                        ),
                    ),
                ],
            ),
        )

        # Area Touch-First per selezione multipla file (sostituisce Drag & Drop desktop)
        select_area = ft.Container(
            bgcolor="#1A1F2E",
            border_radius=18,
            padding=ft.padding.symmetric(vertical=22, horizontal=16),
            border=ft.border.all(1.5, ft.Colors.INDIGO_400),
            ink=True,
            on_click=lambda _: self.files_picker.pick_files(
                dialog_title="Seleziona file da convertire",
                allow_multiple=True,
            ),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Container(
                        bgcolor=ft.Colors.with_opacity(0.15, ft.Colors.INDIGO_400),
                        border_radius=50,
                        padding=14,
                        content=ft.Icon(
                            ft.Icons.UPLOAD_FILE_ROUNDED,
                            size=34,
                            color=ft.Colors.INDIGO_300,
                        ),
                    ),
                    ft.Text(
                        "Tocca per selezionare i file",
                        size=16,
                        weight=ft.FontWeight.W_600,
                        color=ft.Colors.WHITE,
                    ),
                    ft.Text(
                        "Video • Audio • Immagini • Documenti • Archivi",
                        size=12,
                        color=ft.Colors.GREY_400,
                        text_align=ft.TextAlign.CENTER,
                    ),
                ],
            ),
        )

        # Barra controllo formato batch dinamico
        self.detected_category_badge = ft.Container(
            bgcolor="#232838",
            border_radius=8,
            padding=ft.padding.symmetric(horizontal=10, vertical=6),
            content=ft.Text("Nessun file", size=12, color=ft.Colors.GREY_400),
        )

        self.global_format_dropdown = ft.Dropdown(
            label="Formato di destinazione",
            hint_text="Scegli formato",
            disabled=True,
            expand=True,
            border_radius=12,
            filled=True,
            bgcolor="#161922",
            on_change=self._on_global_format_changed,
        )

        format_controls_card = ft.Container(
            bgcolor="#161922",
            border_radius=14,
            padding=14,
            border=ft.border.all(1, "#262B38"),
            content=ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Configurazione Output", weight=ft.FontWeight.W_600, size=14),
                            self.detected_category_badge,
                        ],
                    ),
                    self.global_format_dropdown,
                ],
            ),
        )

        # Coda file selezionati
        self.queue_header_text = ft.Text(
            "Coda file (0)",
            size=14,
            weight=ft.FontWeight.W_600,
            color=ft.Colors.GREY_200,
        )
        self.queue_list_column = ft.Column(spacing=8)

        # Sezione Avanzamento & Azione Principale
        self.progress_bar = ft.ProgressBar(
            value=0.0,
            bar_height=8,
            border_radius=6,
            color=ft.Colors.INDIGO_400,
            bgcolor="#232838",
        )
        self.status_label = ft.Text(
            "Pronto per la conversione",
            size=12,
            color=ft.Colors.GREY_400,
        )

        self.convert_button = ft.ElevatedButton(
            text="Avvia Conversione",
            icon=ft.Icons.PLAY_ARROW_ROUNDED,
            disabled=True,
            height=50,
            style=ft.ButtonStyle(
                bgcolor={
                    ft.ControlState.DEFAULT: ft.Colors.INDIGO_500,
                    ft.ControlState.DISABLED: "#252A37",
                },
                color=ft.Colors.WHITE,
                shape=ft.RoundedRectangleBorder(radius=14),
            ),
            on_click=self._on_start_conversion,
            expand=True,
        )

        self.cancel_button = ft.OutlinedButton(
            text="Stop",
            icon=ft.Icons.STOP_ROUNDED,
            visible=False,
            height=50,
            style=ft.ButtonStyle(
                color=ft.Colors.RED_300,
                shape=ft.RoundedRectangleBorder(radius=14),
            ),
            on_click=self._on_cancel_conversion,
        )

        action_card = ft.Container(
            bgcolor="#161922",
            border_radius=14,
            padding=14,
            border=ft.border.all(1, "#262B38"),
            content=ft.Column(
                spacing=10,
                controls=[
                    self.status_label,
                    self.progress_bar,
                    ft.Row(
                        spacing=10,
                        controls=[self.convert_button, self.cancel_button],
                    ),
                ],
            ),
        )

        # Log essenziale in tempo reale
        self.log_text_view = ft.Text(
            value="",
            size=11,
            font_family="monospace",
            color=ft.Colors.GREY_300,
            selectable=True,
        )
        log_card = ft.Container(
            bgcolor="#12151E",
            border_radius=14,
            padding=12,
            border=ft.border.all(1, "#262B38"),
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=6,
                                controls=[
                                    ft.Icon(ft.Icons.TERMINAL_ROUNDED, size=16, color=ft.Colors.INDIGO_300),
                                    ft.Text("Log attività", size=12, weight=ft.FontWeight.W_600),
                                ],
                            ),
                            ft.TextButton(
                                "Pulisci",
                                on_click=self._on_clear_log,
                            ),
                        ],
                    ),
                    ft.Container(
                        height=130,
                        content=ft.ListView(
                            controls=[self.log_text_view],
                            auto_scroll=True,
                        ),
                    ),
                ],
            ),
        )

        # Contenitore principale responsive
        self.page.add(
            ft.SafeArea(
                content=ft.Container(
                    padding=ft.padding.all(14),
                    content=ft.Column(
                        spacing=14,
                        controls=[
                            storage_card,
                            select_area,
                            format_controls_card,
                            action_card,
                            self.queue_header_text,
                            self.queue_list_column,
                            log_card,
                        ],
                    ),
                )
            )
        )

    # -------------------------------------------------------------------------
    # GESTIONE EVENTI UI & FILEPICKER
    # -------------------------------------------------------------------------
    def _on_files_picked(self, e: ft.FilePickerResultEvent) -> None:
        if not e.files:
            return

        added_count = 0
        for picked in e.files:
            if not picked.path:
                self._append_log(f"[AVVISO] Percorso non accessibile per: {picked.name}")
                continue

            if any(item.input_path == picked.path for item in self.queue):
                continue

            category = detect_category(picked.path)
            formats = get_compatible_formats(picked.path)
            default_fmt = formats[0] if formats else ""

            self.queue.append(
                QueueItem(
                    input_path=picked.path,
                    file_name=picked.name,
                    size_bytes=picked.size or 0,
                    category=category,
                    compatible_formats=formats,
                    target_format=default_fmt,
                    status="In attesa" if formats else "Non supportato",
                )
            )
            added_count += 1

        if added_count > 0:
            self._append_log(f"Aggiunti {added_count} file alla coda.")
            self._sync_global_format_dropdown()
            self._refresh_queue_ui()
            self.page.update()

    def _on_directory_picked(self, e: ft.FilePickerResultEvent) -> None:
        if e.path:
            self.output_dir = e.path
            self.output_dir_text.value = self.output_dir
            self._append_log(f"Cartella destinazione aggiornata: {self.output_dir}")
            self.page.update()

    def _sync_global_format_dropdown(self) -> None:
        valid_items = [item for item in self.queue if item.compatible_formats]
        if not valid_items:
            self.global_format_dropdown.options = []
            self.global_format_dropdown.value = None
            self.global_format_dropdown.disabled = True
            self.convert_button.disabled = True
            self.detected_category_badge.content = ft.Text(
                "Nessun file valido", size=12, color=ft.Colors.GREY_400
            )
            return

        categories = {item.category for item in valid_items}
        if len(categories) == 1:
            cat = next(iter(categories))
            cat_color = CATEGORY_COLORS.get(cat, ft.Colors.INDIGO_300)
            self.detected_category_badge.content = ft.Text(
                f"Categoria: {cat}", size=12, weight=ft.FontWeight.BOLD, color=cat_color
            )
            # Intersezione ordinata dei formati compatibili
            common_formats = list(valid_items[0].compatible_formats)
            for item in valid_items[1:]:
                common_formats = [f for f in common_formats if f in item.compatible_formats]
        else:
            self.detected_category_badge.content = ft.Text(
                f"Misto ({len(categories)} categorie)",
                size=12,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.ORANGE_300,
            )
            seen = set()
            common_formats = []
            for item in valid_items:
                for fmt in item.compatible_formats:
                    if fmt not in seen:
                        seen.add(fmt)
                        common_formats.append(fmt)

        self.global_format_dropdown.options = [ft.dropdown.Option(fmt) for fmt in common_formats]
        self.global_format_dropdown.disabled = False
        if common_formats:
            selected = valid_items[0].target_format
            if selected not in common_formats:
                selected = common_formats[0]
            self.global_format_dropdown.value = selected
        self.convert_button.disabled = self.is_converting

    def _on_global_format_changed(self, e: ft.ControlEvent) -> None:
        chosen = e.control.value
        if not chosen:
            return
        for item in self.queue:
            if chosen in item.compatible_formats and item.status != "Completato":
                item.target_format = chosen
        self._refresh_queue_ui()
        self.page.update()

    def _on_item_format_changed(self, index: int, new_fmt: Optional[str]) -> None:
        if new_fmt and 0 <= index < len(self.queue):
            self.queue[index].target_format = new_fmt
            self.page.update()

    def _on_remove_item(self, index: int) -> None:
        if self.is_converting:
            return
        if 0 <= index < len(self.queue):
            removed = self.queue.pop(index)
            self._append_log(f"Rimosso dalla coda: {removed.file_name}")
            self._sync_global_format_dropdown()
            self._refresh_queue_ui()
            self.page.update()

    def _on_clear_queue(self, _: ft.ControlEvent) -> None:
        if self.is_converting:
            return
        self.queue.clear()
        self.progress_bar.value = 0.0
        self.status_label.value = "Coda svuotata"
        self._sync_global_format_dropdown()
        self._refresh_queue_ui()
        self.page.update()

    def _on_clear_log(self, _: ft.ControlEvent) -> None:
        self.log_lines.clear()
        self.log_text_view.value = ""
        self.page.update()

    def _refresh_queue_ui(self) -> None:
        self.queue_header_text.value = f"Coda file ({len(self.queue)})"
        self.queue_list_column.controls.clear()

        if not self.queue:
            self.queue_list_column.controls.append(
                ft.Container(
                    padding=16,
                    alignment=ft.alignment.center,
                    content=ft.Text(
                        "Nessun file selezionato.",
                        size=12,
                        color=ft.Colors.GREY_500,
                    ),
                )
            )
            return

        for idx, item in enumerate(self.queue):
            cat_color = CATEGORY_COLORS.get(item.category, ft.Colors.GREY_400)
            cat_icon = CATEGORY_ICONS.get(item.category, ft.Icons.INSERT_DRIVE_FILE_ROUNDED)

            status_color = {
                "In attesa": ft.Colors.GREY_400,
                "In corso": ft.Colors.INDIGO_300,
                "Completato": ft.Colors.GREEN_400,
                "Errore": ft.Colors.RED_400,
                "Non supportato": ft.Colors.ORANGE_400,
            }.get(item.status, ft.Colors.GREY_400)

            per_item_dropdown = ft.Dropdown(
                value=item.target_format if item.target_format in item.compatible_formats else None,
                options=[ft.dropdown.Option(f) for f in item.compatible_formats],
                disabled=self.is_converting or not item.compatible_formats,
                width=112,
                dense=True,
                text_size=12,
                border_radius=10,
                content_padding=ft.padding.symmetric(horizontal=8, vertical=4),
                on_change=lambda e, i=idx: self._on_item_format_changed(i, e.control.value),
            )

            trailing_controls: List[ft.Control] = [per_item_dropdown]

            if item.status == "Completato" and item.output_path:
                trailing_controls.append(
                    ft.IconButton(
                        icon=ft.Icons.OPEN_IN_NEW_ROUNDED,
                        icon_color=ft.Colors.GREEN_400,
                        tooltip="Apri / Condividi file",
                        on_click=lambda _, path=item.output_path: self._open_or_share_file(path),
                    )
                )
            else:
                trailing_controls.append(
                    ft.IconButton(
                        icon=ft.Icons.CLOSE_ROUNDED,
                        icon_size=18,
                        icon_color=ft.Colors.GREY_500,
                        disabled=self.is_converting,
                        tooltip="Rimuovi",
                        on_click=lambda _, i=idx: self._on_remove_item(i),
                    )
                )

            card = ft.Container(
                bgcolor="#161922",
                border_radius=12,
                padding=10,
                border=ft.border.all(1, "#262B38"),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(cat_icon, color=cat_color, size=26),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    item.file_name,
                                    size=13,
                                    weight=ft.FontWeight.W_600,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    f"{item.category} • {format_file_size(item.size_bytes)} • {item.status}",
                                    size=11,
                                    color=status_color,
                                ),
                            ],
                        ),
                        ft.Row(spacing=4, controls=trailing_controls),
                    ],
                ),
            )
            self.queue_list_column.controls.append(card)

    def _open_or_share_file(self, file_path: str) -> None:
        """Apre o condivide il file convertito tramite intent/URI Android."""
        path_obj = Path(file_path)
        if not path_obj.exists():
            self._show_snackbar("File non trovato sul dispositivo.", is_error=True)
            return

        try:
            self.page.launch_url(path_obj.as_uri())
            self._append_log(f"Apertura file: {path_obj.name}")
        except Exception:
            self.page.set_clipboard(str(path_obj))
            self._show_snackbar(f"Percorso copiato negli appunti: {path_obj}")

    def _show_snackbar(self, message: str, is_error: bool = False) -> None:
        snack = ft.SnackBar(
            content=ft.Text(message, color=ft.Colors.WHITE),
            bgcolor=ft.Colors.RED_700 if is_error else ft.Colors.INDIGO_700,
        )
        self.page.overlay.append(snack)
        snack.open = True
        self.page.update()

    def _append_log(self, message: str) -> None:
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_lines.append(f"[{timestamp}] {message}")
        if len(self.log_lines) > 120:
            self.log_lines.pop(0)
        self.log_text_view.value = "\n".join(self.log_lines)

    # -------------------------------------------------------------------------
    # ESECUZIONE BATCH NON-BLOCCANTE (asyncio.to_thread + page.update)
    # -------------------------------------------------------------------------
    async def _on_start_conversion(self, _: ft.ControlEvent) -> None:
        if self.is_converting:
            return

        convertible = [
            item for item in self.queue if item.compatible_formats and item.target_format
        ]
        if not convertible:
            self._show_snackbar("Nessun file valido da convertire.", is_error=True)
            return

        self.is_converting = True
        self.engine.reset_cancel()
        self.convert_button.disabled = True
        self.cancel_button.visible = True
        self.progress_bar.value = 0.0
        self._refresh_queue_ui()
        self.page.update()

        total = len(convertible)
        completed_ok = 0

        for idx, item in enumerate(convertible):
            if self.engine._cancel_requested:
                item.status = "Annullato"
                break

            item.status = "In corso"
            item.error_message = None
            self._refresh_queue_ui()
            self.status_label.value = f"[{idx + 1}/{total}] Conversione di {item.file_name}..."
            self.page.update()

            def _progress_hook(sub_ratio: float, msg: str, current_idx: int = idx) -> None:
                overall = (current_idx + sub_ratio) / total
                self.progress_bar.value = min(1.0, max(0.0, overall))
                self.status_label.value = f"[{current_idx + 1}/{total}] {msg}"
                self.page.update()

            try:
                out_file = await asyncio.to_thread(
                    self.engine.convert_file,
                    item.input_path,
                    item.target_format,
                    self.output_dir,
                    _progress_hook,
                )
                item.status = "Completato"
                item.output_path = out_file
                completed_ok += 1
                self._append_log(f"OK -> {Path(out_file).name}")
            except ConversionError as exc:
                item.status = "Errore"
                item.error_message = str(exc)
                self._append_log(f"ERRORE ({item.file_name}): {exc}")
            except Exception as exc:
                item.status = "Errore"
                item.error_message = str(exc)
                self._append_log(f"ERRORE IMPREVISTO ({item.file_name}): {exc}")

            self.progress_bar.value = (idx + 1) / total
            self._refresh_queue_ui()
            self.page.update()

        self.is_converting = False
        self.cancel_button.visible = False
        self.convert_button.disabled = False
        self.status_label.value = f"Completati {completed_ok}/{total} file in {self.output_dir}"
        self._refresh_queue_ui()
        self.page.update()

        if completed_ok > 0:
            self._show_snackbar(f"Conversione terminata: {completed_ok}/{total} file salvati!")

    def _on_cancel_conversion(self, _: ft.ControlEvent) -> None:
        if self.is_converting:
            self.engine.request_cancel()
            self._append_log("Richiesta interruzione conversione in corso...")
            self.status_label.value = "Annullamento in corso..."
            self.page.update()