"""What was asked, for which intent, about which part, and on which ground. An answer covers what it covers."""

from __future__ import annotations

import pytest

from conftest import Clock

from jethro import Engine, JethroError

SHIP, KEEP = "intent-ship", "intent-archive"
REALISED, AGAIN, UNCERTAIN = "realised", "under_reconsideration", "uncertain"
FACT = "abigail:mind-1/memory/u-1"


@pytest.fixture(params=["json", "tirzah"])
def engine(request, tmp_path):
    from jethro.migration import open_store

    if request.param == "tirzah":
        pytest.importorskip("tirzah.record_log")
        (tmp_path / "w").mkdir()
    engine = Engine(open_store(tmp_path / "w"), clock=Clock())
    yield engine
    assert open_store(tmp_path / "w").load() == engine.store.load()


@pytest.fixture
def chain(engine):
    engine.add_participant("ada", "Ada", "human")
    for intent in (SHIP, KEEP):
        engine.add_intent(intent, intent)
    for name in ("task-a", "task-b", "task-c"):
        engine.add_task(name, task_id=name)
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
        for intent in (SHIP, KEEP):
            engine.relate("serves_intent", name, intent, reason="It is part of it.")
    engine.relate("depends_on", "task-b", "task-a", reason="B uses A.")
    engine.relate("depends_on", "task-c", "task-b", reason="C uses B.")
    return engine


def _done(engine, *names, **extra):
    for name in names or ("task-a", "task-b", "task-c"):
        engine.record_realisation(name, summary="Held.", because="Done.", **extra)


def _in(engine, name="task-a", **context):
    return engine.realisation(name, **context)["status"]


def _grounds(engine, name):
    return [ground for note in engine.navigate(name)["reconsiderations"] for ground in note["grounds"]]


# A. For which intent does it suffice?


def test_a_result_for_nothing_in_particular_leaves_each_intent_uncertain(chain):
    _done(chain, "task-a")
    chain.undertake("task-b", "ada", because="Mine.")
    assert (_in(chain), _in(chain, intent=SHIP)) == (REALISED, UNCERTAIN)
    seen = chain.navigate("task-a", intent=SHIP)
    assert {row["aspect"] for row in seen["aspects"]} >= {"sufficiency uncertain"}
    # What waits on it is told why, and nobody is told to do the finished work again.
    waits = chain.project("blocked", intent=SHIP)["items"]
    assert "whether it suffices for this intent has not been judged" in str(waits)
    assert "task-a" not in {row["task_id"] for row in chain.project("actionable", intent=SHIP)["items"]}
    assert {row["task_id"] for row in chain.project("uncertain", intent=SHIP)["items"]} == {"task-a"}
    assert len(chain.project("uncertain")["items"][0]["reasons"]) == 2


def test_one_judgement_covers_several_intents(chain):
    _done(chain, "task-a", intents=[SHIP, KEEP])
    assert [_in(chain, intent=intent) for intent in (SHIP, KEEP)] == [REALISED] * 2
    assert len(chain.store.load()["results"]) == 1
    assert _in(chain) == "open"  # and it said nothing beyond those
    _done(chain, "task-b", holds_everywhere_because="A count is a count.")
    assert _in(chain, "task-b", intent=SHIP) == REALISED
    # A later general result does not inherit that reason.
    _done(chain, "task-b")
    assert _in(chain, "task-b", intent=SHIP) == UNCERTAIN


def test_a_result_and_its_sufficiency_are_said_separately(chain):
    result = chain.record_result("task-a", summary="A draft.", because="Written.")
    assert _in(chain, intent=SHIP) == "open"
    chain.record_sufficiency("task-a", result_id=result["id"], because="A draft will do.", intent=KEEP)
    assert (_in(chain, intent=KEEP), _in(chain, intent=SHIP)) == (REALISED, "open")


# B. The same evidence in other words


def test_the_same_evidence_in_other_words_asks_nothing_and_is_kept(chain):
    """Finding: a rewording of evidence that was already weighed reopened settled work."""
    _done(chain)
    chain.reconsider("task-a", because="A row was missed.", evidence=["abigail:memory:u-9@1"])
    chain.confirm("task-a", because="The row is empty.")
    assert chain.reconsider("task-a", because="One line had been overlooked.", evidence=["abigail/memory/u-9@1"]) == []
    assert _in(chain) == REALISED
    rows = list(chain.store.load()["grounds"].values())
    assert [row["because"] for row in rows] == ["A row was missed.", "One line had been overlooked."]
    assert rows[1]["restates"] == rows[0]["id"]
    held = chain.store.load()
    chain.reconsider("task-a", because="One line had been overlooked.", evidence=["abigail/memory/u-9@1"])
    assert chain.store.load() == held


def test_whoever_understands_the_words_decides(chain):
    _done(chain)
    first = chain.reconsider("task-a", because="A row was missed.", evidence=["e-1"])[0]["grounds"][0]["id"]
    chain.confirm("task-a", because="The row is empty.")
    # Other evidence that comes to the same: the cognitive component says so.
    assert chain.reconsider("task-a", because="Row 9 is absent.", evidence=["e-2"], restates=first) == []
    assert _in(chain) == REALISED
    # The same evidence that now means something else.
    asked = chain.reconsider("task-a", because="Row 9 is absent.", evidence=["e-1"],
                             changed_understanding="An empty row turns out to mean a fault.")
    assert {note["task_id"] for note in asked} == {"task-a", "task-b", "task-c"}
    assert _grounds(chain, "task-a")[-1]["changed_understanding"].startswith("An empty row")
    for wrong in ({"restates": "gnd-none"}, {"restates": first, "changed_understanding": "x"}):
        with pytest.raises(JethroError) as raised:
            chain.reconsider("task-a", because="x", evidence=["e-1"], **wrong)
        assert raised.value.code == "reconsideration.ground"


# C. What an answer further up settles further down


def test_an_answer_upstream_resolves_only_the_ground_it_answers(chain):
    """Finding: confirming the origin withdrew every question it had raised, whatever it was about."""
    _done(chain)
    chain.reconsider("task-a", because="A row was missed.", evidence=["e-1"])
    chain.reconsider("task-a", because="The unit is wrong.", evidence=["e-2"])
    row, unit = (ground["id"] for ground in _grounds(chain, "task-a"))
    chain.confirm("task-a", because="The row is empty.", resolves=[row])
    for name in ("task-a", "task-b", "task-c"):
        assert _in(chain, name) == AGAIN, name
        open_ = [note for note in chain.navigate(name)["reconsiderations"]]
        assert len(open_) == 1
    chain.confirm("task-a", because="The unit is right.", resolves=[unit])
    assert [_in(chain, name) for name in ("task-a", "task-b", "task-c")] == [REALISED] * 3


def test_an_independent_ground_downstream_stays_open(chain):
    _done(chain)
    chain.reconsider("task-a", because="A row was missed.", evidence=["e-1"])
    chain.reconsider("task-b", because="B has a fault of its own.", evidence=["e-2"])
    chain.confirm("task-a", because="The row is empty.")
    assert (_in(chain), _in(chain, "task-b"), _in(chain, "task-c")) == (REALISED, AGAIN, AGAIN)
    assert [note["because"] for note in chain.navigate("task-c")["reconsiderations"]] == ["B has a fault of its own."]


def test_a_task_reached_by_two_paths_stays_asked_until_both_are_settled(chain):
    chain.add_task("Other.", task_id="task-x")
    chain.relate("depends_on", "task-c", "task-x", reason="C uses X.")
    chain.relate("depends_on", "task-x", "task-a", reason="X uses A.")
    _done(chain, "task-a", "task-x", "task-b", "task-c")
    chain.reconsider("task-a", because="Doubt.", evidence=["e-1"])
    chain.confirm("task-b", because="B does not use that row.")
    assert _in(chain, "task-c") == AGAIN
    chain.confirm("task-x", because="Nor does X.")
    assert (_in(chain, "task-c"), _in(chain)) == (REALISED, AGAIN)


def test_reliance_on_one_aspect(engine):
    for name in ("task-a", "task-dates", "task-names", "task-whole"):
        engine.add_task(name, task_id=name)
        engine.record_realisation(name, summary="Held.", because="Done.")
    for name, aspects in (("task-dates", ["dates"]), ("task-names", ["names"]), ("task-whole", [])):
        engine.relate("depends_on", name, "task-a", reason="It uses it.", detail={"aspects": aspects})
    asked = engine.reconsider("task-a", because="A date is wrong.", evidence=["e-1"], aspects=["dates"])
    assert {note["task_id"] for note in asked} == {"task-a", "task-dates", "task-whole"}
    # A doubt about an unnamed part may be about any of them.
    asked = engine.reconsider("task-a", because="Something is wrong.", evidence=["e-2"])
    assert {note["task_id"] for note in asked} == {"task-a", "task-dates", "task-names", "task-whole"}
    ground = _grounds(engine, "task-a")[0]["id"]
    engine.confirm("task-a", because="The date is right.", resolves=[ground])
    assert [note["because"] for note in engine.navigate("task-dates")["reconsiderations"]]
    assert _in(engine, "task-dates") == AGAIN


def test_a_dependency_that_holds_for_one_intent_only(chain):
    chain.add_task("Sign it.", task_id="task-sign")
    chain.add_task("Send it.", task_id="task-send")
    chain.set_pertinence("task-send", scope="*", status="pertinent", because="Needed.")
    chain.undertake("task-send", "ada", because="Mine.")
    chain.relate("depends_on", "task-send", "task-sign", reason="Only a shipment is signed.",
                 detail={"within": {"intent": SHIP}})
    actionable = {intent: {row["task_id"] for row in chain.project("actionable", intent=intent)["items"]}
                  for intent in (SHIP, KEEP)}
    assert "task-send" in actionable[KEEP] and "task-send" not in actionable[SHIP]
    for name in ("task-sign", "task-send"):
        chain.record_realisation(name, summary="Held.", because="Done.", intents=[SHIP, KEEP])
    asked = chain.reconsider("task-sign", because="The wrong name.", evidence=["e-1"], intent=KEEP)
    assert {note["task_id"] for note in asked} == {"task-sign"}
    asked = chain.reconsider("task-sign", because="The wrong name.", evidence=["e-1"], intent=SHIP)
    assert {note["task_id"] for note in asked} == {"task-sign", "task-send"}


def test_a_reference_relied_on_in_part_and_for_one_intent(chain):
    _done(chain, intents=[SHIP, KEEP])
    chain.rest_on("task-a", f"{FACT}@1", because="It takes the date from it.", aspects=["date"], intent=SHIP)
    quiet = chain.reference_changed(f"{FACT}@2", because="A name was corrected.", follows="1", aspects=["name"])
    assert quiet["what"] == "untouched" and _in(chain, intent=SHIP) == REALISED
    asked = chain.reference_changed(f"{FACT}@3", because="The date was corrected.", follows="2", aspects=["date"], intent=SHIP)
    assert {note["task_id"] for note in asked["reconsiderations"]} == {"task-a", "task-b", "task-c"}
    assert (_in(chain, intent=SHIP), _in(chain, intent=KEEP)) == (AGAIN, REALISED)


def test_an_answer_for_one_intent_is_no_answer_for_another(chain):
    _done(chain, intents=[SHIP, KEEP])
    chain.reconsider("task-a", because="Doubt.", evidence=["e-1"], intent=SHIP)
    chain.reconsider("task-a", because="Doubt.", evidence=["e-1"], intent=KEEP)
    chain.confirm("task-a", because="Fine to ship.", intent=SHIP)
    assert [(_in(chain, name, intent=SHIP), _in(chain, name, intent=KEEP)) for name in ("task-a", "task-c")] == [
        (REALISED, AGAIN)] * 2


@pytest.mark.parametrize("seed", range(12))
def test_random_partial_answers_leave_exactly_what_an_independent_model_leaves(seed):
    """Each ground is followed on its own: a task is asked while an unconfirmed path still leads to it."""
    import random

    from jethro import JsonStore

    chance = random.Random(seed)
    engine = Engine(JsonStore(), clock=Clock())
    names = [f"t{number}" for number in range(9)]
    uses = {name: chance.sample(names[:number], min(number, chance.randint(1, 3))) for number, name in enumerate(names)}
    for name in names:
        engine.add_task(name, task_id=name)
        engine.record_realisation(name, summary="Held.", because="Done.")
        for one in uses[name]:
            engine.relate("depends_on", name, one, reason="It uses it.")
    grounds = {}
    for number in range(4):
        origin = chance.choice(names[:3])
        engine.reconsider(origin, because=f"Doubt {number}.", evidence=[f"e-{number}"])
        found = next(row for row in engine.store.load()["grounds"].values() if row["evidence"] == [f"e-{number}"])
        grounds[found["id"]] = (origin, set())

    def pending(ground):
        origin, confirmed = grounds[ground]
        reached = set() if origin in confirmed else {origin}
        for name in names:  # in order of dependence
            if name not in confirmed and reached & set(uses[name]):
                reached.add(name)
        return reached

    for _ in range(25):
        name = chance.choice(names)
        asked = [ground for ground in grounds if name in pending(ground)]
        if asked:
            some = chance.sample(asked, chance.randint(1, len(asked))) if chance.random() < 0.7 else None
            engine.confirm(name, because="Looked into.", resolves=some)
            for ground in some or asked:
                grounds[ground][1].add(name)
        for one in names:
            expected = {ground for ground in grounds if one in pending(ground)}
            assert _open(engine, one) == expected
            assert _in(engine, one) == (AGAIN if expected else REALISED)


def _open(engine, name):
    """The grounds that still ask about a task, as a reader of the workspace finds them."""
    from jethro.projection import unsettled

    workspace = engine.store.load()
    return {
        ground["id"] for note in workspace["reconsiderations"].values()
        if note["task_id"] == name and note["status"] == "pertinent" for ground in unsettled(workspace, note)
    }

