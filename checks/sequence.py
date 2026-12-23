"""Reference transitions from evidence to a decision. Synthetic data, no side effects."""
from dataclasses import dataclass
from unittest import TestCase, main

from replay import delivery


@dataclass(frozen=True)
class Observation:
    origin: str
    model: str
    version: str
    finding: str
    scope: str = "permitted"


@dataclass
class Watch:
    version: int = 1
    epoch: int = 1
    state: str = "active"
    requested: bool = True
    checks_left: int = 2
    paths: tuple[str, ...] = ("news", "tests")
    pending: tuple[int, int] | None = None


def evaluate(watch, observations, expected):
    if expected != (watch.version, watch.epoch) or watch.state != "active":
        return "discard"
    if not watch.requested:
        return "inbox" if any(o.scope == "permitted" for o in observations) else "silent"
    # A source is identified by the original publication, including revision.
    evidence = {(o.origin, o.finding) for o in observations
                if o.scope == "permitted" and (o.model, o.version) == ("A", "3.2")}
    results = {finding for _, finding in evidence}
    if {"pass", "fail"} <= results:
        return "disputed"
    if "pass" in results:
        watch.state = "awaiting_confirmation"
        watch.pending = expected
        return "stage"
    if not watch.checks_left or not watch.paths:
        return "defer"
    source, *remaining = watch.paths
    watch.paths = tuple(remaining)
    watch.checks_left -= 1
    return f"check:{source}"


def dispatch(watch, quiet=False):
    # This fixture's explicit grant includes private instant and digest delivery.
    return delivery(dict(
        allowed=watch.pending is not None, current=watch.pending == (watch.version, watch.epoch),
        stopped=watch.state != "awaiting_confirmation", expired=False,
        checkable=True, delivered=False, material=True, requested=watch.requested,
        instant=True, digest=True, trigger=True, quiet=quiet, quota=True,
    ))


class Sequence(TestCase):
    similar = Observation("v1", "A Pro", "3.2", "pass")
    private = Observation("v2", "A", "3.2", "pass", "local-only")
    match = Observation("v3", "A", "3.2", "pass")
    counter = Observation("v4", "A", "3.2", "fail")

    def test_new_path_then_stop(self):
        watch = Watch()
        pool = [self.similar, self.private]
        self.assertEqual(evaluate(watch, pool, (1, 1)), "check:news")
        self.assertEqual(evaluate(watch, pool, (1, 1)), "check:tests")
        self.assertEqual(evaluate(watch, pool, (1, 1)), "defer")
        self.assertEqual(evaluate(watch, pool + [self.match], (1, 1)), "stage")
        self.assertEqual(dispatch(watch, quiet=True), "digest")
        watch.state = "cancelled"
        self.assertEqual(dispatch(watch), "discard")
        self.assertEqual(evaluate(watch, [self.match], (1, 1)), "discard")

    def test_discovery_cannot_subscribe(self):
        watch = Watch(requested=False)
        self.assertEqual(evaluate(watch, [self.match], (1, 1)), "inbox")
        self.assertEqual(watch.checks_left, 2)
        self.assertIsNone(watch.pending)

    def test_conflict_and_authority_change(self):
        watch = Watch()
        self.assertEqual(evaluate(watch, [self.match, self.match, self.counter], (1, 1)), "disputed")
        self.assertEqual(evaluate(watch, [self.match], (1, 1)), "stage")
        self.assertEqual(dispatch(watch), "notify")
        watch.epoch += 1
        self.assertEqual(dispatch(watch), "discard")

    def test_changed_goal_rejects_old_work(self):
        watch = Watch(version=2)
        self.assertEqual(evaluate(watch, [self.match], (1, 1)), "discard")
        self.assertEqual(watch.checks_left, 2)


if __name__ == "__main__":
    main()
