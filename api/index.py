from __future__ import annotations

import traceback
from threading import Lock
from urllib.parse import parse_qsl, urlencode, urlsplit

from app import FutScoresHandler, init_database


_init_lock = Lock()
_initialized = False


def restore_original_path(path: str) -> str:
    query_items = parse_qsl(urlsplit(path).query, keep_blank_values=True)
    original_path = next(
        (value for key, value in query_items if key == "_route"),
        None,
    )
    if original_path is None:
        return path
    original_query = [
        (key, value) for key, value in query_items if key != "_route"
    ]
    if original_query:
        return f"{original_path}?{urlencode(original_query)}"
    return original_path


class handler(FutScoresHandler):
    def parse_request(self) -> bool:
        global _initialized

        if not super().parse_request():
            return False
        self.path = restore_original_path(self.path)
        # HTML/CSS/JS e páginas institucionais não dependem do Neon.
        if not urlsplit(self.path).path.startswith("/api/"):
            return True
        if not _initialized:
            with _init_lock:
                if not _initialized:
                    try:
                        init_database()
                    except Exception:
                        traceback.print_exc()
                        self._send(503, {"error": "Banco de dados temporariamente indisponível. Tente novamente mais tarde."})
                        return False
                    _initialized = True
        return True
