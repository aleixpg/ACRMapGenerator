"""The GUI window: `acr-map-generator-gui [route file]`. ACRMG_GUI_DEBUG=1 opens the web inspector."""

from __future__ import annotations

import os
import sys
from pathlib import Path

WEB = Path(__file__).parent / "web"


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
    webview.start(http_server=True, debug=os.environ.get("ACRMG_GUI_DEBUG") == "1")


if __name__ == "__main__":
    main()
