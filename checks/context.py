"""Synthetic cross-channel reference and thread selection. No SDK or network."""
from dataclasses import dataclass, replace
from unittest import TestCase, main


@dataclass(frozen=True)
class Scope:
    owner: str
    purpose: str
    epoch: int
    visible: frozenset[str]


@dataclass(frozen=True)
class Message:
    owner: str
    topic: str
    ref: str
    options: tuple[str, ...]


@dataclass(frozen=True)
class Thread:
    topic: str
    scope: Scope
    loaded: frozenset[str]


def resolve(scope, thread, history, position, reply_to=None):
    """References include their revision. The caller supplies an authenticated scope."""
    visible = {m.ref: m for m in history
               if m.owner == scope.owner and m.ref in scope.visible}
    if reply_to is not None:
        # An unavailable explicit reply must never redirect to an unrelated option.
        targets = [visible[reply_to]] if reply_to in visible else []
    else:
        targets = [m for m in visible.values() if m.options]
    if len(targets) != 1 or not 1 <= position <= len(targets[0].options):
        return "clarify", None
    msg = targets[0]
    choice = msg.options[position - 1]
    if choice not in scope.visible:
        return "clarify", None
    reuse = (thread is not None and thread.topic == msg.topic and thread.scope == scope
             and thread.loaded <= scope.visible)
    return ("continue" if reuse else "rebuild"), choice


class FollowUp(TestCase):
    def setUp(self):
        self.scope = Scope("p", "dialogue", 1, frozenset({"m1", "m2", "a", "b", "c", "d"}))
        self.feishu = Message("p", "project", "m1", ("a", "b"))
        self.web = Message("p", "other", "m2", ("c", "d"))
        self.thread = Thread("project", self.scope, frozenset({"m1", "a", "b"}))

    def test_switch_channel_continue_or_rebuild(self):
        history = [self.feishu, self.web]
        for thread, expected in [(self.thread, "continue"), (None, "rebuild"),
                                 (replace(self.thread, topic="other"), "rebuild")]:
            self.assertEqual(resolve(self.scope, thread, history, 2, "m1"), (expected, "b"))

    def test_ambiguity(self):
        self.assertEqual(resolve(self.scope, self.thread, [self.feishu, self.web], 2),
                         ("clarify", None))

    def test_revoke_old_material(self):
        reduced = replace(self.scope, epoch=2, visible=self.scope.visible - {"a"})
        self.assertEqual(resolve(reduced, self.thread, [self.feishu], 2, "m1"), ("rebuild", "b"))
        self.assertEqual(resolve(reduced, self.thread, [self.feishu], 1, "m1"), ("clarify", None))

    def test_no_fallback_after_message_or_owner_change(self):
        for scope in (replace(self.scope, visible=self.scope.visible - {"m1"}),
                      replace(self.scope, owner="other")):
            self.assertEqual(resolve(scope, self.thread, [self.feishu, self.web], 2, "m1"),
                             ("clarify", None))


if __name__ == "__main__":
    main()
