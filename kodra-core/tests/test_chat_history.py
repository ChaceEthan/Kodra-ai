"""PR #105: server Ask history -- persistence, isolation, search."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.chat_history import (build_record, list_page,  # noqa: E402
                                 sanitize_entries, title_from_entries,
                                 valid_conversation_id)
from server.storage import JsonStorage  # noqa: E402


def entry(task, answer="ok", mode="ask", **kw):
    return {"task": task, "mode": mode,
            "result": {"final_answer": answer}, **kw}


class ChatHistoryLogic(unittest.TestCase):
    def test_empty_draft_creates_no_record(self):
        self.assertIsNone(build_record("u1", "c_1", {"entries": []}))
        self.assertIsNone(build_record("u1", "c_1", {}))

    def test_auto_title_from_first_message_and_voice(self):
        r = build_record("u1", "c_1",
                         {"title": "New chat",
                          "entries": [entry("How do I build a website?")]})
        self.assertEqual(r["title"], "How do I build a website?")
        self.assertEqual(title_from_entries(
            [{"task": "", "voice": {"transcript": "Business ideas"}}]),
            "Business ideas")

    def test_build_entries_and_heavy_media_stripped(self):
        entries = sanitize_entries([
            entry("build it", mode="build",
                  build={"html": "<html>app</html>"}),
            entry("look", images=[{"name": "a.png",
                                   "dataUrl": "data:image/png;base64,xx"}],
                  voice={"dataUrl": "data:audio", "transcript": "hi",
                         "durationSeconds": 3}),
        ])
        self.assertEqual(len(entries), 1)  # build chat stays in My Apps
        self.assertEqual(entries[0]["images"][0]["dataUrl"], "")
        self.assertEqual(entries[0]["voice"]["transcript"], "hi")
        self.assertEqual(entries[0]["voice"]["dataUrl"], "")

    def test_search_title_and_content_and_pagination(self):
        records = []
        for i in range(5):
            records.append(build_record(
                "u1", f"c_{i}",
                {"entries": [entry(f"question {i}",
                                   answer="python help" if i == 3 else "x")],
                 "updatedAt": 1_700_000_000_000 + i * 1000}))
        page = list_page(records, query="python")
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["conversations"][0]["id"], "c_3")
        page = list_page(records, limit=2, offset=0)
        self.assertTrue(page["has_more"])
        self.assertEqual(page["conversations"][0]["id"], "c_4")
        self.assertFalse(valid_conversation_id("../etc"))
        self.assertTrue(valid_conversation_id("c_abc-123"))


class ChatHistoryStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        users = os.path.join(self.tmp.name, "users.json")
        self.store = JsonStorage(users_path=users)

    def tearDown(self):
        self.tmp.cleanup()

    def test_persist_isolation_rename_archive_delete(self):
        rec = build_record("u1", "c_1",
                           {"entries": [entry("hello")]})
        self.assertTrue(self.store.conversation_upsert(rec))
        # Survives a fresh storage object (server restart).
        again = JsonStorage(users_path=os.path.join(self.tmp.name,
                                                    "users.json"))
        self.assertEqual(len(again.conversation_list("u1")), 1)
        self.assertEqual(again.conversation_list("u2"), [])
        # Another user cannot overwrite or delete it.
        evil = build_record("u2", "c_1", {"entries": [entry("hijack")]})
        self.assertFalse(again.conversation_upsert(evil))
        self.assertFalse(again.conversation_delete("c_1", "u2"))
        self.assertEqual(again.conversation_get("c_1")["title"], "hello")
        # Rename + archive via upsert, then delete by owner.
        rec["title"] = "Renamed"
        rec["archived"] = True
        self.assertTrue(again.conversation_upsert(rec))
        got = again.conversation_get("c_1")
        self.assertEqual((got["title"], got["archived"]),
                         ("Renamed", True))
        self.assertTrue(again.conversation_delete("c_1", "u1"))
        self.assertEqual(again.conversation_list("u1"), [])

    def test_import_idempotent_no_duplicates(self):
        for _ in range(3):
            rec = build_record("u1", "c_9",
                               {"entries": [entry("same chat")]})
            self.assertTrue(self.store.conversation_upsert(rec))
        self.assertEqual(len(self.store.conversation_list("u1")), 1)


if __name__ == "__main__":
    unittest.main()
