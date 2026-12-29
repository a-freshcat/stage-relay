"""One-use synthetic desktop handoff. Never reads or transports a real order."""
import argparse
import json
import re
import secrets
import time
from pathlib import Path

ID = re.compile(r"[0-9a-f]{32}", re.ASCII)


def arm(directory: Path, *, ttl: int = 120) -> str:
    if not 1 <= ttl <= 300:
        raise ValueError("ttl must be 1–300 seconds")
    directory.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(16)
    with (directory / "request.json").open("x", encoding="ascii") as out:
        json.dump({"kind": "synthetic-ok-v1", "receipt": token,
                   "expires": int(time.time() * 1000) + ttl * 1000}, out)
    return token


def status(directory: Path, token: str) -> bool:
    if not ID.fullmatch(token):
        return False
    path = directory / (token + ".result.json")
    try:
        with path.open(encoding="ascii") as source:
            record = json.loads(source.read(1025))
    except (OSError, ValueError):
        return False
    return record == {"receipt": token, "answer": "OK"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    token = arm(args.directory, ttl=args.timeout)
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        if status(args.directory, token):
            print("PASS: Stage Relay received the desktop OK receipt.")
            return 0
        time.sleep(0.25)
    print("No verified receipt. Nothing was retried.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
