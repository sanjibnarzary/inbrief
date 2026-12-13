import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import rssnewsfetcher


class RssNewsFetcherTests(unittest.TestCase):
    def setUp(self):
        self.connection = rssnewsfetcher.open_database(":memory:")
        self.addCleanup(self.connection.close)

    def test_read_feed_urls_skips_blank_lines_and_comments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "feeds.txt")
            with open(path, "w", encoding="utf-8") as stream:
                stream.write("# India news\n\nhttps://example.com/feed.xml\n")

            self.assertEqual(
                rssnewsfetcher.read_feed_urls(path),
                ["https://example.com/feed.xml"],
            )

    def test_publisher_and_images_are_extracted_from_feed_item(self):
        feed = Mock()
        feed.feed = {"title": "Example News"}
        item = {
            "media_content": [
                {"type": "image/jpeg", "url": "/images/story.jpg"},
            ],
        }

        self.assertEqual(
            rssnewsfetcher.publisher_name(feed, "https://feeds.example.com/news.xml"),
            "Example News",
        )
        self.assertEqual(
            rssnewsfetcher.image_from_item(item, "https://news.example.com/article"),
            "https://news.example.com/images/story.jpg",
        )

    def test_link_key_ignores_tracking_parameters_and_fragments(self):
        self.assertEqual(
            rssnewsfetcher.article_link_key(
                "https://News.Example.com/article/?utm_source=rss&ref=home#section"
            ),
            "https://news.example.com/article",
        )

    @patch("rssnewsfetcher.rewrite_article")
    @patch("rssnewsfetcher.extract_article")
    def test_process_feed_item_preserves_metadata_and_enforces_max_words(
        self, extract, rewrite
    ):
        extract.return_value = (
            "Original headline",
            "Full article",
            "https://news.example.com/photo.jpg",
            "2026-12-13T08:30:00Z",
        )
        rewrite.return_value = ("Rewritten headline", " ".join(["word"] * 65))
        item = {"link": "https://news.example.com/article"}

        with redirect_stdout(io.StringIO()):
            stored = rssnewsfetcher.process_feed_item(
                item,
                self.connection,
                "https://feeds.example.com/news.xml",
                "Example News",
                "http://localhost/v1",
                "model",
                None,
            )

        self.assertTrue(stored)
        row = self.connection.select(filters={"source_url": "eq.https://news.example.com/article"})[0]
        self.assertEqual(
            (
                row["source_url"],
                row["feed_url"],
                row["publisher_name"],
                row["original_title"],
                row["title"],
                row["body"],
                row["image_url"],
                row["published_at"],
                row["category"],
            ),
            (
                "https://news.example.com/article",
                "https://feeds.example.com/news.xml",
                "Example News",
                "Original headline",
                "Rewritten headline",
                " ".join(["word"] * 65),
                "https://news.example.com/photo.jpg",
                "2026-12-13T08:30:00Z",
                "Top Stories / Headlines",
            ),
        )
        self.assertEqual(rewrite.call_args.kwargs["max_words"], 70)
        self.assertFalse(
            rssnewsfetcher.process_feed_item(
                item,
                self.connection,
                "https://feeds.example.com/news.xml",
                "Example News",
                "http://localhost/v1",
                "model",
                None,
            )
        )
        with patch("rssnewsfetcher.extract_article") as extract:
            self.assertFalse(
                rssnewsfetcher.process_feed_item(
                    {
                        "link": (
                            "https://news.example.com/article"
                            "?utm_source=another-feed#comments"
                        )
                    },
                    self.connection,
                    "https://another.example.com/feed.xml",
                    "Another Feed",
                    "http://localhost/v1",
                    "model",
                    None,
                )
            )
            extract.assert_not_called()

    @patch("rssnewsfetcher.rewrite_article")
    @patch("rssnewsfetcher.Article")
    def test_feed_summary_is_used_when_publisher_extraction_fails(
        self, article_class, rewrite
    ):
        article_class.return_value.download.side_effect = RuntimeError("blocked")
        article_class.return_value.title = ""
        article_class.return_value.text = ""
        article_class.return_value.top_image = ""
        rewrite.return_value = ("Title", " ".join(["word"] * 60))
        item = {
            "title": "Original title",
            "link": "https://news.example.com/article",
            "summary": "<p>Summary supplied by the feed.</p>",
        }

        with redirect_stdout(io.StringIO()):
            rssnewsfetcher.process_feed_item(
                item,
                self.connection,
                "https://feeds.example.com/news.xml",
                "Example News",
                "http://localhost/v1",
                "model",
                None,
            )

        self.assertEqual(rewrite.call_args.args[0], "Summary supplied by the feed.")


if __name__ == "__main__":
    unittest.main()
