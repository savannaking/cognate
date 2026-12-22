"""Runs dna-api for the desktop app, on 127.0.0.1 only.

    python serve.py <port>      (DNA_API_DATABASE_URL says which database)

The app holds the other end of stdin. When the app goes away, even by crashing, stdin closes
and this stops too, so nothing is left running.
"""
import os
import sys
import threading

import uvicorn


def stop_with_the_app():
    while sys.stdin.buffer.read(1024):
        pass
    os._exit(0)


if __name__ == "__main__":
    threading.Thread(target=stop_with_the_app, daemon=True).start()
    uvicorn.run("dna_api.app:app", host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
