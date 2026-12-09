"""Утилита запуска smart_hotel_search в один клик с автооткрытием браузера."""

import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _find_free_port(preferred: int = 8000) -> int:
    for port in (preferred, 8001, 8080, 8888, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                if port != 0:
                    return port
                sock.bind(("127.0.0.1", 0))
                return sock.getsockname()[1]
    return preferred


def _open_browser_when_ready(url: str) -> None:
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=1) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.35)


def main() -> None:
    """Запускает Uvicorn и открывает веб-интерфейс в браузере."""
    _configure_stdio()
    port = _find_free_port(8000)
    url = f"http://127.0.0.1:{port}"
    print(f"Сервер smart_hotel_search запускается на {url}")
    print("Браузер откроется автоматически. Для остановки нажмите Ctrl+C или закройте окно.")
    threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, reload=False)


if __name__ == "__main__":
    main()
