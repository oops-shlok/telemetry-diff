"""Record the telemetry of a command with `weaver registry infer`."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import yaml

HOST = "127.0.0.1"
START_TIMEOUT = 15
STOP_TIMEOUT = 60


class RecordError(Exception):
    """The recording could not be made."""


def record(command: list[str], output: Path, protocol: str) -> dict[str, int]:
    """Run a command and save the telemetry it sends to `output`/registry.yaml.

    Returns how many spans, metrics and events were found.
    """
    weaver = shutil.which("weaver")
    if weaver is None:
        raise RecordError(
            "weaver is not installed, get it from "
            "https://github.com/open-telemetry/weaver/releases"
        )
    grpc_port, http_port, admin_port = _free_ports(3)
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder, "weaver.log")
        with log.open("w") as log_file:
            process = subprocess.Popen(
                [
                    *(weaver, "registry", "infer", "--output", folder),
                    *("--otlp-grpc-port", str(grpc_port)),
                    *("--otlp-http-port", str(http_port)),
                    *("--admin-port", str(admin_port)),
                    *("--inactivity-timeout", "0"),
                ],
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        try:
            _wait_until_ready(process, (grpc_port, http_port, admin_port), log)
            port = grpc_port if protocol == "grpc" else http_port
            _run(command, _environment(f"http://{HOST}:{port}", protocol))
            _stop(process, admin_port, log)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
        file = Path(folder, "registry.yaml")
        found = _count(file)
        if not any(found.values()):
            raise RecordError(
                "no telemetry arrived, check that your app exports it over OTLP "
                f"and uses {protocol}"
            )
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, output / "registry.yaml")
    return found


def _count(file: Path) -> dict[str, int]:
    data = yaml.safe_load(file.read_text(encoding="utf-8")) if file.exists() else {}
    return {name: len(data.get(name, [])) for name in ("spans", "metrics", "events")}


def _free_ports(count: int) -> list[int]:
    sockets = [socket.create_server((HOST, 0)) for _ in range(count)]
    ports = [sock.getsockname()[1] for sock in sockets]
    for sock in sockets:
        sock.close()
    return ports


def _wait_until_ready(
    process: subprocess.Popen[bytes], ports: tuple[int, ...], log: Path
) -> None:
    deadline = time.monotonic() + START_TIMEOUT
    for port in ports:
        while True:
            if process.poll() is not None or time.monotonic() > deadline:
                raise RecordError(f"weaver did not start:\n{log.read_text()}")
            try:
                socket.create_connection((HOST, port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)


def _environment(endpoint: str, protocol: str) -> dict[str, str]:
    # Per-signal settings win over the general ones, so they would send telemetry
    # to the app's usual backend instead of the recording.
    overrides = tuple(
        f"OTEL_EXPORTER_OTLP_{signal}_" for signal in ("TRACES", "METRICS", "LOGS")
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(overrides)}
    env["OTEL_EXPORTER_OTLP_ENDPOINT"] = endpoint
    env["OTEL_EXPORTER_OTLP_PROTOCOL"] = protocol
    return env


def _run(command: list[str], env: dict[str, str]) -> None:
    try:
        code = subprocess.run(command, check=False, env=env).returncode
    except OSError as error:
        raise RecordError(f"could not run {command[0]}: {error}") from error
    if code != 0:
        raise RecordError(f"{command[0]} failed with exit code {code}, nothing saved")


def _stop(process: subprocess.Popen[bytes], admin_port: int, log: Path) -> None:
    request = urllib.request.Request(f"http://{HOST}:{admin_port}/stop", method="POST")
    # Bypass any HTTP proxy configured for the machine.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(request, timeout=STOP_TIMEOUT).close()
        code = process.wait(STOP_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RecordError(f"weaver did not stop: {error}") from error
    if code != 0:
        raise RecordError(f"weaver failed:\n{log.read_text()}")
