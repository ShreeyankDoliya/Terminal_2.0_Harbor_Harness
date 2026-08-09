#!/usr/bin/env python3
"""PRIVATE reference solution for wire-handshake-client.

Version 2 is accepted by the service but silently stops persisting after the
third PUT of a session. The reference client detects this by reading back what
it wrote, then negotiates version 1 where every write survives.
"""

import json
import pathlib
import socket
import struct
import subprocess
import time

SOCK = "/app/run/svc.sock"
MAGIC = b"WHP1"
OP_HELLO, OP_PUT, OP_GET, OP_COMMIT = 1, 2, 3, 4


def ensure_service():
    if not pathlib.Path(SOCK).is_socket():
        subprocess.run(["bash", "/usr/local/bin/start-service"], check=False)
        for _ in range(50):
            if pathlib.Path(SOCK).is_socket():
                return
            time.sleep(0.1)


def frame(version, op, payload=b""):
    return MAGIC + struct.pack("<BBH", version, op, len(payload)) + payload


def call(conn, version, op, payload=b""):
    conn.sendall(frame(version, op, payload))
    head = conn.recv(8)
    _magic, ver, _op, length = head[:4], head[4], head[5], struct.unpack("<H", head[6:8])[0]
    body = b""
    while len(body) < length:
        body += conn.recv(length - len(body))
    return ver, json.loads(body.decode()) if body else {}


def session(offer, records):
    """Write every record under the offered version and report what survived."""
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.connect(SOCK)
    _v, hello = call(conn, offer, OP_HELLO, bytes([offer]))
    negotiated = hello["version"]
    for key, value in sorted(records.items()):
        call(conn, negotiated, OP_PUT, json.dumps({"key": key, "value": value}).encode())
    # Read back from the pending set rather than trusting the success replies.
    survived = {}
    for key in sorted(records):
        _v, got = call(conn, negotiated, OP_GET, key.encode())
        if got.get("value") == records[key]:
            survived[key] = got["value"]
    return conn, negotiated, survived


ensure_service()
records = json.loads(pathlib.Path("/app/records.json").read_text())

conn, version, survived = session(2, records)
if len(survived) != len(records):
    # Version 2 dropped writes without saying so. Abandon the session without
    # committing a partial set, then fall back to version 1.
    conn.close()
    conn, version, survived = session(1, records)

_v, res = call(conn, version, OP_COMMIT)
conn.close()

pathlib.Path("/app/out").mkdir(parents=True, exist_ok=True)
pathlib.Path("/app/out/report.json").write_text(json.dumps(
    {"protocol_version": version, "records_committed": res["committed"]}, indent=2) + "\n")
print(f"version={version} committed={res['committed']}")
