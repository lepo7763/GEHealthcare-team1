"""Desktop entrypoint for the IoMT Analysis Tool backend.

Electron runs this instead of the uvicorn command line. It takes the loopback port
and the built frontend directory from the parent, serves the API and the UI from one
origin, and — with --watch-stdin — exits when the parent closes that pipe, so a
crashed Electron never leaves an orphaned backend holding the port.

This module is also the PyInstaller entry point.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
from typing import BinaryIO, Optional

import uvicorn

from app.main import create_app


def _wait_for_stdin_eof(stream: Optional[BinaryIO]) -> None:
    """Block until `stream` reaches EOF. Anything the parent writes is ignored."""
    if stream is None:
        return
    try:
        # Read in small chunks: the parent never sends data, it only closes the pipe.
        while stream.read(1):
            pass
    except (OSError, ValueError):
        # A closed or unusable stdin means the parent is gone, same as EOF.
        pass


def _exit_when_parent_closes_stdin() -> None:
    _wait_for_stdin_eof(getattr(sys.stdin, "buffer", sys.stdin))
    # os._exit: the watchdog is a daemon thread and the server loop would otherwise
    # keep running after the parent that owns it has gone away.
    os._exit(0)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="iomt-backend",
        description="IoMT Analysis Tool backend (started by the desktop app or manually).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interface to bind. The desktop app uses loopback only (default: %(default)s).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to listen on (default: %(default)s).",
    )
    parser.add_argument(
        "--frontend-dir",
        default=None,
        help="Directory of the built React app to serve at /. Omit to serve the API only.",
    )
    parser.add_argument(
        "--watch-stdin",
        action="store_true",
        help="Exit when stdin closes. The desktop app sets this to avoid orphaned processes.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)

    app = create_app(frontend_dir=args.frontend_dir)

    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        # Explicit and boring on purpose: PyInstaller does not bundle uvloop, and h11 is
        # the only HTTP implementation this app needs. This also avoids the CLI's
        # auto-detection, which would import optional packages we do not ship.
        loop="asyncio",
        http="h11",
        log_level="info",
        # The UI polls /api/logs/progress and /api/resource-usage; per-request access
        # lines would bury real errors in the desktop log.
        access_log=False,
    )

    if args.watch_stdin:
        threading.Thread(
            target=_exit_when_parent_closes_stdin,
            name="parent-watchdog",
            daemon=True,
        ).start()

    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
