"""How the server picks the protocol when a client probes first.

A 2026-07-28 client sends `server/discover` and, if no answer comes in time, falls back to
`initialize` on the same connection. A slow-starting server (the onefile exe takes several
seconds) then finds both waiting. The `initialize` must win: the client has given up on
the probe.
"""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading

PROBE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "server/discover",
    "params": {
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    },
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 2,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}


def _start():
    proc = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.argv = ['ifs-dev-mcp']; from ifs_dev_mcp.server import main; main()"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    lines: queue.Queue[dict] = queue.Queue()

    def read():
        for line in proc.stdout:
            lines.put(json.loads(line))

    threading.Thread(target=read, daemon=True).start()
    return proc, lines


def _answer(lines: queue.Queue[dict], id_: int, timeout: float = 60) -> dict:
    while True:
        msg = lines.get(timeout=timeout)
        if msg.get("id") == id_:
            return msg


def _send(proc, *msgs):
    proc.stdin.write(b"".join(json.dumps(m).encode() + b"\n" for m in msgs))
    proc.stdin.flush()


def _stop(proc):
    proc.stdin.close()
    try:
        proc.wait(30)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_initialize_after_unanswered_probe_is_accepted():
    proc, lines = _start()
    try:
        # Both are in the pipe before the server has started reading.
        _send(proc, PROBE, INITIALIZE)
        answer = _answer(lines, 2)
        assert "error" not in answer, answer
        assert answer["result"]["serverInfo"]["name"] == "ifs-dev-mcp"
    finally:
        _stop(proc)


def test_probe_alone_still_gets_the_modern_protocol():
    proc, lines = _start()
    try:
        _send(proc, PROBE)
        answer = _answer(lines, 1)
        assert "error" not in answer, answer
        assert "2026-07-28" in json.dumps(answer["result"])
    finally:
        _stop(proc)
