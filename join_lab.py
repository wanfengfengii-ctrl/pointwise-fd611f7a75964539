"""Two cue stations and a controllable loopback relay for rehearsals."""
import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
from subprocess import PIPE, Popen, TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

from runs.http import serve

HOST = "127.0.0.1"
SOURCE_TABLE = [{"keys": ["A", "X"], "prompt": "推景"}]
TARGET_TABLE = [{"keys": ["B", "A"], "prompt": "收幕"},
                {"keys": ["B", "C"], "prompt": "侧灯"}]


def key(event_id, value):
    return {"event_id": event_id, "kind": "key", "key": value}


def calls(reply):
    return [call for receipt in reply["receipts"] for call in receipt["calls"]]


def request(port, route, data=None, *, expected=200):
    conn = HTTPConnection(HOST, port, timeout=10)
    try:
        if data is None:
            conn.request("GET", route)
        else:
            conn.request("POST", route, json.dumps(data).encode("utf-8"),
                         {"Content-Type": "application/json"})
        reply = conn.getresponse()
        body = json.loads(reply.read())
        if reply.status != expected:
            raise AssertionError((route, expected, reply.status, body))
        return body
    finally:
        conn.close()


@dataclass
class Gate:
    phase: str
    path: str | None = None
    status: int | None = None
    drop: bool = False
    arrived: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)


class Forwarder(BaseHTTPRequestHandler):
    def do_GET(self):
        self.forward()

    def do_POST(self):
        self.forward()

    def log_message(self, *args):
        pass

    def forward(self):
        if self.server.hit("request", self.path):
            return
        port = self.server.target_port
        if self.server.offline or port is None:
            self.reply(503, b'{"error":"fixture_offline"}', "application/json")
            return
        length = self.headers.get("Content-Length")
        payload = self.rfile.read(int(length)) if length is not None else None
        headers = {name: value for name, value in self.headers.items()
                   if name.lower() not in {"connection", "host", "content-length", "transfer-encoding"}}
        conn = HTTPConnection(HOST, port, timeout=10)
        try:
            conn.request(self.command, self.path, payload, headers)
            upstream = conn.getresponse()
            status, body = upstream.status, upstream.read()
            content_type = upstream.getheader("Content-Type", "application/json")
        except (OSError, HTTPException):
            self.reply(503, b'{"error":"fixture_upstream"}', "application/json")
            return
        finally:
            conn.close()
        if not self.server.hit("reply", self.path, status):
            self.reply(status, body, content_type)

    def reply(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Relay(ThreadingHTTPServer):
    def __init__(self):
        super().__init__((HOST, 0), Forwarder)
        self.target_port = None
        self.offline = False
        self._gate = None
        self._lock = Lock()

    def arm(self, phase, *, path=None, status=None, pause=False, drop=False):
        """Intercept one matching request before forwarding, or reply after reading."""
        if phase not in {"request", "reply"} or (phase == "request" and status is not None):
            raise ValueError("invalid relay phase or status filter")
        gate = Gate(phase, path, status, drop)
        if not pause:
            gate.release.set()
        with self._lock:
            if self._gate is not None:
                raise RuntimeError("relay already has a pending gate")
            self._gate = gate
        return gate

    def hit(self, phase, path, status=None):
        with self._lock:
            gate = self._gate
            if (gate is None or gate.phase != phase
                    or (gate.path is not None and gate.path != path)
                    or (gate.status is not None and gate.status != status)):
                return False
            self._gate = None
        gate.arrived.set()
        return not gate.release.wait(10) or gate.drop


@contextmanager
def live_relay():
    with Relay() as relay:
        thread = Thread(target=relay.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield relay
        finally:
            relay.shutdown()
            thread.join()


class Rehearsal:
    def __init__(self, directory, links, client):
        self.directory = directory
        self.links = links
        self.client = client
        self.processes = {}

    def start(self, role):
        if role in self.processes:
            raise RuntimeError(f"{role} is already started")
        other = "target" if role == "source" else "source"
        env = dict(os.environ, CUE_PEER_URL=f"http://{HOST}:{self.links[other].server_port}")
        process = Popen([sys.executable, "-B", "-m", "runs.http", "--db",
                         str(self.directory / f"{role}.sqlite3"), "--port", "0"],
                        env=env, stdout=PIPE)
        self.processes[role] = process
        with DefaultSelector() as selector:
            selector.register(process.stdout, EVENT_READ)
            if not selector.select(10):
                raise RuntimeError(f"{role} did not announce its HTTP port")
            greeting = process.stdout.readline().decode("utf-8").strip()
        prefix = "Listening at "
        if not greeting.startswith(prefix):
            raise RuntimeError(f"{role} startup failed: {greeting!r}")
        url = urlsplit(greeting[len(prefix):])
        if url.scheme != "http" or url.hostname != HOST or not url.port:
            raise RuntimeError(f"invalid startup address for {role}: {greeting!r}")
        self.links[role].target_port = url.port
        if role == "source":
            self.client.target_port = url.port

    def stop(self, role):
        self.links[role].target_port = None
        if role == "source":
            self.client.target_port = None
        process = self.processes.pop(role, None)
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        finally:
            process.stdout.close()

    def restart(self, role):
        self.stop(role)
        self.start(role)

    def ask(self, role, route, data=None, *, expected=200):
        port = self.links[role].target_port
        if port is None:
            raise RuntimeError(f"{role} is stopped")
        return request(port, route, data, expected=expected)


@contextmanager
def rehearsal():
    with TemporaryDirectory() as directory, ExitStack() as stack:
        links = {role: stack.enter_context(live_relay()) for role in ("source", "target")}
        client = stack.enter_context(live_relay())
        lab = Rehearsal(Path(directory), links, client)
        for role in links:
            stack.callback(lab.stop, role)
            lab.start(role)
        yield lab


def open_round(lab, role, run_id, definitions, *, pilot=False):
    edition = lab.ask(role, "/freeze", {"definitions": definitions})["edition_id"]
    payload = {"run_id": run_id, "edition_id": edition}
    if pilot:
        payload["join_enabled"] = True
    result = lab.ask(role, "/open", payload)
    assert result["run_id"] == run_id and result["current_edition_id"] == edition, result
    return edition


def keys(lab, role, run_id, *events, expected=200):
    return lab.ask(role, "/keys", {"run_id": run_id, "events": events}, expected=expected)


def seal_and_read(lab, role, run_id):
    seal = lab.ask(role, "/seal", {"run_id": run_id, "request_id": "close"})
    return lab.ask(role, f"/book?book_id={seal['book_id']}")


def ordinary_demo():
    with rehearsal() as lab:
        open_round(lab, "source", "S", SOURCE_TABLE)
        open_round(lab, "target", "T", TARGET_TABLE)
        a = keys(lab, "source", "S", key("a", "A"))
        b = keys(lab, "target", "T", key("b", "B"))
        assert calls(a) == calls(b) == [], (a, b)
        fault = lab.client.arm("reply", path="/keys", status=200, drop=True)
        try:
            request(lab.client.server_port, "/keys", {"run_id": "S", "events": [key("x", "X")]})
        except RemoteDisconnected:
            assert fault.arrived.is_set()
        else:
            raise AssertionError("fixture did not drop the committed reply")
        lab.restart("source")
        assert keys(lab, "source", "S", key("a", "A")) == a
        source = calls(keys(lab, "source", "S", key("x", "X")))
        target = calls(keys(lab, "target", "T", key("c", "C")))
        assert [(c["prompt"], c["event_ids"]) for c in source] == [("推景", ["a", "x"])], source
        assert [(c["prompt"], c["event_ids"]) for c in target] == [("侧灯", ["b", "c"])], target
        books = {role: seal_and_read(lab, role, run_id)["entries"]
                 for role, run_id in (("source", "S"), ("target", "T"))}
        assert books == {"source": source, "target": target}, books
        print(json.dumps(books, ensure_ascii=False))


def runtime_server(port):
    with TemporaryDirectory() as directory, serve(Path(directory) / "rehearsal.sqlite3", port) as server:
        class WithHealth(server.RequestHandlerClass):
            def do_GET(self):
                if self.path == "/health":
                    self._send_json(200, {"ready": True})
                else:
                    super().do_GET()

        server.RequestHandlerClass = WithHealth
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="action")
    launch = subparsers.add_parser("serve")
    launch.add_argument("--host", choices=(HOST,), default=HOST)
    launch.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.action == "serve":
        runtime_server(args.port)
    else:
        ordinary_demo()


if __name__ == "__main__":
    main()
