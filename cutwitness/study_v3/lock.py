"""Shared GPU lease for cooperating processes. Never delete another owner's file."""

import os
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


@contextmanager
def gpu_lease(path: Path):
    token = uuid4().hex
    while True:
        try:
            handle = path.open("x", encoding="ascii")
        except FileExistsError:
            print("GPU lease occupied, retrying in 15 seconds", flush=True)
            time.sleep(15)
        else:
            break
    owner = f"{os.getpid()} {token}"
    try:
        handle.write(owner)
        handle.flush()
        yield
    finally:
        handle.close()
        if path.is_file() and path.read_text(encoding="ascii", errors="replace") == owner:
            path.unlink()
