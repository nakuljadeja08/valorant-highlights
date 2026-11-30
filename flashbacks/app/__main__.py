"""Open the Flashbacks homepage: python -m flashbacks.app [--port 8765] [--no-browser]"""
import argparse
import threading
import webbrowser


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    a = ap.parse_args()

    import uvicorn

    from .server import create_app
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Flashbacks is running at {url}  (Ctrl+C to stop)", flush=True)
    if not a.no_browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    # only on this computer: never 0.0.0.0
    uvicorn.run(create_app(), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
