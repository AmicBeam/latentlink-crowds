"""Offline GitHub API fixtures. No network, accounts or real signatures."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cla", ROOT / ".github/cla.py")
cla = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cla)


class Agreement(unittest.TestCase):
    def setUp(self):
        self.users = [100]
        self.opener = 100
        self.threads = {1: [], 2: [], 3: []}
        self.states = []
        mock = patch.object(cla, "api", self.api)
        mock.start()
        self.addCleanup(mock.stop)

    def api(self, path, data=None):
        if path.startswith("pulls/"):
            return dict(number=int(path.split("/")[1]), base=dict(ref="main"), state="open",
                        head=dict(sha="abc"), commits=1, user=dict(id=self.opener, login="opener"))
        if path == "graphql":
            nodes = [{"user": {"databaseId": uid, "login": f"user{uid}"} if uid else None}
                     for uid in self.users]
            row = dict(commit=dict(authors=dict(totalCount=len(nodes), nodes=nodes)))
            commits = dict(totalCount=1, pageInfo=dict(hasNextPage=False), nodes=[row])
            return dict(data=dict(repository=dict(pullRequest=dict(headRefOid="abc", commits=commits))))
        if path.startswith("issues/"):
            messages = self.threads[int(path.split("/")[1])]
            if data:
                messages.append(dict(user={"id": cla.BOT}, body=data["body"]))
            return messages
        self.assertEqual(path, "statuses/abc")
        self.states.append(data["state"])

    def sign(self, uid, text=cla.SIGN, action="created", sender=None):
        event = dict(comment=dict(user=dict(id=uid, login="demo", type="User"), body=text,
                                  html_url="https://example.org/fixture", created_at="fixture"),
                     sender={"id": sender or uid}, issue=dict(number=2, pull_request={"url": "fixture"}),
                     action=action)
        cla.run(event, 2)

    def test_request_uses_only_matching_open_heads(self):
        request = dict(event="pull_request", head_sha="abc", head_repository={"id": 9})
        pulls = [dict(number=i, state=state, base=dict(ref=base),
                      head=dict(sha=sha, repo=dict(id=repo)))
                 for i, (state, base, sha, repo) in enumerate([
                     ("closed", "main", "abc", 9), ("open", "dev", "abc", 9),
                     ("open", "main", "abc", 9), ("open", "main", "other", 9),
                     ("open", "main", "abc", 8)])]
        with patch.object(cla, "api", return_value=pulls) as lookup, patch.object(cla, "run") as run:
            cla.run_request(dict(request, event="push"))
            cla.run_request(request)
            lookup.assert_called_once_with("commits/abc/pulls?per_page=100&page=1")
            run.assert_called_once_with({}, 2)

    def test_documents(self):
        cla.verify_documents()
        for name in ["CONTRIBUTING.md", "CONTRIBUTING.zh-CN.md"]:
            self.assertIn(cla.SIGN, (ROOT / name).read_text())
        with patch.dict(cla.FILES, {"CLA.md": "outdated"}):
            with self.assertRaises(ValueError):
                cla.verify_documents()

    def test_owner(self):
        self.opener = cla.OWNER
        self.users = [cla.OWNER]
        cla.run({}, 2)
        self.assertEqual(self.states, ["pending", "success"])
        self.assertFalse(self.threads[1])

    def test_others_cannot_accept(self):
        self.sign(100, text=cla.SIGN + " but not really")
        self.sign(100, action="edited")
        self.sign(200)
        self.sign(100, sender=200)
        self.sign(100, text="/cla recheck")
        self.assertFalse(self.threads[1])
        self.assertNotIn("success", self.states)
        self.assertEqual(len(self.threads[2]), 1)

    def test_each_author_and_reuse(self):
        self.users = [200, 300]
        for uid in [100, 200, 300, 300]:
            self.sign(uid)
        self.assertEqual(self.states[1::2], ["failure", "failure", "success", "success"])
        self.assertEqual(len(self.threads[1]), 3)
        cla.run({}, 3)
        self.assertEqual(self.states[-1], "success")
        self.users.append(400)
        cla.run({}, 3)
        self.assertEqual(self.states[-1], "failure")

    def test_unlinked_author(self):
        self.users = [100, None]
        self.sign(100)
        self.assertEqual(self.states[-1], "failure")

    def test_forged_or_stale_receipt(self):
        self.sign(100)
        entry = self.threads[1][0]
        entry["user"]["id"] = 100
        cla.run({}, 2)
        self.assertEqual(self.states[-1], "failure")
        entry["user"]["id"] = cla.BOT
        record = json.loads(entry["body"].splitlines()[1])
        record["version"] = "0.9"
        entry["body"] = cla.MARK + "\n" + json.dumps(record)
        cla.run({}, 2)
        self.assertEqual(self.states[-1], "failure")

    def test_incomplete_report_is_an_error(self):
        with patch.object(cla, "contributors", side_effect=ValueError):
            with self.assertRaises(ValueError):
                cla.run({}, 2)
        self.assertEqual(self.states, ["pending", "error"])


if __name__ == "__main__":
    unittest.main()
