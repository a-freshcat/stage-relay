"""Project guard for a future desktop transport.

The observed project must originate in a verified desktop host adapter, not the
webview, selected tab, order text, or model. No Antigravity adapter is currently
enabled for private orders.
"""
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID


class DesktopProjectUnverified(Exception):
    """Cannot prove that Antigravity will dispatch to the approved local project."""


@dataclass(frozen=True)
class ProjectIdentity:
    project_id: str
    root: Path


def _normalize(identity: ProjectIdentity):
    uuid = UUID(identity.project_id)
    supplied = Path(identity.root)
    if not supplied.is_absolute() or uuid.int == 0:
        raise ValueError("project identity is incomplete")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("project root must be an existing local directory")
    return uuid, root


def require_bound_project(expected: ProjectIdentity,
                          observed: ProjectIdentity | None) -> None:
    """Fail closed before releasing payload, including on any missing evidence."""
    if observed is None:
        raise DesktopProjectUnverified("Desktop host did not attest a project.")
    try:
        matched = _normalize(expected) == _normalize(observed)
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
        raise DesktopProjectUnverified("Project identity could not be verified.") from exc
    if not matched:
        raise DesktopProjectUnverified("Desktop project or workspace does not match.")
