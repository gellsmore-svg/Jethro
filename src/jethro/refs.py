"""Typed references to things that Jethro does not hold.

A task can rest on an understanding, a decision, a requirement or a process
that another component owns. Jethro keeps who owns it, what kind of thing it
is, its identifier there and the revision relied on. It keeps no copy.

The text form is ``owner:kind:identifier@revision``. The revision is optional,
and the identifier may contain colons: ``abigail:question:agenda:cbo:17@3``,
``scl:requirement:jethro::requirement-stable-task-identity``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from jethro.errors import JethroError

_NAME = re.compile(r"[a-z][a-z0-9._-]{0,39}")
_REVISION = re.compile(r"[A-Za-z0-9._-]{1,80}")


@dataclass(frozen=True)
class Ref:
    owner: str
    kind: str
    identifier: str
    revision: str | None = None

    def __post_init__(self) -> None:
        for name in ("owner", "kind"):
            if not isinstance(getattr(self, name), str) or not _NAME.fullmatch(getattr(self, name)):
                raise JethroError("reference.shape", f"a reference's {name} is a lower-case name")
        if not isinstance(self.identifier, str) or not self.identifier.strip() or len(self.identifier) > 500:
            raise JethroError("reference.shape", "a reference needs an identifier of at most 500 characters")
        if self.revision is not None:
            object.__setattr__(self, "revision", str(self.revision))
            if not _REVISION.fullmatch(self.revision):
                raise JethroError("reference.shape", "a revision has only letters, digits, '.', '_' and '-'")

    @classmethod
    def of(cls, value: "Ref | str | dict[str, Any]") -> "Ref":
        if isinstance(value, Ref):
            return value
        if isinstance(value, dict):
            extra = set(value) - {"owner", "kind", "identifier", "revision"}
            if extra or not {"owner", "kind", "identifier"} <= set(value):
                raise JethroError("reference.shape", "a reference has owner, kind, identifier and optionally revision")
            return cls(**value)
        if not isinstance(value, str) or value.count(":") < 2:
            raise JethroError("reference.shape", "a reference is written owner:kind:identifier@revision")
        owner, kind, rest = value.split(":", 2)
        identifier, at, revision = rest.rpartition("@")
        if not at:
            identifier, revision = rest, None
        return cls(owner, kind, identifier.replace("%40", "@").replace("%25", "%"), revision)

    def __str__(self) -> str:
        identifier = self.identifier.replace("%", "%25").replace("@", "%40")
        return f"{self.owner}:{self.kind}:{identifier}" + (f"@{self.revision}" if self.revision else "")

    @property
    def record_id(self) -> str:
        """The key in a workspace. A later revision of the same thing has the same key."""
        named = "\0".join((self.owner, self.kind, self.identifier))
        return f"ref-{hashlib.sha256(named.encode('utf-8')).hexdigest()[:16]}"


def described(record: dict[str, Any]) -> dict[str, Any]:
    """A stored reference as other components read it."""
    ref = Ref(record["owner"], record["kind"], record["identifier"], record.get("revision"))
    return {
        "reference_id": record["id"], "ref": str(ref), "owner": ref.owner, "kind": ref.kind,
        "identifier": ref.identifier, "revision": ref.revision, "label": record.get("label") or "",
    }


def task_ref(task_id: str) -> str:
    return str(Ref("jethro", "task", task_id))
