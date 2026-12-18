import argparse
import os
import socket
import threading
import time
import webbrowser

import uvicorn
from filelock import FileLock, Timeout
from studio.config import DATA


def open_when_ready(port):
    for _ in range(240):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                webbrowser.open(f"http://127.0.0.1:{port}")
                return
        except OSError:
            time.sleep(0.25)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ReplayCut Studio")
    parser.add_argument("--open", action="store_true", help="Open the studio in your browser")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    DATA.mkdir(parents=True, exist_ok=True)
    print(f"ReplayCut storage folder  {DATA}", flush=True)
    try:
        with FileLock(DATA / "service.lock", timeout=0):
            if args.open:
                threading.Thread(target=open_when_ready, args=(args.port,), daemon=True).start()
            uvicorn.run("studio.api:app", host="127.0.0.1", port=args.port, access_log=False)
    except Timeout:
        print("ReplayCut is already using this data directory.")
        if args.open:
            webbrowser.open(f"http://127.0.0.1:{args.port}")
