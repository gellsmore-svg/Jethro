"""What changes elsewhere, and how it reaches the tasks here, once and in full.

A component commits its own change first. Nothing holds two stores in one
transaction, so an interruption can always fall between the two. What makes
that safe is on this side: Jethro saves how far it has read of another
component's changes together with what those changes did here. After an
interruption the reader asks how far that was, and goes on from there.

Jethro does not read another component's store. The host, or the component
itself, brings the changes.
"""

from __future__ import annotations

import json
from typing import Any

from jethro.errors import JethroError
from jethro.model import check_id, new_id
from jethro.projection import concluded, grounds_by_episode, notice, reliance_network
from jethro.refs import (
    Ref, RevisionOrder, described, evidence_key, own_instance, own_ref, read_ref, ref_of, reference_id,
)

TAKEN = ("reference_changed", "reconsider", "apply_event")
POSITION_LIMIT = 2000


class Propagation:
    """The part of ``Engine`` that deals with things other components own."""

    # --- which mind is meant ------------------------------------------------

    def state_instance(self, authority: str, instance: str, *, because: str) -> dict:
        """Say which mind or workspace is meant where a reference to this authority leaves it out.

        For ``jethro`` that is this workspace itself. References that 0.4 kept
        could not name a mind, so they are completed here, by whoever knows.
        A stated instance is not changed afterwards.
        """
        self._reason(because)
        try:
            Ref(authority, "x", "x", None, instance)
        except ValueError as exc:
            raise JethroError("reference.shape", str(exc)) from exc
        workspace = self._load()
        held = workspace["instances"].get(authority)
        if held is not None:
            if held["instance"] != instance:
                raise JethroError("reference.instance", f"{authority} here is already {held['instance']}")
            return held
        with self.batch():
            workspace = self._load()
            record = {"id": authority, "instance": instance, "because": because, "at": self.clock()}
            workspace["instances"][authority] = record
            self._event(workspace, None, "instance_stated", because, None, record)
            unstated = [
                row for row in workspace["references"].values()
                if row["authority"] == authority and row["instance"] is None
            ]
            for row in unstated:
                twin = self._held_reference(workspace, ref_of(row).within(instance))
                row["instance"] = instance
                if twin is not None:
                    self._tell_what_the_other_knew(workspace, row, twin)
                    self._tell_what_the_other_knew(workspace, twin, row)
                    self._move_links(workspace, row, twin, because)
        return record

    def _tell_what_the_other_knew(self, workspace, one, other) -> None:
        """A change reported under one name also concerns the tasks that rest on the other."""
        known = RevisionOrder(other, workspace["known_revisions"].values())
        for row in RevisionOrder(one, workspace["known_revisions"].values()).rows:
            seen = row["revision"] is not None and known.reported(row["revision"])
            self._know_revision(
                workspace, other, row["revision"], basis=row["basis"], because=row["because"], order=row["order"],
                evidence=row["evidence"], delivery_id=row["delivery_id"],
            )
            for ground in [] if seen or row["basis"] == "relied_on" else list(workspace["grounds"].values()):
                if ground["origin_reference_id"] == one["id"] and ground["revision"] == row["revision"] \
                        and not ground.get("restates"):
                    self._reconsider_in(
                        workspace, {"reference_id": other["id"]}, ground["because"], ground["scope"], ground["context"],
                        ground["evidence"], reopened=False, revision=ground["revision"], aspects=ground["aspects"],
                    )

    def _move_links(self, workspace, row, twin, because) -> None:
        """Two records turn out to name one thing. New changes reach every task through one of them."""
        for rel in [rel for rel in workspace["relationships"].values()
                    if rel["target"] == row["id"] and rel["status"] == "active"]:
            self.retire_relationship(rel["id"], reason=because)
            self.relate(rel["kind"], rel["source"], twin["id"], reason=rel["reason"], detail=dict(rel["detail"]))

    def _ref(self, workspace, value) -> Ref:
        ref = read_ref(value)
        stated = workspace["instances"].get(ref.authority)
        return ref.within(stated["instance"]) if stated and ref.instance is None else ref

    def _held_reference(self, workspace, ref: Ref) -> dict | None:
        held = workspace["references"].get(reference_id(ref))
        if held is not None and ref_of(held) == ref.entity:
            return held
        return next((row for row in workspace["references"].values() if ref_of(row) == ref.entity), None)

    def _may_be(self, workspace, ref: Ref) -> list[str]:
        """Records that could be the same thing, if only one of the two says which mind it means."""
        return [str(ref_of(row)) for row in workspace["references"].values() if ref_of(row).same_entity(ref) is None]

    # --- revisions ----------------------------------------------------------

    def _know_revision(self, workspace, held, revision, *, basis, because, order=(), evidence=(), delivery_id=None) -> bool:
        """Keep a revision that was reported or relied on, and what was said about the order. It never changes.

        The current revision is then worked out from every statement so far, so
        neither a repeat nor a late arrival can move it back. Returns whether
        this revision had not been reported before.
        """
        rows = workspace["known_revisions"]
        known = RevisionOrder(held, rows.values())
        order = [list(pair) for pair in order if not known.later(*pair)]
        reported = revision is not None and known.reported(revision)
        if basis != "returned" and not order and (reported or revision is None or basis == "relied_on" and revision in known.known):
            return False
        record = {
            "id": new_id("rev"), "reference_id": held["id"], "position": 1 + max((row["position"] for row in known.rows), default=0),
            "revision": revision, "order": order, "basis": basis, "because": because,
            "evidence": list(evidence), "delivery_id": delivery_id, "at": self.clock(),
            **({"by": self.caller.record()} if self.caller else {}),
        }
        rows[record["id"]] = record
        found = RevisionOrder(held, rows.values())
        if not found.consistent():
            raise JethroError("reference.order", f"{ref_of(held)}: these revisions cannot each come after the other")
        self._event(workspace, None, "revision_known", because, None, {
            "id": held["id"], "revision": revision, "kind": basis, "path": [one for pair in order for one in pair]})
        self._show_current(workspace, held, found, because)
        return revision is not None and basis == "reported" and not reported

    def _show_current(self, workspace, held, order: RevisionOrder, because) -> None:
        now = order.standing()
        if now != {key: held[key] for key in now}:
            before = dict(held)
            held.update(now)
            self._event(workspace, None, "reference_changed", because, before, held)

    def state_history(self, reference: "Ref | str | dict", revisions: list[str], *, because: str) -> dict:
        """The owner's own order of a thing's revisions, oldest first. It asks nothing about any task."""
        self._reason(because)
        workspace = self._load()
        ref = self._ref(workspace, reference)
        held = self._held_reference(workspace, ref)
        if held is None:
            raise JethroError("record.missing", f"no task refers to {ref.entity}")
        self._know_revision(workspace, held, None, basis="history", because=because, order=_pairs(revisions))
        self._save(workspace)
        return described(held)

    # --- relating tasks to references ---------------------------------------

    def rest_on(
        self, task_id: str, reference: "Ref | str | dict", *, because: str, label: str = "", kind: str = "rests_on",
        aspects: list[str] | None = None, participant: str | None = None, intent: str | None = None,
        circumstances: list[str] | None = None,
    ) -> dict:
        """Relate a task to something another component owns: an understanding, a decision, a requirement.

        ``rests_on`` means that the task's outcome relies on it, at the revision
        named. ``about`` and ``arises_from`` only relate the two. ``aspects``
        and the context narrow what is relied on, and for what. Calling this
        again with a later revision replaces the earlier link and keeps it as history.
        """
        self._reason(because)
        if kind not in {"rests_on", "about", "arises_from"}:
            raise JethroError("relation.kind", "a task rests on, is about, or arises from a reference")
        with self.batch():
            workspace = self._load()
            self._task(workspace, task_id)
            ref = self._ref(workspace, reference)
            held = self._held_reference(workspace, ref)
            if held is None:
                held = {
                    "id": reference_id(ref), "authority": ref.authority, "instance": ref.instance, "kind": ref.kind,
                    "identifier": ref.identifier, "revision": None, "order_known": True, "could_be": [],
                    "counted": False, "gone": False, "label": label, "at": self.clock(),
                }
                workspace["references"][held["id"]] = held
                held = workspace["references"][held["id"]]  # the store keeps its own copy
                self._event(workspace, None, "reference_added", because, None, held)
            elif label and label != held["label"]:
                held["label"] = label
            if ref.revision is not None:
                self._know_revision(workspace, held, ref.revision, basis="relied_on", because=because)
            detail = {"revision": ref.revision}
            if kind == "rests_on" and (aspects or participant or intent or circumstances):
                detail |= {"aspects": aspects, "within": {
                    "participant": participant, "intent": intent, "circumstances": circumstances or []}}
            elif aspects or participant or intent or circumstances:
                raise JethroError("relation.reliance", "only rests_on is narrowed to aspects or a context")
            detail = self._reliance_detail(workspace, kind, detail)
            for rel in list(workspace["relationships"].values()):
                if (rel["status"], rel["kind"], rel["source"], rel["target"]) != ("active", kind, task_id, held["id"]):
                    continue
                if rel["detail"] == detail:
                    return rel
                if rel["detail"].get("within") == detail.get("within"):
                    self.retire_relationship(rel["id"], reason=because)
            return self.relate(kind, task_id, held["id"], reason=because, detail=detail)

    def reference_changed(
        self,
        reference: "Ref | str | dict",
        *,
        because: str,
        follows: "str | list[str] | None" = None,
        counted: bool = False,
        aspects: list[str] | None = None,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        evidence: list[str] | None = None,
        changed_understanding: str | None = None,
        restates: str | None = None,
        delivery_id: str | None = None,
    ) -> dict:
        """Something that tasks rest on has changed where it is held. Which tasks does that touch?

        The owner has judged that it changed. Whether a task's result still
        suffices is another judgement, so every realised task that relies on it
        gets a notice, as with ``reconsider``. ``not_realised`` lists the other
        tasks that rest on it directly: nothing was concluded there, but the
        reasons for doing them may have changed.

        The order in which changes arrive says nothing about the order in which
        they were made. The owner states that: ``follows`` names the revision or
        revisions this one came after, and ``counted`` says that this thing's
        revisions are whole numbers counting up. Without either, ``current``
        says that the order is not known. A revision that is already known never
        moves the current one, and one that arrives late is kept and asks only
        if it brings evidence nobody has weighed.

        ``what`` says how this was taken: ``asked``, ``restated``, ``repeated``,
        ``earlier`` for a late one, ``untouched`` when no task relies on
        what changed, or ``unknown`` when no task refers to it at all.
        """
        self._reason(because)
        workspace = self._load()
        ref = self._ref(workspace, reference)
        scope, context = self._sufficiency_context(workspace, scope, participant, intent, circumstances, None)
        held = self._held_reference(workspace, ref)
        request = {
            "origin": {"reference_id": reference_id(ref) if held is None else held["id"]}, "revision": ref.revision,
            "scope": scope, "evidence": sorted(self._evidence(evidence)), "aspects": sorted(set(aspects or [])),
        }
        earlier = self._delivered(workspace, delivery_id, request)
        if held is None:
            if delivery_id and earlier is None and not self._feeding:
                workspace["deliveries"][delivery_id] = {
                    "id": delivery_id, "request": request, "known": False, "at": self.clock(),
                }
                self._save(workspace)
            return {
                "reference": str(ref), "known": False, "what": "unknown", "current": None,
                "may_be": self._may_be(workspace, ref), "reconsiderations": [], "not_realised": [],
            }
        with self.batch():
            workspace = self._load()
            what, notices = "repeated", None
            if earlier is None or earlier.get("known") is False:
                seen = ref.revision is not None and RevisionOrder(
                    held, workspace["known_revisions"].values()).reported(ref.revision)
                late = self._take_revision(workspace, held, ref, follows, counted, because, evidence, delivery_id)
                notices, what = self._ask_again(
                    workspace, {"reference_id": held["id"]}, because, scope, context, evidence, delivery_id,
                    revision=ref.revision, aspects=aspects, changed_understanding=changed_understanding,
                    restates=restates, request=request, late=late,
                )
                what = "repeated" if seen and what == "earlier" else what
            else:
                notices, _ = self._ask_again(
                    workspace, {"reference_id": held["id"]}, because, scope, context, evidence, delivery_id,
                    request=request,
                )
        direct = [
            step["task_id"] for step in reliance_network(
                workspace, held["id"], context=context, ground={"revision": ref.revision, "aspects": list(aspects or [])},
            ) if step["depth"] == 1
        ]
        return {
            "reference": str(ref), "known": True, "what": what,
            "current": {key: described(held)[key] for key in ("ref", "revision", "order_known", "could_be")},
            "may_be": [], "reconsiderations": notices,
            "not_realised": [task_id for task_id in direct if not concluded(workspace, task_id, context)],
        }

    def _take_revision(self, workspace, held, ref, follows, counted, because, evidence, delivery_id) -> bool:
        """Keep what was reported. True when it is known to be older than something already reported."""
        if not isinstance(counted, bool) or counted and not (ref.revision or "").isdecimal():
            raise JethroError("reference.order", "counted says that this thing's revisions are whole numbers")
        if follows is not None and ref.revision is None:
            raise JethroError("reference.order", "name the revision that follows")
        before = [follows] if isinstance(follows, (str, int)) else list(follows or [])
        if counted and not held["counted"]:
            held["counted"] = True
            self._show_current(workspace, held, RevisionOrder(held, workspace["known_revisions"].values()), because)
        if ref.revision is None:
            return False
        self._know_revision(
            workspace, held, ref.revision, basis="reported", because=because, evidence=self._evidence(evidence),
            order=[(str(one), ref.revision) for one in before], delivery_id=delivery_id,
        )
        order = RevisionOrder(held, workspace["known_revisions"].values())
        return any(order.reported(one) and order.passed(ref.revision, one) for one in order.known)

    def _ask_again(
        self, workspace, origin, because, scope, context, evidence, delivery_id, *, revision=None, aspects=None,
        changed_understanding=None, restates=None, request=None, late=False,
    ) -> tuple[list[dict], str]:
        request = request or {
            "origin": origin, "scope": scope, "evidence": sorted(self._evidence(evidence)),
            "aspects": sorted(set(aspects or [])),
        }
        earlier = self._delivered(workspace, delivery_id, request)
        if earlier is not None and earlier.get("known") is not False:
            held = workspace["grounds"].get(earlier.get("ground_id"))
            episode, what = held["episode"] if held else None, "repeated"
        else:
            cited = {evidence_key(item) for item in evidence or []}
            weighed = {
                evidence_key(item) for ground in workspace["grounds"].values()
                if ground["origin_reference_id"] == origin.get("reference_id") and ground["scope"] == scope
                for item in ground["evidence"]
            } if late else set()
            before = len(workspace["grounds"])
            if late and cited <= weighed and not changed_understanding and not restates:
                episode, ground, what = None, None, "earlier"  # a later one was asked about, and this adds nothing
            else:
                episode, ground, what = self._reconsider_in(
                    workspace, origin, because, scope, context, evidence, reopened=False, delivery_id=delivery_id,
                    revision=revision, aspects=aspects, changed_understanding=changed_understanding, restates=restates,
                )
            if delivery_id:
                workspace["deliveries"][delivery_id] = {
                    "id": delivery_id, "request": request, "known": True, "ground_id": ground, "at": self.clock(),
                }
            if delivery_id or len(workspace["grounds"]) != before:
                self._save(workspace)
            if ground and not any(note["episode"] == episode for note in workspace["reconsiderations"].values()):
                what = "untouched"
        by_episode = grounds_by_episode(workspace)
        return [
            notice(workspace, note, by_episode) for note in workspace["reconsiderations"].values()
            if note["episode"] == episode and note["status"] == "pertinent"
        ], what

    @staticmethod
    def _evidence(evidence) -> list[str]:
        from jethro.engine import _cited

        return _cited(evidence)

    # --- reading another component's changes ---------------------------------

    def feed(self, source: str) -> dict:
        """How far this workspace has read a component's changes. ``position`` is None before the first."""
        workspace = self._load()
        held = workspace["feeds"].get(_feed_id(self._source(source)))
        return dict(held) if held else {"id": None, "source": source, "position": None, "at": None}

    def take_up(self, source: str, changes: list[dict], *, after: Any, through: Any, because: str = "") -> dict:
        """Apply a run of a component's changes, and remember in the same save how far that was.

        ``source`` is the authority and instance, as in a reference:
        ``abigail:mind-3f9a21c4``. ``after`` is the position the run starts from
        and ``through`` the one it reaches, in the source's own terms. Jethro
        only compares them. Each change names an ``operation``, one of
        ``reference_changed``, ``reconsider`` and ``apply_event``, and its
        ``arguments`` with a ``delivery_id``.

        A run that was already taken changes nothing. Any other run that does
        not start where the last one ended raises ``feed.position``: something
        would be missed or repeated. ``feed`` says where to go on from. If one
        change is refused, none is applied and the position stays.
        """
        source = self._source(source)
        after, through = _position(after), _position(through)
        workspace = self._load()
        held = workspace["feeds"].get(_feed_id(source))
        now = held["position"] if held else None
        if through is None:
            raise JethroError("feed.position", "say which position this run reaches")
        if held and through == now:
            return {"source": source, "applied": False, "position": now, "results": []}
        if after != now:
            raise JethroError(
                "feed.position", f"{source} was read as far as {json.dumps(now)}, and this run starts after {json.dumps(after)}",
            )
        for change in changes:
            if not isinstance(change, dict) or set(change) != {"operation", "arguments"} or change["operation"] not in TAKEN:
                raise JethroError("feed.change", f"a change has an operation, one of {', '.join(TAKEN)}, and its arguments")
            if not isinstance(change["arguments"], dict) or not change["arguments"].get("delivery_id"):
                raise JethroError("feed.change", "every change has a delivery_id")
        with self.batch():
            workspace = self._load()
            self._feeding = True
            try:
                results = [getattr(self, change["operation"])(**change["arguments"]) for change in changes]
            except TypeError as exc:
                raise JethroError("feed.change", str(exc)) from exc
            finally:
                self._feeding = False
            self._move_feed(workspace, source, through, because or f"read {len(changes)} change(s)")
        return {"source": source, "applied": True, "position": through, "results": results}

    def unapplied(self, source: str, current: dict[str, str | None]) -> dict:
        """Compare what a component holds now with what this workspace knows of it. Nothing is changed.

        ``current`` gives the present revision of each thing by its reference
        without a revision, and None for one that is gone.
        """
        workspace = self._load()
        source = self._source(source)
        given = {}
        for text, revision in current.items():
            ref = self._ref(workspace, text)
            if ref.revision is not None or f"{ref.authority}:{ref.instance}" != source and ref.authority != source:
                raise JethroError("feed.source", f"{text} is not a thing of {source}, without its revision")
            given[ref] = None if revision is None else str(revision)
        found: dict[str, Any] = {"source": source, "behind": [], "gone": [], "not_said": [], "in_step": 0}
        for row in workspace["references"].values():
            ref = ref_of(row)
            if source not in {ref.authority, f"{ref.authority}:{ref.instance}"}:
                continue
            if ref not in given:
                found["not_said"].append(str(ref))
            elif given[ref] is None:
                found["gone"].append(str(ref))
            elif row["order_known"] and row["revision"] == given[ref]:
                found["in_step"] += 1
            else:
                found["behind"].append({"ref": str(ref), "known": row["revision"], "current": given[ref]})
        return found

    def reconcile(self, source: str, current: dict[str, str | None], *, position: Any, because: str) -> dict:
        """Bring this workspace into step with what a component holds now, and go on from ``position``.

        This is for when the changes in between cannot be read: the source was
        restored, its earlier changes are gone, or the two have never been
        joined. Tasks that rest on something that has moved are asked about it.
        What happened in between is not known, and the reason says so.
        """
        self._reason(because)
        source, position = self._source(source), _position(position)
        with self.batch():
            workspace = self._load()
            found = self.unapplied(source, current)
            asked = []
            for row in found["behind"]:
                ref = self._ref(workspace, row["ref"])
                held = self._held_reference(workspace, ref)
                held["gone"] = False
                order = RevisionOrder(held, workspace["known_revisions"].values())
                back = any(order.later(row["current"], one) for one in order.known)
                self._know_revision(
                    workspace, held, row["current"], basis="returned" if back else "reported", because=because,
                    order=() if back else [(one, row["current"]) for one in order.known if one != row["current"]],
                )
                row["order_known"] = held["order_known"]
                notices, what = self._ask_again(
                    workspace, {"reference_id": held["id"]}, because, *self._everywhere(workspace), None, None,
                    revision=row["current"],
                    changed_understanding="Its owner went back to this revision." if back else None,
                )
                asked += [note["task_id"] for note in notices] if what == "asked" else []
            for text in found["gone"]:
                held = self._held_reference(workspace, self._ref(workspace, text))
                if held["gone"]:
                    continue  # already asked about
                held["gone"] = True
                notices, what = self._ask_again(
                    workspace, {"reference_id": held["id"]}, f"{because} It is no longer held.",
                    *self._everywhere(workspace), None, None,
                )
                asked += [note["task_id"] for note in notices] if what == "asked" else []
            self._move_feed(workspace, source, position, because)
        return {**found, "position": position, "asked": list(dict.fromkeys(asked))}

    def _everywhere(self, workspace):
        return self._sufficiency_context(workspace, None, None, None, None, None)

    def _source(self, source: str) -> str:
        try:
            ref = Ref.parse(f"{source}/x/x")
        except ValueError as exc:
            raise JethroError("feed.source", "a source is an authority and its instance, as in a reference") from exc
        return str(ref).removesuffix("/x/x")

    def _move_feed(self, workspace, source, position, because) -> None:
        record = {"id": _feed_id(source), "source": source, "position": position, "because": because, "at": self.clock()}
        workspace["feeds"][record["id"]] = record

    # --- letting others read this workspace's changes ------------------------

    def changes(self, *, after: str | None = None, limit: int = 200) -> dict:
        """What happened here after a position, oldest first, for a component that follows this workspace.

        Keep ``position`` in the same save as whatever the changes led to, and
        pass it as the next ``after``. A position this workspace does not hold
        raises ``feed.position``: it was restored or replaced, so read it whole.
        """
        if limit < 1:
            raise JethroError("history.page", "limit must be at least 1")
        workspace = self._load()
        events, at = workspace["events"], 0
        if after is not None:
            at = next((number for number in range(len(events), 0, -1) if events[number - 1]["id"] == after), None)
            if at is None:
                raise JethroError("feed.position", f"this workspace holds no change {after}")
        page = events[at:at + limit]
        return {
            "source": "jethro" if own_instance(workspace) is None else f"jethro:{own_instance(workspace)}",
            "changes": [
                {**event, "task": own_ref(workspace, "task", event["task_id"]) if event["task_id"] else None} for event in page
            ],
            "position": page[-1]["id"] if page else after,
            "complete": at + limit >= len(events),
        }


def _pairs(revisions: list[str]) -> list[tuple[str, str]]:
    if isinstance(revisions, str) or len(revisions) < 2 or len(set(map(str, revisions))) != len(revisions):
        raise JethroError("reference.order", "a history lists at least two different revisions, oldest first")
    rows = [str(one) for one in revisions]
    return list(zip(rows, rows[1:]))


def _position(value: Any) -> Any:
    """Any JSON value. Only the source knows what it means."""
    try:
        text = json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise JethroError("feed.position", "a position is a JSON value") from exc
    if len(text) > POSITION_LIMIT:
        raise JethroError("feed.position", f"a position has at most {POSITION_LIMIT} characters")
    return json.loads(text)


def _feed_id(source: str) -> str:
    import hashlib

    return check_id(f"feed-{hashlib.sha256(source.encode('utf-8')).hexdigest()[:16]}")
