import os
import sys

import pytest

from telemetry_diff.compare import main

# Stands in for Weaver: saves one span if anything was posted to the OTLP port.
FAKE_WEAVER = f"""#!{sys.executable}
import sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

option = lambda name: sys.argv[sys.argv.index(name) + 1]
received = []

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.send_response(200)
        self.end_headers()
        if self.path == "/stop":
            threading.Thread(target=admin.shutdown).start()
        else:
            received.append(self.path)

    def log_message(self, *args):
        pass

def serve(name):
    return HTTPServer(("127.0.0.1", int(option(name))), Handler)

for server in (serve("--otlp-grpc-port"), serve("--otlp-http-port")):
    threading.Thread(target=server.serve_forever, daemon=True).start()
admin = serve("--admin-port")
admin.serve_forever()
text = "file_format: definition/2\\n"
if received:
    text += "spans:\\n- type: chat\\n  kind: client\\n"
Path(option("--output"), "registry.yaml").write_text(text)
"""

SEND = """
import os, urllib.request
url = os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] + "/v1/traces"
urllib.request.urlopen(url, data=b"x").close()
"""


@pytest.fixture
def weaver(tmp_path, monkeypatch):
    file = tmp_path / "bin" / "weaver"
    file.parent.mkdir()
    file.write_text(FAKE_WEAVER)
    file.chmod(0o755)
    monkeypatch.setenv("PATH", str(file.parent), prepend=os.pathsep)


def _record(output, code, *options):
    return main(
        ["record", "--output", str(output), *options, "--", sys.executable, "-c", code]
    )


@pytest.mark.parametrize("protocol", ["http/protobuf", "grpc"])
def test_saves_a_recording(weaver, tmp_path, capsys, protocol):
    output = tmp_path / "before"
    check = f"assert os.environ['OTEL_EXPORTER_OTLP_PROTOCOL'] == '{protocol}'"
    assert _record(output, SEND + check, "--protocol", protocol) == 0
    assert "Saved 1 spans, 0 metrics, 0 events" in capsys.readouterr().out
    assert main(["compare", str(output), str(output)]) == 0


def test_ignores_the_usual_backend(weaver, tmp_path, monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://backend.invalid")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://backend.invalid")
    check = "assert 'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT' not in os.environ"
    assert _record(tmp_path / "before", SEND + check) == 0


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("pass", "no telemetry arrived"),
        (SEND + "raise SystemExit(3)", "failed with exit code 3"),
    ],
)
def test_failure_keeps_the_previous_recording(weaver, tmp_path, capsys, code, message):
    saved = tmp_path / "registry.yaml"
    saved.write_text("previous")
    assert _record(tmp_path, code) == 2
    assert message in capsys.readouterr().err
    assert saved.read_text() == "previous"


def test_unknown_command(weaver, tmp_path, capsys):
    assert main(["record", "--output", str(tmp_path), "--", "no-such-command"]) == 2
    assert "could not run no-such-command" in capsys.readouterr().err


def test_missing_command(tmp_path, capsys):
    assert main(["record", "--output", str(tmp_path)]) == 2
    assert "add the command to run" in capsys.readouterr().err


def test_weaver_not_installed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert _record(tmp_path, "pass") == 2
    assert "weaver is not installed" in capsys.readouterr().err


def test_weaver_does_not_start(weaver, tmp_path, capsys):
    (tmp_path / "bin" / "weaver").write_text(
        f"#!{sys.executable}\nraise SystemExit('bad option')"
    )
    assert _record(tmp_path, "pass") == 2
    assert "weaver did not start:\nbad option" in capsys.readouterr().err
