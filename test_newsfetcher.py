import json
import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout

import newsfetcher


class NewsFetcherTests(unittest.TestCase):
    def setUp(self):
        self.connection = newsfetcher.open_database(":memory:")
        self.addCleanup(self.connection.close)

    @patch("newsfetcher.requests.post")
    def test_rewrite_retries_invalid_response_and_accepts_at_least_60_words(self, post):
        invalid = Mock()
        invalid.json.return_value = {"choices": [{"message": {"content": json.dumps({"title": "Title", "body": "Too short"})}}]}
        valid = Mock()
        valid.json.return_value = {"choices": [{"message": {"content": json.dumps({"title": "Title", "body": " ".join(["word"] * 62)})}}]}
        post.side_effect = [invalid, valid]
        title, body = newsfetcher.rewrite_article("Original article", "https://example.com/v1/", "model", "key", original_title="Publisher title")
        self.assertEqual(title, "Title")
        self.assertEqual(len(body.split()), 62)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.args[0], "https://example.com/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["timeout"], 300)
        message = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertEqual(json.loads(message), {"title": "Publisher title", "body": "Original article"})

    @patch("newsfetcher.rewrite_article", return_value=("Rewritten title", " ".join(["word"] * 60)))
    @patch("newsfetcher.Article")
    @patch("newsfetcher.gnewsdecoder", return_value={"success": True, "decoded_url": "https://publisher.example/article"})
    def test_stores_resolved_article_and_skips_duplicate(self, decode, article_class, rewrite):
        article_class.return_value.text = "Full article"
        article_class.return_value.title = "Original title"
        article_class.return_value.top_image = "/image.jpg"
        item = {"url": "https://news.google.com/rss/articles/example"}
        output = io.StringIO()
        with self.assertLogs("newsfetcher", level="INFO") as logs, redirect_stdout(output):
            self.assertTrue(newsfetcher.process_article(item, self.connection, "http://localhost/v1", "model", None))
        self.assertIn("Original URL: https://publisher.example/article", logs.output[0])
        self.assertIn("AI-generated title: Rewritten title", output.getvalue())
        self.assertIn("AI-generated body: " + " ".join(["word"] * 60), output.getvalue())
        self.assertFalse(newsfetcher.process_article(item, self.connection, "http://localhost/v1", "model", None))
        row = self.connection.execute("SELECT source_url, title, body, image_url FROM articles").fetchone()
        self.assertEqual(row, ("https://publisher.example/article", "Rewritten title", " ".join(["word"] * 60), "https://publisher.example/image.jpg"))
        article_class.assert_called_once_with("https://publisher.example/article", request_timeout=30)
        rewrite.assert_called_once_with("Full article", "http://localhost/v1", "model", None, 300, "Original title")

    def test_migrates_existing_database_without_removing_images(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "news.db")
            old = sqlite3.connect(path)
            try:
                old.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, source_url TEXT UNIQUE, title TEXT, body TEXT, image BLOB, image_content_type TEXT)")
                old.execute("INSERT INTO articles (source_url, title, body, image) VALUES (?, ?, ?, ?)", ("https://example.com", "Title", "Body", b"old image"))
                old.commit()
            finally:
                old.close()
            connection = newsfetcher.open_database(path)
            try:
                self.assertEqual(connection.execute("SELECT image, image_url FROM articles").fetchone(), (b"old image", None))
            finally:
                connection.close()

    @patch("newsfetcher.requests.post")
    def test_rewrite_rejects_extra_fields(self, post):
        post.return_value.json.return_value = {"choices": [{"message": {"content": json.dumps({"title": "Title", "body": " ".join(["word"] * 60), "extra": "No"})}}]}
        with self.assertRaises(ValueError):
            newsfetcher.rewrite_article("Article", "http://localhost/v1", "model", None)
        self.assertEqual(post.call_count, 3)

    @patch("newsfetcher.requests.post")
    def test_rewrite_rejects_valid_body_below_minimum_after_retries(self, post):
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": json.dumps({
                "title": "Valid title",
                "body": " ".join(["word"] * 50),
            })}}]
        }

        with self.assertRaisesRegex(ValueError, "at least 60 words"):
            newsfetcher.rewrite_article("Article", "http://localhost/v1", "model", None)

        self.assertEqual(post.call_count, 3)
        self.assertIn("body contains only 50 words", post.call_args.kwargs["json"]["messages"][-1]["content"])

    @patch("newsfetcher.requests.post")
    def test_rewrite_accepts_json_in_markdown_fence(self, post):
        result = json.dumps({"title": "Title", "body": " ".join(["word"] * 60)})
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": f"```json\n{result}\n```"}}]
        }

        title, body = newsfetcher.rewrite_article("Article", "http://localhost/v1", "model", None)

        self.assertEqual(title, "Title")
        self.assertEqual(len(body.split()), 60)

    @patch("newsfetcher.requests.post")
    def test_rewrite_retries_body_over_maximum_words(self, post):
        too_long = Mock()
        too_long.json.return_value = {
            "choices": [{"message": {"content": json.dumps({
                "title": "Title",
                "body": " ".join(["word"] * 71),
            })}}]
        }
        valid = Mock()
        valid.json.return_value = {
            "choices": [{"message": {"content": json.dumps({
                "title": "Title",
                "body": " ".join(["word"] * 70),
            })}}]
        }
        post.side_effect = [too_long, valid]

        _, body = newsfetcher.rewrite_article(
            "Article",
            "http://localhost/v1",
            "model",
            None,
            max_words=70,
        )

        self.assertEqual(len(body.split()), 70)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(len(body.split()), 70)

    @patch("newsfetcher.gnewsdecoder", return_value={"success": False})
    def test_invalid_google_url_is_rejected(self, decode):
        with self.assertRaises(ValueError):
            newsfetcher.resolve_url("https://news.google.com/articles/example")

    @patch("newsfetcher.gnewsdecoder", return_value={"success": True, "decoded_url": "https://news.google.com/rss/articles/example"})
    def test_unresolved_google_url_is_rejected(self, decode):
        with self.assertRaises(ValueError):
            newsfetcher.resolve_url("https://news.google.com/rss/articles/example")

    @patch("newsfetcher.GNews")
    def test_default_search_uses_top_news(self, news_class):
        news_class.return_value.get_top_news.return_value = []
        newsfetcher.main(["--database", ":memory:", "--model", "model"])
        news_class.return_value.get_top_news.assert_called_once_with()
        news_class.return_value.get_news_by_topic.assert_not_called()

    @patch.dict("os.environ", {}, clear=True)
    @patch("newsfetcher.process_article")
    @patch("newsfetcher.GNews")
    def test_default_model_and_endpoint(self, news_class, process):
        item = {"url": "https://example.com/article"}
        news_class.return_value.get_top_news.return_value = [item]
        newsfetcher.main(["--database", ":memory:"])
        args = process.call_args.args
        self.assertEqual(args[0], item)
        self.assertEqual(args[2:], ("http://local.seekgpt.org/v1", "gemma4-lite", None, 300))

    @patch("newsfetcher.process_article")
    @patch("newsfetcher.GNews")
    def test_custom_api_timeout(self, news_class, process):
        news_class.return_value.get_top_news.return_value = [{"url": "https://example.com/article"}]
        newsfetcher.main(["--database", ":memory:", "--api-timeout", "600"])
        self.assertEqual(process.call_args.args[-1], 600)

    def test_invalid_api_timeout(self):
        with self.assertRaises(SystemExit):
            newsfetcher.main(["--api-timeout", "0"])

    @patch("newsfetcher.rewrite_article", return_value=("Title", " ".join(["word"] * 60)))
    @patch("newsfetcher.Article")
    def test_missing_image_is_stored_as_null(self, article_class, rewrite):
        article_class.return_value.text = "Full article"
        article_class.return_value.title = "Original title"
        article_class.return_value.top_image = ""
        newsfetcher.process_article({"url": "https://example.com/article"}, self.connection, "http://localhost/v1", "model", None)
        self.assertIsNone(self.connection.execute("SELECT image_url FROM articles").fetchone()[0])


if __name__ == "__main__":
    unittest.main()