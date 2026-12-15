from pathlib import Path
import flet as ft

from app import OmniConvertApp


def main(page: ft.Page) -> None:
    assets_path = str(Path(__file__).resolve().parent / "assets")
    OmniConvertApp(page=page, assets_dir=assets_path)


if __name__ == "__main__":
    ft.app(target=main, assets_dir="assets")