import ctypes
import sys

import customtkinter as ctk

from app import ConverterApp


def enable_windows_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("pacostastich.omniconvert.1.0")
        except Exception:
            pass


def main() -> None:
    enable_windows_dpi_awareness()
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("blue")

    app = ConverterApp()
    app.mainloop()


if __name__ == "__main__":
    main()