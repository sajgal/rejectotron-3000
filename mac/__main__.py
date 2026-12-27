"""Starts select_tool.py for the Mac app. Swift runs this folder with Resolve's Python.

The first line on standard input is the secret that every request must carry. The app then keeps that pipe open.
macOS closes it however the app ends, and that stops this program.
"""
import argparse
import os
import sys
import threading
from pathlib import Path

import select_tool


def stop_with_app(server):
    sys.stdin.buffer.read()
    server.previews.stop()
    # A clean timeline that is being created, or a decision that is being saved, is finished first.
    select_tool.MUST_FINISH.acquire()
    os._exit(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="folder for the decisions")
    parser.add_argument("--previews", type=Path, required=True, help="folder for the previews")
    parser.add_argument("--preview-program", type=Path, required=True, help="the program that makes the previews")
    args = parser.parse_args()

    secret = sys.stdin.buffer.readline().decode().strip()
    if not secret:
        sys.exit("The app did not send a secret.")

    select_tool.DATA = args.data
    select_tool.PREVIEWS = args.previews
    select_tool.PREVIEW_PROGRAM = args.preview_program
    server = select_tool.make_server(0, secret)  # Port 0: macOS picks a free one.
    threading.Thread(target=stop_with_app, args=[server], daemon=True).start()
    print("READY %d" % server.server_port, flush=True)
    server.serve_forever()


main()
