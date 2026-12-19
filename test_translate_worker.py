import unittest
from unittest.mock import patch

from supabase_db import ARTICLES_TABLE, TRANSLATED_TABLE, SupabaseClient
from translate_worker import find_next_translation, run


class TranslationWorkerTests(unittest.TestCase):
    def setUp(self):
        self.database = SupabaseClient(url="memory://")
        self.database.upsert_table(
            ARTICLES_TABLE,
            {
                "id": 1,
                "title": "A short news headline",
                "body": "A short news article body.",
                "created_at": "2026-12-19T00:00:00Z",
            },
            on_conflict="id",
        )

    def test_finds_first_missing_language_pair(self):
        work = find_next_translation(self.database)
        self.assertIsNotNone(work)
        article, language_code, language_name = work
        self.assertEqual(article["id"], 1)
        self.assertEqual(language_code, "as")
        self.assertEqual(language_name, "Assamese")

    def test_finds_new_article_when_added_after_startup(self):
        self.database.upsert_table(
            ARTICLES_TABLE,
            {
                "id": 2,
                "title": "A newly published headline",
                "body": "A newly published article body.",
                "published_at": "2026-12-19T12:00:00Z",
                "created_at": "2026-12-19T12:00:00Z",
            },
            on_conflict="id",
        )

        work = find_next_translation(self.database)

        article, language_code, language_name = work
        self.assertEqual(article["id"], 2)
        self.assertEqual(language_code, "as")
        self.assertEqual(language_name, "Assamese")

    @patch("translate_worker.time.sleep")
    @patch("translate_worker.translate")
    def test_once_translates_title_and_body_and_saves_row(self, translate_mock, _sleep_mock):
        translate_mock.side_effect = [
            ("Translated headline", None),
            ("Translated article body", None),
        ]

        run(self.database, interval=5.0, once=True)

        rows = self.database.select_table(
            TRANSLATED_TABLE,
            columns="article_id,language_code,title,body",
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["article_id"], 1)
        self.assertEqual(rows[0]["language_code"], "as")
        self.assertEqual(rows[0]["title"], "Translated headline")
        self.assertEqual(rows[0]["body"], "Translated article body")


if __name__ == "__main__":
    unittest.main()
