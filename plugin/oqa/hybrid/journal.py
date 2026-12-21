"""A framed append log. All mutations, including recovery, run under the scope lock."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
from uuid import uuid4

from ..runtime.platform import mutex

HEADER = struct.Struct(">QI32s")
LIMIT = 16 * 1024 * 1024


class Blocked(RuntimeError):
    pass


def pack(seq, event):
    body = json.dumps(event, separators=(",", ":"), allow_nan=False, sort_keys=True).encode()
    if len(body) > LIMIT:
        raise Blocked("Event too large")
    return HEADER.pack(seq, len(body), sha256(body).digest()) + body + b"\n"


def durable(stream, data):
    if stream.write(data) != len(data):
        raise OSError("Short journal write")
    stream.flush()
    os.fsync(stream.fileno())


class Log:
    def __init__(self, stream):
        self.stream = stream
        self.events = []

    def add(self, event):
        durable(self.stream, pack(len(self.events) + 1, event))
        self.events.append(event)

    def replay(self):
        while True:
            pos = self.stream.tell()
            head = self.stream.read(HEADER.size)
            if not head:
                return
            if len(head) != HEADER.size:
                return pos
            seq, size, digest = HEADER.unpack(head)
            if seq != len(self.events) + 1 or size > LIMIT:
                raise Blocked("Invalid journal sequence or frame length")
            data = self.stream.read(size + 1)
            if len(data) < size + 1:
                if b"\n" in data:
                    raise Blocked("Invalid frame boundary")
                return pos
            if data[-1:] != b"\n" or sha256(data[:-1]).digest() != digest:
                raise Blocked("Damaged journal")
            self.events.append(json.loads(data[:-1]))


class Journal:
    def __init__(self, root, scope):
        self.key = sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
        self.path = Path(root) / (self.key + ".log")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def locked(self):
        with mutex("hybrid-" + self.key):
            pending = self.path.with_suffix(".recovering")
            if pending.exists():
                raise Blocked("Interrupted journal recovery requires review")
            with self.path.open("a+b") as stream:
                stream.seek(0)
                log = Log(stream)
                pos = log.replay()
                if pos is not None:
                    stream.seek(pos)
                    tail = stream.read()
                    quarantine = self.path.with_suffix("." + uuid4().hex + ".partial")
                    with quarantine.open("xb") as out:
                        durable(out, tail)
                    with pending.open("xb") as out:
                        durable(out, quarantine.name.encode())
                    stream.truncate(pos)
                    stream.seek(0, 2)
                    log.add({"event": "torn", "file": quarantine.name, "offset": pos})
                    pending.unlink()
                yield log
