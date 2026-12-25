"""Who is calling, as established by whatever let them call.

Jethro does not authenticate anyone. A host, a service or a command line knows
who it is serving, and binds that once when it opens the engine. No operation
takes the caller as an argument, so a request cannot say who it comes from.

An engine without a caller still works. Its events then name no caller, and
the participants in them are only what the program said.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from jethro.errors import JethroError
from jethro.model import check_id


@dataclass(frozen=True)
class Caller:
    """``established_by`` says how the host knows, for example ``local login``.

    ``may_act_for`` lists participants who let this caller commit, work and
    report in their name.
    """

    participant_id: str
    established_by: str
    may_act_for: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        check_id(self.participant_id)
        if not isinstance(self.established_by, str) or not self.established_by.strip():
            raise JethroError("caller.basis", "say how the caller's identity was established")
        object.__setattr__(self, "may_act_for", frozenset(self.may_act_for))

    def speaks_for(self, participant_id: str) -> bool:
        return participant_id == self.participant_id or participant_id in self.may_act_for

    def record(self) -> dict[str, str]:
        return {"participant_id": self.participant_id, "established_by": self.established_by}
