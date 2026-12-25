#!/usr/bin/env python3
"""Hybrid IPC for local high-speed pipelines (proper module, not demo).

Strategy (from Aion rule Gen 225):
- Small metadata/control messages (< 1KB by default) go over Unix Domain Socket.
- Large payload chunks go through shared memory (zero-copy handoff) referenced by metadata.

This provides a reusable local transport for engine components.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import threading
import time
import uuid
from multiprocessing import shared_memory
from typing import Any, Dict, Optional, Tuple

DEFAULT_UDS = "/tmp/aion_hybrid_ipc.sock"
MAGIC = b"AHIP1"
HDR = struct.Struct("!5sI")  # magic + length


def _send_frame(conn: socket.socket, obj: Dict[str, Any]) -> None:
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    conn.sendall(HDR.pack(MAGIC, len(payload)) + payload)


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("socket closed")
        buf.extend(chunk)
    return bytes(buf)


def _recv_frame(conn: socket.socket) -> Dict[str, Any]:
    magic, length = HDR.unpack(_recv_exact(conn, HDR.size))
    if magic != MAGIC:
        raise ValueError("bad frame magic")
    payload = _recv_exact(conn, length)
    return json.loads(payload.decode("utf-8"))


class HybridIPCServer:
    def __init__(self, uds_path: str = DEFAULT_UDS, metadata_limit: int = 1024):
        self.uds_path = uds_path
        self.metadata_limit = metadata_limit
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self.last_request: Optional[Dict[str, Any]] = None
        self.last_payload: Optional[bytes] = None

    def start(self) -> None:
        if os.path.exists(self.uds_path):
            os.unlink(self.uds_path)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(self.uds_path)
        sock.listen(16)
        self._sock = sock
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        assert self._sock is not None
        while self._running:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            req = _recv_frame(conn)
            self.last_request = req
            resp: Dict[str, Any] = {"ok": True, "type": req.get("type"), "id": req.get("id")}
            if req.get("transport") == "shm":
                name = req["shm_name"]
                size = int(req["size"])
                shm = shared_memory.SharedMemory(name=name)
                try:
                    self.last_payload = bytes(shm.buf[:size])
                    resp["received_bytes"] = size
                finally:
                    shm.close()
                # client owns unlink after ack
            else:
                self.last_payload = req.get("payload", "").encode("utf-8") if isinstance(req.get("payload"), str) else None
                resp["received_bytes"] = len(self.last_payload or b"")
            _send_frame(conn, resp)

    def stop(self) -> None:
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        if os.path.exists(self.uds_path):
            try:
                os.unlink(self.uds_path)
            except OSError:
                pass


class HybridIPCClient:
    def __init__(self, uds_path: str = DEFAULT_UDS, metadata_limit: int = 1024):
        self.uds_path = uds_path
        self.metadata_limit = metadata_limit

    def send(self, msg_type: str, metadata: Dict[str, Any], payload: bytes = b"") -> Dict[str, Any]:
        req: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "type": msg_type,
            "meta": metadata,
            "ts": time.time(),
        }
        shm = None
        try:
            if len(payload) > self.metadata_limit:
                shm = shared_memory.SharedMemory(create=True, size=len(payload))
                shm.buf[:len(payload)] = payload
                req.update({"transport": "shm", "shm_name": shm.name, "size": len(payload)})
            else:
                req.update({"transport": "uds", "payload": payload.decode("utf-8", "ignore")})
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.connect(self.uds_path)
                _send_frame(conn, req)
                resp = _recv_frame(conn)
            return resp
        finally:
            if shm is not None:
                shm.close()
                shm.unlink()


def self_test() -> Dict[str, Any]:
    uds = f"/tmp/aion_hybrid_ipc_{os.getpid()}.sock"
    srv = HybridIPCServer(uds_path=uds, metadata_limit=128)
    srv.start()
    time.sleep(0.05)
    cli = HybridIPCClient(uds_path=uds, metadata_limit=128)
    r1 = cli.send("meta", {"name": "small"}, b"hello")
    big = b"X" * 4096
    r2 = cli.send("chunk", {"name": "big"}, big)
    ok = r1.get("ok") and r2.get("ok") and srv.last_payload == big and r1.get("received_bytes") == 5
    srv.stop()
    return {"ok": bool(ok), "small": r1, "big": r2}


if __name__ == "__main__":
    print(json.dumps(self_test(), ensure_ascii=False))
