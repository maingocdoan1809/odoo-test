"""An append-only event log, one JSON object per line, flushed to disk before the call returns.

The intent of a command is written before the browser acts, and its result after. A torn last line (a crash mid-write) is ignored on read.
"""
import json
import os
import time
from pathlib import Path


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seq = len(self.events())

    def events(self):
        if not self.path.is_file():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                break
        return rows

    def add(self, event, **details):
        self.seq += 1
        row = {"seq": self.seq, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **details}
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return row
