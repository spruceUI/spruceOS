#!/usr/bin/env python3
# usage: sync_lang_keys.py [lang dir]
# Adds every key English.json has to the other language files, with the English text.

import json
import sys
from pathlib import Path

SOURCE = "English.json"
SKIP = {"displayName"}


def encode(data, crlf, final_newline):
    text = json.dumps(data, indent=4, ensure_ascii=False) + ("\n" if final_newline else "")
    return (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")


def fill(source, target, top=False):
    keys = list(target)
    for index, key in enumerate(source):
        if key in target or (top and key in SKIP):
            continue
        earlier = [k for k in list(source)[:index] if k in keys]
        keys.insert(keys.index(earlier[-1]) + 1 if earlier else 0, key)
    out = {}
    for key in keys:
        if key not in target:
            out[key] = source[key]
        elif isinstance(source.get(key), dict) and isinstance(target[key], dict):
            out[key] = fill(source[key], target[key])
        else:
            out[key] = target[key]
    return out


def count(data):
    return sum(count(v) if isinstance(v, dict) else 1 for v in data.values())


def main():
    lang_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "App/PyUI/lang")
    source = json.loads((lang_dir / SOURCE).read_bytes().decode("utf-8-sig"))
    failed = False
    for path in sorted(lang_dir.glob("*.json")):
        if path.name == SOURCE:
            continue
        raw = path.read_bytes()
        try:
            target = json.loads(raw.decode("utf-8"))
        except ValueError as error:
            print(f"::error file={path}::invalid JSON: {error}")
            failed = True
            continue
        crlf = b"\r\n" in raw
        final_newline = raw.endswith(b"\n")
        if encode(target, crlf, final_newline) != raw:
            print(f"::warning file={path}::not in the usual layout, left alone")
            continue
        filled = fill(source, target, top=True)
        added = count(filled) - count(target)
        if added:
            path.write_bytes(encode(filled, crlf, final_newline))
            print(f"{path.name}: {added} added")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
