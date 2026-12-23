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


@dataclass(frozen=True)
class Checkpoint:
    """Only the reference fields needed by this offline check."""
    owner: str
    topic: str
    options_ref: str


def resolve(scope, thread, history, position, reply_to=None, *, checkpoint=None):
    """References include their revision. The caller supplies an authenticated scope."""
    visible = {m.ref: m for m in history
               if m.owner == scope.owner and m.ref in scope.visible}
    if reply_to is not None:
        # An unavailable explicit reply must never redirect to an unrelated option.
        targets = [visible[reply_to]] if reply_to in visible else []
    elif checkpoint is not None:
        msg = visible.get(checkpoint.options_ref)
        if checkpoint.owner != scope.owner or msg is None or msg.topic != checkpoint.topic:
            return "clarify", None
        targets = [msg]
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

    def test_return_to_each_topic_without_live_threads_or_long_term_recall(self):
        # Day one. Both topics have a second option. Keep only their checkpoints
        # and permitted source messages across a simulated process restart.
        work = Checkpoint("p", "project", "m1")
        play = Checkpoint("p", "other", "m2")
        history = [self.feishu, self.web]
        for saved, choice in [(work, "b"), (play, "d"), (work, "b")]:
            self.assertEqual(resolve(self.scope, None, history, 2, checkpoint=saved),
                             ("rebuild", choice))
        self.assertEqual(resolve(self.scope, None, history, 2), ("clarify", None))

    def test_late_work_reply_does_not_replace_play_options(self):
        play = Checkpoint("p", "other", "m2")
        later = replace(self.feishu, ref="m3", options=("e", "f"))
        scope = replace(self.scope, visible=self.scope.visible | {"m3", "e", "f"})
        playing = Thread("other", scope, frozenset({"m2", "c", "d"}))
        history = [self.feishu, self.web, later]
        self.assertEqual(resolve(scope, playing, history, 2, checkpoint=play), ("continue", "d"))
        work = Checkpoint("p", "project", "m3")
        self.assertEqual(resolve(scope, playing, history, 2, checkpoint=work), ("rebuild", "f"))
        self.assertEqual(resolve(scope, playing, history, 2, "m1", checkpoint=play),
                         ("rebuild", "b"))

    def test_invalid_checkpoint_never_falls_back_to_another_topic(self):
        history = [self.feishu, self.web]
        work = Checkpoint("p", "project", "m1")
        revoked = replace(self.scope, epoch=2, visible=self.scope.visible - {"m1"})
        for scope, saved in [(revoked, work), (self.scope, replace(work, owner="other")),
                             (self.scope, replace(work, options_ref="m2"))]:
            self.assertEqual(resolve(scope, None, history, 2, checkpoint=saved),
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
