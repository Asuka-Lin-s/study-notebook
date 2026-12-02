# -*- coding: utf-8 -*-
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

def atomic_write_text(path, text):
    path = Path(path)
    fd, temp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def read_index(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or any(
        not isinstance(v, dict) or not k or "/" in k or "\\" in k
        for k, v in data.items()
    ):
        raise ValueError("Invalid index")
    return data

def save_index_atomic(path, data):
    path = Path(path)
    if path.exists():
        try:
            read_index(path)
        except (ValueError, OSError):
            pass
        else:
            atomic_write_text(path.with_suffix(".json.bak"), path.read_text(encoding="utf-8"))
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))

def recover_index(path, notes_dir):
    path = Path(path)
    try:
        return read_index(path), False
    except (ValueError, OSError):
        pass
    backup = path.with_suffix(".json.bak")
    try:
        data = read_index(backup)
    except (ValueError, OSError):
        data = {}
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".corrupt-" + str(time.time_ns())))
    recovered = path.exists() or backup.exists()
    for note in Path(notes_dir).glob("*.html"):
        if note.stem not in data:
            data[note.stem] = {"type": "note", "title": "恢复笔记 " + note.stem,
                               "parent": None, "preview": "",
                               "modified": note.stat().st_mtime}
            recovered = True
    return data, recovered
