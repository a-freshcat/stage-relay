"""Where the panel keeps live data once it is no longer inside a build directory.

Build output under `release/` is disposable: it is rebuilt, replaced and deleted.
The store that holds the user's projects is not. Keeping them in the same tree is
what let one double-clicked exe load a different database from the one the user
was working in, so the live store gets its own location at the repository root.

The location alone is not enough to trust. A copy made while the old panel is
still running is a *snapshot*, and a snapshot that is silently preferred would
lose whatever happened after it was taken -- worse than not copying at all. So a
migrated directory only counts as authoritative once the switch has actually
happened, which is recorded by a marker file written in the same step that stops
the old panel. Until then the old location keeps winning, exactly as before.

Nothing moves by itself: this module only says which directory *would* be chosen.
"""

from __future__ import annotations

from pathlib import Path

LIVE_DIR_NAME = "data-live"
AUTHORITATIVE_MARKER = ".authoritative"


def live_data_dir(app_dir: Path) -> Path:
    """The build-independent store location for this installation."""
    return app_dir / LIVE_DIR_NAME


def is_authoritative(directory: Path) -> bool:
    """True once this location has been switched to, not merely copied into."""
    try:
        return (directory / AUTHORITATIVE_MARKER).is_file()
    except OSError:
        return False


def mark_authoritative(directory: Path, detail: str) -> None:
    """Record that this directory is now the store the panel runs on.

    Written only at switch time. The detail is there so a later reader can tell
    *which* migration claimed this directory, instead of trusting a bare name.
    """
    directory.mkdir(parents=True, exist_ok=True)
    (directory / AUTHORITATIVE_MARKER).write_text(detail + "\n", encoding="utf-8")
