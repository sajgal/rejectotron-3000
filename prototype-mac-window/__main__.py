"""PROTOTYPE, throwaway. Starts the real select_tool.py for the Swift window.

Differences from running select_tool.py: a free port, a temporary answers folder, no creating of timelines,
and it stops when the app that started it is gone.
"""
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import select_tool as tool

tool.DATA = Path(sys.argv[1])
tool.PREVIEWS = tool.DATA / "previews"
tool.PREVIEWS.mkdir(parents=True, exist_ok=True)


def no_create(body):
    raise tool.ops.ResolveError("This is a prototype. It does not create timelines.")


tool.create = no_create

ThreadingHTTPServer.daemon_threads = True
server = ThreadingHTTPServer(("127.0.0.1", 0), tool.Handler)  # Port 0: macOS picks a free one.
port = server.server_address[1]
server.allowed_hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
server.previews = tool.Previews()


def stop_with_app():
    # The app holds the other end of this pipe. macOS closes it however the app ends, also after a crash.
    sys.stdin.buffer.read()
    running = server.previews.running
    if running:
        running[1].kill()
    os._exit(0)


threading.Thread(target=stop_with_app, daemon=True).start()
print("READY %d" % port, flush=True)
server.serve_forever()
