"""References to things that Jethro does not hold, and to its own records.

The form is the suite's shared contract, ``keturah.reference.v1``:
``authority[:instance]/kind/identifier[@revision]``. Jethro keeps the reference
and no copy of what it names. A reference gives no permission.

``read_ref`` also reads what Jethro 0.4 wrote, ``owner:kind:identifier@revision``.
That form could not say which mind was meant, so the instance stays unstated
until ``Engine.state_instance`` says it, except where the identifier holds it.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import replace
from typing import Any, Iterable

from jethro.errors import JethroError

try:
    from keturah.reference import REFERENCE_CONTRACT, InvalidReference, Reference as Ref
except ImportError as exc:  # pragma: no cover - depends on the installation
    raise ImportError(
        "Jethro needs Keturah's shared reference contract (keturah 0.6 or later). "
        "suppliers.lock.json names the exact revision."
    ) from exc

__all__ = ["REFERENCE_CONTRACT", "Ref", "read_ref", "evidence_key", "own_ref", "described", "RevisionOrder"]

_COLON = re.compile(r"[a-z][a-z0-9._-]*:[a-z][a-z0-9._-]*:.+", re.DOTALL)
_MIND = re.compile(r"(mind-[0-9a-f]+)/(.+)", re.DOTALL)
_INSIDE = {"scl": re.compile(r"([a-z0-9][a-z0-9.-]*)::([a-z][a-z0-9-]*)"), "abigail": _MIND, "mahalath": _MIND}


def read_ref(value: "Ref | str | dict[str, Any]") -> Ref:
    try:
        if isinstance(value, str) and _COLON.fullmatch(value):
            return _whole(Ref.from_colon(value))
        if isinstance(value, dict) and "owner" in value:
            return _whole(Ref(**{("authority" if key == "owner" else key): item for key, item in value.items()}))
        return Ref.of(value)
    except (InvalidReference, TypeError, AttributeError) as exc:
        raise JethroError("reference.shape", str(exc)) from exc


def _whole(ref: Ref) -> Ref:
    """The earlier form had no place for an instance, so some wrote it into the identifier.

    SCL's was ``model::record``. Abigail M3.8 writes ``mind-3f9a21c4/u-1`` for
    what belongs to one mind. Read as they stand, neither would be the same
    thing as the shared form of the same reference.
    """
    form = _INSIDE.get(ref.authority) if ref.instance is None else None
    found = form.fullmatch(ref.identifier) if form else None
    return replace(ref, instance=found[1], identifier=found[2]) if found else ref


def evidence_key(text: str) -> str:
    """What decides whether two citations are the same one. A reference in an earlier form is the same reference."""
    if _COLON.fullmatch(text):
        try:
            return str(read_ref(text))
        except JethroError:
            pass
    return text


def reference_id(ref: Ref) -> str:
    """The key of a new record. A later revision of the same thing has the same key."""
    named = [ref.authority, ref.kind, ref.identifier, *([ref.instance] if ref.instance else [])]
    return f"ref-{hashlib.sha256(chr(0).join(named).encode('utf-8')).hexdigest()[:16]}"


def ref_of(record: dict[str, Any], revision: str | None = None) -> Ref:
    return Ref(record["authority"], record["kind"], record["identifier"], revision, record["instance"])


def described(record: dict[str, Any]) -> dict[str, Any]:
    """A stored reference as other components read it.

    ``revision`` is the current one as far as Jethro knows. ``order_known`` is
    false when the owner has not said how the reported revisions follow each
    other. Then ``could_be`` lists every one that may be the current.
    """
    return {
        "reference_id": record["id"], "ref": str(ref_of(record, record["revision"])),
        "authority": record["authority"], "instance": record["instance"], "kind": record["kind"],
        "identifier": record["identifier"], "revision": record["revision"], "order_known": record["order_known"],
        "could_be": list(record["could_be"]), "label": record.get("label") or "",
    }


def own_instance(workspace: dict[str, Any]) -> str | None:
    return (workspace["instances"].get("jethro") or {}).get("instance")


def own_ref(workspace: dict[str, Any], kind: str, identifier: str, revision: int | None = None) -> str:
    """How others name one of this workspace's own records."""
    return str(Ref("jethro", kind, identifier, None if revision is None else str(revision), own_instance(workspace)))


class RevisionOrder:
    """What is known about how one thing's revisions follow each other.

    Only what its owner has stated counts: that one revision follows another,
    or that its revisions are counted. The identifiers are never compared
    otherwise, and neither is the order in which they were reported.
    """

    def __init__(self, record: dict[str, Any], rows: Iterable[dict[str, Any]]):
        self.counted = record["counted"]
        self.rows = sorted((row for row in rows if row["reference_id"] == record["id"]), key=lambda row: row["position"])
        self.known = list(dict.fromkeys(
            revision for row in self.rows for revision in (row["revision"], *(one for pair in row["order"] for one in pair))
            if revision is not None
        ))
        self._after: dict[str, set[str]] = defaultdict(set)
        for row in self.rows:
            for earlier, later in row["order"]:
                self._after[earlier].add(later)
        if self.counted:
            numbered = sorted((one for one in self.known if one.isdecimal()), key=int)
            for earlier, later in zip(numbered, numbered[1:]):
                self._after[earlier].add(later)
        self.dropped = self._dropped()

    def _dropped(self) -> set[str]:
        """Revisions the owner no longer has, because it was restored to an earlier one."""
        dropped: set[str] = set()
        for row in self.rows:
            if row["basis"] != "returned":
                continue
            then = {
                one for past in self.rows if past["position"] < row["position"]
                for one in (past["revision"], *(one for pair in past["order"] for one in pair)) if one is not None
            }
            dropped |= {one for one in then if self.later(row["revision"], one)}
            dropped -= {row["revision"], *(one for one in then if self.later(one, row["revision"]))}
        return dropped

    def passed(self, earlier: str, later: str) -> bool:
        """Whether ``later`` came after ``earlier`` and still stands."""
        return later not in self.dropped and self.later(earlier, later)

    def later(self, earlier: str, later: str) -> bool:
        """Whether the owner's own statements put ``later`` after ``earlier``."""
        seen, ahead = set(), [earlier]
        while ahead:
            for one in self._after.get(ahead.pop(), ()):
                if one == later:
                    return True
                if one not in seen:
                    seen.add(one)
                    ahead.append(one)
        return False

    def reported(self, revision: str) -> bool:
        """Whether a change to this revision was announced, and not merely mentioned."""
        return any(row["revision"] == revision and row["basis"] == "reported" for row in self.rows)

    def consistent(self) -> bool:
        return not any(self.later(one, one) for one in self.known)

    def standing(self) -> dict[str, Any]:
        """The current revision, or the ones it could be."""
        standing = [one for one in self.known if one not in self.dropped]
        last = [one for one in standing if not any(self.later(one, other) for other in standing)]
        if len(last) == 1:
            return {"revision": last[0], "order_known": True, "could_be": []}
        # The order is unknown. The latest report is shown, and marked as no more than that.
        arrived: dict[str, tuple[bool, int]] = {}
        for row in self.rows:
            place = (row["basis"] == "reported", row["position"])
            if row["revision"] is not None and (row["revision"] not in arrived or place[0] > arrived[row["revision"]][0]):
                arrived[row["revision"]] = place
        return {
            "revision": max(last, key=lambda one: arrived.get(one, (False, 0))) if last else None,
            "order_known": not last, "could_be": last,
        }
