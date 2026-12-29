"""Single answer to "which data directory is this build using?".

Two launches of Stage Relay used to resolve different directories: the packaged
exe looked for a release data directory, while `python app.py` always used
`<repo>/data`. A browser pointed at the shared port could then land on a store
that only held the demo project, so real projects "disappeared" without any
data being deleted. This module makes every entry point agree on one answer and
exposes it so the panel can show the path it actually loaded.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

DATA_DIR_ENV = "STAGE_RELAY_DATA"
DATABASE_NAME = "workspace.sqlite3"

from .live import LIVE_DIR_NAME, live_data_dir, is_authoritative  # noqa: E402


def application_dir() -> Path:
    """Directory holding the executable, or the repository for source runs."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return repository_dir()


def repository_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def release_root(app_dir: Path | None = None) -> Path | None:
    """The `release` directory that contains per-version builds, if any."""
    app = app_dir or application_dir()
    above = app.parent.parent
    if above.name == "release":
        return above
    inside = app / "release"
    if inside.is_dir():
        return inside
    return None


def store_candidates(app_dir: Path | None = None) -> list[Path]:
    """Every data directory this installation could reasonably be using.

    `data-live` is listed first because it is the only one that is not build
    output; the rest stay so an installation that has not migrated yet keeps
    finding its store exactly where it left it.

    A packaged build needs one extra entry. `application_dir()` returns the
    executable's own folder, so for `release/<version>/Stage Relay` the first
    candidate becomes `release/<version>/Stage Relay/data-live` -- a location that
    does not exist and never will. The repository's live store is the release
    tree's *parent*, so that is added too. Without it, double-clicking the exe
    resolved to an old build's store and then refused to open because the running
    panel served a different directory; measured on this checkout, the packaged
    app picked `release/StageRelay-0.3.1-codex-dsh/Stage Relay/data` instead of
    `data-live`.

    For a source run the added path is identical to the first candidate and is
    dropped by the dedupe below, so this is a no-op there.
    """
    app = app_dir or application_dir()
    candidates = [live_data_dir(app), app / "data"]
    root = release_root(app)
    if root:
        # Only meaningful when the release tree sits inside the repository; the
        # extra path is a candidate, not an assumption, and scoring still decides.
        candidates.append(root.parent / LIVE_DIR_NAME)
        for version in sorted(root.glob("StageRelay-*")):
            candidates.append(version / "Stage Relay" / "data")
    seen: dict[Path, None] = {}
    for candidate in candidates:
        seen.setdefault(candidate, None)
    return list(seen)


def summarize(directory: Path) -> dict:
    """What a candidate directory actually holds, without trusting mtime alone."""
    database = directory / DATABASE_NAME
    info = {"path": directory, "exists": database.is_file(), "projects": 0,
            "real_projects": 0, "mtime": 0.0,
            "live": directory.name == LIVE_DIR_NAME,
            # A copied-but-not-switched directory is a snapshot. It must not win,
            # or every event written after the copy would be silently lost.
            "authoritative": directory.name == LIVE_DIR_NAME and is_authoritative(directory)}
    if not info["exists"]:
        return info
    info["mtime"] = database.stat().st_mtime
    try:
        connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
        try:
            row = connection.execute("select body from workspace where id=1").fetchone()
        finally:
            connection.close()
        projects = json.loads(row[0]).get("projects") or [] if row else []
    except (sqlite3.Error, ValueError, TypeError):
        return info
    info["projects"] = len(projects)
    info["real_projects"] = sum(1 for project in projects if not project.get("demo"))
    return info


def _score(info: dict) -> tuple:
    """Order candidates, with a switched-to `data-live/` pinned above everything.

    Counting projects was the wrong way to choose once a migration has happened.
    A switched store is not one candidate among many -- it *is* the store, and the
    counts in the old one are history that will drift below it as projects are
    archived. Measured counter-example: after deleting a QA project, `data-live`
    held 1 real project, the old store still held 3, and the panel would have
    reloaded the old directory -- silently reverting the migration.

    So the ordering is:

    * an **authoritative** `data-live/` wins outright, whatever is elsewhere;
    * a `data-live/` that was only copied into is a **pending snapshot** and is
      demoted below every settled candidate, so nothing written after the copy can
      be lost;
    * everything else is compared by real work, then project count, then mtime.
    """
    if info.get("authoritative"):
        return (3,)
    pending = bool(info.get("live"))
    return (0 if pending else 1,
            1 if info["real_projects"] else 0,
            info["real_projects"],
            info["projects"],
            info["mtime"])


def default_data_dir(app_dir: Path | None = None) -> Path:
    """Pick the data directory with the most real work, not simply the newest file.

    A stray `data/` created by one `python app.py` run must never outrank the
    release store that holds the user's projects, so scoring prefers non-demo
    content first and only then the newer database.
    """
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    candidates = store_candidates(app_dir)
    existing = [summarize(candidate) for candidate in candidates if candidate.is_dir() or (candidate / DATABASE_NAME).is_file()]
    chosen = max(existing, key=lambda info: (_score(info), str(info["path"]))) if existing else None
    if chosen and chosen["exists"]:
        return chosen["path"]
    app = app_dir or application_dir()
    return app / "data"


def describe(directory: Path) -> str:
    """Human line for logs and the panel, so a wrong store is obvious."""
    info = summarize(directory)
    return f"{info['path']} (projects={info['projects']}, real={info['real_projects']})"