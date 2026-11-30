"""The GUI window: `acr-map-generator-gui [route file]`. ACRMG_GUI_DEBUG=1 opens the web inspector."""

from __future__ import annotations

import os
import sys
from pathlib import Path

WEB = Path(__file__).parent / "web"
ICON = Path(__file__).parent / "icon.ico"  # from assets/icon/acrmg.svg (16-24 px: acrmg-small.svg)


def main() -> None:
    try:
        import webview
    except ImportError:
        sys.exit("the GUI needs pywebview: uv run --extra gui acr-map-generator-gui")
    from .api import Api

    api = Api(sys.argv[1] if len(sys.argv) > 1 else None)
    window = webview.create_window(
        "ACR Map Generator", str(WEB / "index.html"), js_api=api, width=1400, height=900, min_size=(900, 600)
    )
    api._window = window
    clear_web_cache(storage_dir())
    webview.start(
        http_server=True,
        icon=str(ICON),
        debug=os.environ.get("ACRMG_GUI_DEBUG") == "1",
        private_mode=False,  # keeps per-viewer settings (panel width) between runs
        storage_path=str(storage_dir()),  # the app's own browser data: not shared with other WebView2 windows
    )


def storage_dir() -> Path:
    """The window's browser data folder: %LOCALAPPDATA%/ACRMapGenerator/webview (ACRMG_GUI_STORAGE overrides)."""
    if os.environ.get("ACRMG_GUI_STORAGE"):
        return Path(os.environ["ACRMG_GUI_STORAGE"])
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    path = base / "ACRMapGenerator" / "webview"
    path.mkdir(parents=True, exist_ok=True)
    return path


def clear_web_cache(storage: Path) -> None:
    """Drop the window's cached page files (HTML, scripts, styles) so a changed app never mixes old and new ones;
    the per-viewer settings (Local Storage) stay. A cache folder another window still uses (its files open) is left
    whole: deleting part of it corrupts it, and the page then fails to load its own scripts (ERR_CACHE_READ_FAILURE).
    Each folder is first moved aside in one step, then deleted."""
    import os
    import shutil

    base = storage / "EBWebView" / "Default"
    for old in base.glob("*.old-*"):  # left over from a run that could not delete them
        shutil.rmtree(old, ignore_errors=True)
    for name in ("Cache", "Code Cache", "GPUCache"):
        d = base / name
        if not d.exists():
            continue
        aside = base / f"{name}.old-{os.getpid()}"
        try:
            d.rename(aside)  # fails (nothing changed) while another window has files in it open
        except OSError:
            print(f"web cache {name!r} in use by another window: kept")
            continue
        shutil.rmtree(aside, ignore_errors=True)


if __name__ == "__main__":
    main()
