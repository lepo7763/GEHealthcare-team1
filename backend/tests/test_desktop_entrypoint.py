"""The desktop entrypoint: argument handling, uvicorn wiring, and the stdin watchdog."""

import io

import iomt_desktop


def test_parse_args_defaults():
    args = iomt_desktop.parse_args([])

    assert args.host == "127.0.0.1"
    assert args.port == 8000
    assert args.frontend_dir is None
    assert args.watch_stdin is False


def test_parse_args_accepts_desktop_arguments():
    args = iomt_desktop.parse_args(
        [
            "--host",
            "127.0.0.1",
            "--port",
            "8123",
            "--frontend-dir",
            "/tmp/built-ui",
            "--watch-stdin",
        ]
    )

    assert args.port == 8123
    assert args.frontend_dir == "/tmp/built-ui"
    assert args.watch_stdin is True


def test_wait_for_stdin_eof_returns_for_a_missing_stream():
    iomt_desktop._wait_for_stdin_eof(None)


def test_wait_for_stdin_eof_returns_at_end_of_stream():
    iomt_desktop._wait_for_stdin_eof(io.BytesIO(b""))


def test_wait_for_stdin_eof_ignores_input_and_then_returns():
    # The parent never writes; this only proves data does not stop the watchdog.
    iomt_desktop._wait_for_stdin_eof(io.BytesIO(b"ignored"))


def test_main_configures_uvicorn_for_the_desktop(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>ui</title>")
    captured = {}

    class FakeServer:
        def __init__(self, config):
            captured["config"] = config

        def run(self):
            captured["ran"] = True

    monkeypatch.setattr(iomt_desktop.uvicorn, "Server", FakeServer)

    iomt_desktop.main(["--port", "8123", "--frontend-dir", str(tmp_path)])

    config = captured["config"]
    assert config.host == "127.0.0.1"
    assert config.port == 8123
    assert config.loop == "asyncio"
    assert config.http == "h11"
    assert config.access_log is False
    assert captured["ran"] is True
