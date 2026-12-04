"""Reserve an unused loopback port and run DoseTrace on that same socket."""
import argparse
import json
import os
from pathlib import Path
import socket
import threading
import urllib.request
import webbrowser
import uvicorn

BASE = Path(__file__).resolve().parent


def reserve_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(('127.0.0.1', 0))
        sock.listen(128)
        return sock
    except Exception:
        sock.close()
        raise


def open_when_ready(url):
    import time
    for _ in range(120):
        try:
            with urllib.request.urlopen(url + '/api/health', timeout=1) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except OSError:
            time.sleep(.5)


def main():
    parser = argparse.ArgumentParser(description='Start DoseTrace on an automatically assigned free port.')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    os.chdir(BASE)
    sock = reserve_socket()
    port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    state_file = BASE / 'data/server.json'
    state_file.parent.mkdir(exist_ok=True)
    pending = state_file.with_name(f'server.{os.getpid()}.tmp')
    pending.write_text(json.dumps({'pid': os.getpid(), 'url': url, 'port': port}), encoding='utf-8')
    pending.replace(state_file)
    print(f'\nDoseTrace: {url}\nPort allocated automatically; existing listeners are untouched.\n', flush=True)
    if not args.no_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    try:
        uvicorn.Server(uvicorn.Config('app.main:app', host='127.0.0.1', port=port, access_log=False)).run(sockets=[sock])
    finally:
        sock.close()
        try:
            if json.loads(state_file.read_text())['pid'] == os.getpid():
                state_file.unlink()
        except (OSError, ValueError, KeyError):
            pass


if __name__ == '__main__':
    main()
