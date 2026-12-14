"""Read-only readiness probe for moving the live store out of the 0.3.1 tree.

Nothing here writes: every database is opened with mode=ro, every file is only
read. The output is the evidence the migration plan has to be authorised against
-- what is in the store, whether it is consistent, whether anything is still in
flight, and what the target paths would collide with.

Run: python qa/migration_probe.py [--json PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay.live import live_data_dir  # noqa: E402

# After the migration the store the panel serves is `data-live`, so that is what
# this probe must inspect. Pointing it at the old tree made it report "873 events,
# 4 projects" about a database nothing is using -- and a readiness gate that
# measures the wrong database is worse than no gate.
LIVE = live_data_dir(ROOT)
DEPLOY = ROOT / "release" / "StageRelay-0.3.1-codex-dsh" / "deploy-b8adb36"
REPO_DATA = ROOT / "data"

# Status words the runtime treats as "the app may still be working on it".
#
# `delivered` belongs in this set, and leaving it out was a real defect in the
# first version of this probe. `runtime.renew` renews both `leased` and
# `delivered`, because "delivered" means the app accepted the message, not that the
# turn is over -- the worker keeps renewing while the turn runs. So a delivered row
# touched inside the lease window is an actively executing turn, and stopping the
# panel would cut it in half while the probe reported "clear".
IN_FLIGHT = ("queued", "leased", "uncertain")
# A delivered row is only history once nothing has renewed it for a full lease.
DELIVERED_GRACE_SECONDS = 900


def in_flight_report(connection, now: float | None = None) -> dict:
    """Everything that could still be executing, in the terms the runtime uses."""
    import time as _time
    now = _time.time() if now is None else now
    counts = {status: count for status, count in connection.execute(
        "select status, count(*) from native_jobs group by status order by status")}
    blocking = {status: counts[status] for status in IN_FLIGHT if counts.get(status)}
    live_delivered = connection.execute(
        "select count(*) from native_jobs where status='delivered' and updated>?",
        (now - DELIVERED_GRACE_SECONDS,),
    ).fetchone()[0]
    if live_delivered:
        blocking["delivered(active)"] = live_delivered
    return {
        "by_status": counts,
        "blocking": blocking,
        "delivered_total": counts.get("delivered", 0),
        "delivered_active": live_delivered,
        "grace_seconds": DELIVERED_GRACE_SECONDS,
    }


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def inspect_store(directory: Path) -> dict:
    database = directory / "workspace.sqlite3"
    info = {"path": str(directory), "database": str(database), "exists": database.is_file()}
    if not info["exists"]:
        return info
    info["bytes"] = database.stat().st_size
    info["sha256"] = hashlib.sha256(database.read_bytes()).hexdigest()
    connection = connect(database)
    try:
        info["integrity"] = connection.execute("pragma integrity_check").fetchone()[0]
        row = connection.execute("select body from workspace where id=1").fetchone()
        state = json.loads(row[0]) if row else {}
        projects = state.get("projects") or []
        info["projects"] = len(projects)
        info["real_projects"] = sum(1 for p in projects if not p.get("demo"))
        info["project_titles"] = [p.get("title") for p in projects]
        info["agents_configured"] = sorted(
            a["id"] for a in (state.get("agents") or [])
            if (a.get("setup") or {}).get("configured")
        )
        try:
            info["events"] = connection.execute("select count(*) from events").fetchone()[0]
        except sqlite3.Error as error:
            info["events"] = f"unreadable: {error}"
        try:
            rows = connection.execute(
                "select status, count(*) from native_jobs group by status order by status"
            ).fetchall()
            info["jobs_by_status"] = {status: count for status, count in rows}
            report = in_flight_report(connection)
            info["in_flight"] = report["blocking"]
            info["delivered_total"] = report["delivered_total"]
            info["delivered_active"] = report["delivered_active"]
            info["delivered_grace_seconds"] = report["grace_seconds"]
        except sqlite3.Error as error:
            info["jobs_by_status"] = f"unreadable: {error}"
            info["in_flight"] = {"unknown": "could not read native_jobs"}
    finally:
        connection.close()
    return info


def code_parity() -> list[dict]:
    pairs = [
        ("bridge.py", DEPLOY / "bridge.py", ROOT / "bridge.py"),
        ("relay/mcp.py", DEPLOY / "relay" / "mcp.py", ROOT / "relay" / "mcp.py"),
        ("integrations/dsh/index.mjs",
         DEPLOY / "integrations" / "dsh" / "index.mjs",
         ROOT / "integrations" / "dsh" / "index.mjs"),
        ("relay/__init__.py", DEPLOY / "relay" / "__init__.py", ROOT / "relay" / "__init__.py"),
    ]
    results = []
    for label, deployed, current in pairs:
        if not deployed.is_file() or not current.is_file():
            results.append({"file": label, "present": False})
            continue
        a = deployed.read_bytes()
        b = current.read_bytes()
        results.append({
            "file": label,
            "present": True,
            "deploy_bytes": len(a),
            "repo_bytes": len(b),
            "identical": a == b,
            "identical_ignoring_crlf": a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n"),
        })
    return results


def target_collisions() -> dict:
    return {
        "repo_data_exists": REPO_DATA.is_dir(),
        "repo_data_store": (REPO_DATA / "workspace.sqlite3").is_file(),
        "data_live_exists": (ROOT / "data-live").exists(),
        "deploy_exists": (ROOT / "deploy").exists(),
        "release_root_exists": (ROOT / "release").is_dir(),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()

    live = inspect_store(LIVE)
    repo = inspect_store(REPO_DATA)
    report = {
        "live": live,
        "repo": repo,
        "code_parity": code_parity(),
        "targets": target_collisions(),
    }

    print("== live store (the one the panel is serving) ==")
    for key in ("path", "exists", "bytes", "integrity", "projects", "real_projects",
                "project_titles", "agents_configured", "events", "jobs_by_status",
                "in_flight", "delivered_total", "delivered_active",
                "delivered_grace_seconds"):
        print(f"  {key:<24} {report['live'].get(key)}")
    print(f"  sha256                   {live.get('sha256')}")

    print("\n== repo/data (what app.py would pick first today) ==")
    for key in ("path", "exists", "projects", "real_projects", "project_titles"):
        print(f"  {key:<18} {report['repo'].get(key)}")

    print("\n== deployed code vs repo code ==")
    for row in report["code_parity"]:
        if not row.get("present"):
            print(f"  {row['file']:<24} MISSING")
            continue
        print(f"  {row['file']:<24} identical={row['identical']!s:<5} "
              f"same_ignoring_crlf={row['identical_ignoring_crlf']!s:<5} "
              f"({row['deploy_bytes']} vs {row['repo_bytes']} bytes)")

    print("\n== target path collisions ==")
    for key, value in report["targets"].items():
        print(f"  {key:<22} {value}")

    in_flight = live.get("in_flight") or {}
    blocking = {k: v for k, v in in_flight.items() if v}
    print(f"\nin-flight gate: {'BLOCKED ' + json.dumps(blocking, ensure_ascii=False) if blocking else 'clear'}")
    if live.get("delivered_active"):
        print(f"  (a `delivered` job renewed within {live.get('delivered_grace_seconds')}s "
              f"counts as in flight: the turn may still be running)")

    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"json -> {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
