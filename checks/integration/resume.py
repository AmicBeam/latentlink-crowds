"""Synthetic crash/restart at an approval boundary. No model, network or delivery."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class Run(TypedDict):
    ref: str
    revision: int
    decision: str


def graph(db: sqlite3.Connection, ledger: sqlite3.Connection):
    def choose(run: Run):
        # The runtime can re-enter this function. No side effects before interrupt.
        accept = interrupt({"candidate": run["ref"], "expected": run["revision"]})
        # A confirmation is bound to this version and does not expand its scope.
        if accept != {"ref": run["ref"], "revision": run["revision"], "accept": True}:
            return {"decision": "declined"}
        with ledger:
            cursor = ledger.execute(
                """INSERT OR IGNORE INTO simulated_outbox
                   SELECT id, version FROM proposals
                   WHERE id=? AND version=? AND active=1""",
                (run["ref"], run["revision"]),
            )
        return {"decision": "staged" if cursor.rowcount else "suppressed"}

    builder = StateGraph(Run)
    builder.add_node("review", choose)
    builder.add_edge(START, "review")
    builder.add_edge("review", END)
    return builder.compile(checkpointer=SqliteSaver(db))


class Recovery(unittest.TestCase):
    def test_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "jobs.sqlite"
            ledger = sqlite3.connect(":memory:")
            self.addCleanup(ledger.close)
            ledger.executescript("""
                CREATE TABLE proposals(id TEXT PRIMARY KEY, version INT, active INT);
                CREATE TABLE simulated_outbox(id TEXT, version INT, UNIQUE(id,version));
                INSERT INTO proposals VALUES('ok',1,1),('revoked',1,1),('stale',1,1),
                    ('reject',1,1),('already',1,1);
                INSERT INTO simulated_outbox VALUES('already',1);
            """)
            refs = ["ok", "revoked", "stale", "reject", "already"]
            db = sqlite3.connect(path, check_same_thread=False)
            app = graph(db, ledger)
            for ref in refs:
                config = {"configurable": {"thread_id": ref}}
                app.invoke({"ref": ref, "revision": 1, "decision": "pending"}, config)
                self.assertEqual(app.get_state(config).next, ("review",))
            db.close()
            # The durable business state changes while the workflow is offline.
            ledger.executescript("""
                UPDATE proposals SET active=0 WHERE id='revoked';
                UPDATE proposals SET version=2 WHERE id='stale';
            """)
            db = sqlite3.connect(path, check_same_thread=False)
            self.addCleanup(db.close)
            app = graph(db, ledger)
            for ref in refs:
                config = {"configurable": {"thread_id": ref}}
                signal = {"ref": ref, "revision": 1, "accept": ref != "reject"}
                result = app.invoke(Command(resume=signal), config)
                expected = {"ok": "staged", "reject": "declined"}.get(ref, "suppressed")
                self.assertEqual(result["decision"], expected, ref)
                self.assertFalse(app.get_state(config).next)
            self.assertEqual(ledger.execute("SELECT id FROM simulated_outbox ORDER BY id").fetchall(),
                             [("already",), ("ok",)])
            print("OK: reopened checkpoint file, accepted/revoked/stale/declined/deduplicated")


if __name__ == "__main__":
    unittest.main()
