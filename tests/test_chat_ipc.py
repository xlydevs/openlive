"""The chat bridge must read mpv's events and write commands over one connection (Windows: one pipe client)."""
import asyncio
import json
import os
import queue
import socket
import sys
import threading
import time

import pytest

from openlive import chat


def _wait(events, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            return events.get(timeout=0.1)
        except queue.Empty:
            continue
    raise AssertionError("no event from the fake mpv")


@pytest.mark.skipif(sys.platform == "win32", reason="Unix socket")
def test_socket_reads_events_and_writes_on_the_same_connection():
    import tempfile
    path = os.path.join(tempfile.mkdtemp(dir="/tmp"), "ipc")  # pytest's tmp_path is too long for a socket on macOS
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(path)
    srv.listen(2)
    got = []

    def serve():
        conn, _ = srv.accept()
        f = conn.makefile("rb")
        got.append(json.loads(f.readline()))
        conn.sendall(b'{"event":"property-change","name":"osd-dimensions"}\n')
    threading.Thread(target=serve, daemon=True).start()
    events = queue.Queue()
    mpv = chat.Mpv(path, events, wait=5)
    mpv.send(["observe_property", 1, "osd-dimensions"])
    assert _wait(events) == ("mpv", {"event": "property-change", "name": "osd-dimensions"})
    assert got == [{"command": ["observe_property", 1, "osd-dimensions"]}]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named pipe")
def test_named_pipe_reads_events_and_writes_on_the_same_client():
    path = rf"\\.\pipe\openlive-test-{os.getpid()}"
    clients, got = [], []
    loop = asyncio.ProactorEventLoop()

    class Server(asyncio.Protocol):
        def connection_made(self, transport):
            clients.append(transport)
            self.transport = transport

        def data_received(self, data):
            got.append(json.loads(data.splitlines()[0]))  # answer on the client that asked, like mpv
            self.transport.write(b'{"event":"property-change","name":"osd-dimensions"}\n')

    def serve():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(loop.start_serving_pipe(Server, path))
        loop.run_forever()
    threading.Thread(target=serve, daemon=True).start()
    time.sleep(0.3)
    events = queue.Queue()
    mpv = chat.Mpv(path, events, wait=5)
    mpv.send(["observe_property", 1, "osd-dimensions"])
    assert _wait(events) == ("mpv", {"event": "property-change", "name": "osd-dimensions"})
    assert got == [{"command": ["observe_property", 1, "osd-dimensions"]}] and len(clients) == 1
    loop.call_soon_threadsafe(loop.stop)
