import unittest
from unittest.mock import patch

import requests

from supabase_db import ARTICLES_TABLE, TRANSLATED_TABLE, SupabaseClient, SupabaseError
from translate import configured_proxy, make_bhashini_request, random_browser_headers, translate as bhashini_translate
from translate_worker import find_next_translation, retry_translation, run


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

    @patch("translate.requests.post")
    def test_connection_reset_is_reported_as_retryable_error(self, post_mock):
        post_mock.side_effect = ConnectionResetError(104, "Connection reset by peer")

        result = make_bhashini_request("https://example.com", {}, {})

        self.assertEqual(result["status"], 502)
        self.assertIn("Connection reset by peer", result["detail"])

    @patch("translate.requests.post")
    def test_read_timeout_is_reported_as_gateway_timeout(self, post_mock):
        post_mock.side_effect = requests.exceptions.ReadTimeout("Read timed out")

        result = make_bhashini_request("https://example.com", {}, {})

        self.assertEqual(result["status"], 504)
        self.assertIn("Read timed out", result["detail"])

    @patch("translate.make_bhashini_request")
    def test_bhashini_request_disables_connection_reuse(self, request_mock):
        request_mock.return_value = {"pipelineResponse": [{"output": [{"target": "Test"}]}]}

        bhashini_translate("Test", target_language="hi")

        headers = request_mock.call_args.args[1]
        self.assertEqual(headers["Connection"], "close")

    def test_supabase_headers_disable_connection_reuse(self):
        database = SupabaseClient(url="https://example.com", secret_key="test-secret")

        self.assertEqual(database._headers(write=True)["Connection"], "close")

    def test_random_browser_headers_include_request_metadata(self):
        headers = random_browser_headers()

        self.assertEqual(headers["Priority"], "u=1, i")
        self.assertEqual(headers["Referer"], "https://anuvaad.bhashini.gov.in/text-to-text-translation")
        self.assertEqual(headers["sec-fetch-dest"], "empty")

    @patch.dict("os.environ", {"BHASHINI_HTTP_PROXIES": "http://one:8080, http://two:8080"})
    def test_proxy_selection_accepts_configured_proxy_pool(self):
        selected = configured_proxy()

        self.assertIn(selected, {"http://one:8080", "http://two:8080"})

    @patch("translate_worker.time.sleep")
    @patch("translate_worker.translate")
    def test_connection_reset_uses_long_retry_backoff(self, translate_mock, sleep_mock):
        translate_mock.return_value = (
            None,
            {"status": 502, "detail": "Connection reset by peer", "error": "reset"},
        )

        translated, error = retry_translation("text", "hi", 5.0)

        self.assertIsNone(translated)
        self.assertEqual(error["status"], 502)
        self.assertEqual(sleep_mock.call_count, 2)
        sleep_mock.assert_called_with(60)

    @patch("translate_worker.random.randint", return_value=90)
    @patch("translate_worker.time.sleep")
    @patch("translate_worker.find_next_translation")
    def test_connection_error_waits_randomly(
        self,
        find_next_mock,
        sleep_mock,
        randint_mock,
    ):
        find_next_mock.side_effect = [
            SupabaseError(
                "Connection error: ('Connection aborted.', "
                "ConnectionResetError(104, 'Connection reset by peer'))"
            ),
            None,
        ]

        run(self.database, interval=5.0, poll_interval=5.0, once=True)

        randint_mock.assert_called_once_with(60, 120)
        self.assertIn(90, [call.args[0] for call in sleep_mock.call_args_list])


if __name__ == "__main__":
    unittest.main()
