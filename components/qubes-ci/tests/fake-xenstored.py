#!/usr/bin/python3
"""TEST DOUBLE of xenstored for tests/test-frontend-xenstore.sh: the XenStore
socket protocol on a Unix socket, for the requests that the CI frontend sends
(XS_DIRECTORY, XS_READ, XS_WATCH, XS_WRITE). A watch fires once when it is set
and then for each write to its path or below, as in xenstored. Each request is
logged as TYPE PATH.

usage: fake-xenstored.py serve SOCKET LOG NODES.json
       fake-xenstored.py write SOCKET PATH [VALUE]"""

import json
import socket
import socketserver
import struct
import sys
import threading

HEADER = struct.Struct("<IIII")
XS_DIRECTORY, XS_READ, XS_WATCH, XS_WRITE, XS_WATCH_EVENT, XS_ERROR = 1, 2, 4, 11, 15, 16
NAMES = {XS_DIRECTORY: "DIRECTORY", XS_READ: "READ", XS_WATCH: "WATCH", XS_WRITE: "WRITE"}


def recv_exact(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            return None
        data += chunk
    return data


def read_message(sock):
    header = recv_exact(sock, HEADER.size)
    if header is None:
        return None
    kind, req_id, tx_id, size = HEADER.unpack(header)
    payload = recv_exact(sock, size) if size else b""
    return None if payload is None else (kind, req_id, tx_id, payload)


class Store:
    def __init__(self, nodes, log):
        self.lock = threading.Lock()
        self.nodes = {}
        self.watches = []
        self.log = log
        for path, value in nodes.items():
            self.set(path, value)

    def set(self, path, value):
        parts = path.split("/")
        for i in range(1, len(parts)):
            self.nodes.setdefault("/".join(parts[:i]), "")
        self.nodes[path] = value

    def children(self, path):
        prefix = path + "/"
        return sorted({p[len(prefix):].split("/", 1)[0] for p in self.nodes if p.startswith(prefix)})


class Handler(socketserver.BaseRequestHandler):
    def setup(self):
        self.send_lock = threading.Lock()

    def send(self, kind, req_id, tx_id, payload):
        with self.send_lock:
            self.request.sendall(HEADER.pack(kind, req_id, tx_id, len(payload)) + payload)

    def handle(self):
        store = self.server.store
        while True:
            message = read_message(self.request)
            if message is None:
                return
            kind, req_id, tx_id, payload = message
            path = payload.split(b"\0", 1)[0].decode()
            with store.lock:
                store.log.write("{} {}\n".format(NAMES.get(kind, kind), path))
                store.log.flush()
                events = []
                if kind == XS_DIRECTORY and path in store.nodes:
                    kind, answer = kind, b"".join(name.encode() + b"\0" for name in store.children(path))
                elif kind == XS_READ and path in store.nodes:
                    answer = store.nodes[path].encode()
                elif kind == XS_WATCH:
                    token = payload.split(b"\0")[1]
                    store.watches.append((self, path, token))
                    answer = b"OK\0"
                    events = [(self, path, token)]
                elif kind == XS_WRITE:
                    store.set(path, payload.split(b"\0", 1)[1].decode() if b"\0" in payload else "")
                    answer = b"OK\0"
                    events = [(h, path, t) for h, watched, t in store.watches
                              if path == watched or path.startswith(watched + "/")]
                elif kind in (XS_DIRECTORY, XS_READ):
                    kind, answer = XS_ERROR, b"ENOENT\0"
                else:
                    kind, answer = XS_ERROR, b"ENOSYS\0"
                self.send(kind, req_id, tx_id, answer)
                for handler, event_path, token in events:
                    try:
                        handler.send(XS_WATCH_EVENT, 0, 0, event_path.encode() + b"\0" + token + b"\0")
                    except OSError:
                        pass


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(sock_path, log_path, nodes_path):
    with open(nodes_path, encoding="utf-8") as f:
        nodes = json.load(f)
    with open(log_path, "a", encoding="utf-8") as log:
        server = Server(sock_path, Handler)
        server.store = Store(nodes, log)
        server.serve_forever()


def write(sock_path, path, value):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(sock_path)
        payload = path.encode() + b"\0" + value.encode()
        s.sendall(HEADER.pack(XS_WRITE, 1, 0, len(payload)) + payload)
        message = read_message(s)
    if message is None or message[0] != XS_WRITE:
        raise SystemExit("write {} failed: {}".format(path, message))


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "serve":
        serve(*sys.argv[2:])
    elif len(sys.argv) in (4, 5) and sys.argv[1] == "write":
        write(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) == 5 else "")
    else:
        raise SystemExit(__doc__)
