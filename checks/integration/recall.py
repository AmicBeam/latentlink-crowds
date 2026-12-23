"""Check temporal and permission filters with real FTS5 and sqlite-vec operators.

Vectors are synthetic. These fixtures test candidate selection, not embedding quality.
"""
import sqlite3
import unittest

import sqlite_vec


class Recall(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.enable_load_extension(True)
        try:
            sqlite_vec.load(self.db)
        finally:
            self.db.enable_load_extension(False)
        self.db.executescript("""
            CREATE TABLE facts (
                id INTEGER PRIMARY KEY, owner TEXT, remote_ok INT, text TEXT, alias TEXT,
                valid_start INT, valid_end INT, known_start INT, known_end INT, embedding BLOB
            );
            CREATE VIRTUAL TABLE words USING fts5(text, tokenize='trigram');
        """)
        # On day 5 we learn that on day 3 the user's city changed.
        for row in [
            (1, "u", 1, "用户住在南京", "南京", 1, 99, 1, 5, [0, 1]),
            (2, "u", 1, "用户住在南京", "南京", 1, 3, 5, 99, [0, 1]),
            (3, "u", 1, "用户住在上海", "上海", 3, 99, 5, 99, [0, 1]),
            (4, "u", 1, "复梦天使舞蹈", "复梦", 1, 99, 1, 99, [1, .2]),
            (5, "u", 0, "复梦天使私人材料", "复梦", 1, 99, 1, 99, [1, 0]),
            (6, "v", 1, "复梦天使另一位用户", "复梦", 1, 99, 1, 99, [1, 0]),
        ]:
            self.db.execute("INSERT INTO facts VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (*row[:-1], sqlite_vec.serialize_float32(row[-1])))
        self.db.execute("INSERT INTO words(rowid,text) SELECT id,text FROM facts")

    def allowed(self, valid, known):
        self.db.execute("DROP TABLE IF EXISTS temp.permitted")
        self.db.execute("""
            CREATE TEMP TABLE permitted AS SELECT id,alias,embedding FROM facts
            WHERE owner='u' AND remote_ok=1 AND valid_start<=? AND ?<valid_end
                AND known_start<=? AND ?<known_end
        """, (valid, valid, known, known))

    def test_bitemporal(self):
        for valid, known, expected in [(4, 4, 1), (2, 5, 2), (4, 5, 3)]:
            self.allowed(valid, known)
            matches = self.db.execute("SELECT id FROM permitted WHERE id<4").fetchall()
            self.assertEqual(matches, [(expected,)])

    def test_filters_before_top_k(self):
        self.allowed(6, 6)
        # Index only allowed rows to keep corpus statistics permission scoped.
        self.db.execute("CREATE VIRTUAL TABLE temp.scoped USING fts5(text, tokenize='trigram')")
        self.db.execute("""INSERT INTO scoped(rowid,text)
            SELECT words.rowid,words.text FROM words JOIN permitted ON words.rowid=permitted.id""")
        for term, ids in [("复梦天使", [(4,)]), ("复梦", [])]:
            hits = self.db.execute("SELECT rowid FROM scoped WHERE scoped MATCH ?", (term,))
            self.assertEqual(hits.fetchall(), ids)
        self.assertEqual(self.db.execute("SELECT id FROM permitted WHERE alias='复梦'").fetchall(),
                         [(4,)])
        vector = sqlite_vec.serialize_float32([1, 0])
        self.assertEqual(self.db.execute("""
            SELECT id FROM permitted ORDER BY vec_distance_cosine(embedding, ?), id LIMIT 1
        """, (vector,)).fetchall(), [(4,)])
        self.db.execute("UPDATE facts SET remote_ok=0 WHERE id=4")
        self.allowed(6, 6)
        self.assertEqual(self.db.execute("""
            SELECT id FROM permitted WHERE vec_distance_cosine(embedding, ?) < 0.1
        """, (vector,)).fetchall(), [])
        # A stale index MUST be retired on a scope change.
        self.db.execute("DROP TABLE temp.scoped")
        print("OK: trigram + short alias, scoped vector top-1 and revocation")


if __name__ == "__main__":
    unittest.main()
