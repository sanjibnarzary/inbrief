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

    @patch("rssnewsfetcher.time.sleep")
    @patch("rssnewsfetcher.random.uniform", return_value=4)
    @patch("rssnewsfetcher.process_feed_item")
    @patch("rssnewsfetcher.fetch_feed")
    @patch("rssnewsfetcher.read_feed_urls")
    def test_waits_between_attempts_across_feeds_even_after_failure(
        self, read_feeds, fetch_feed, process, uniform, sleep
    ):
        read_feeds.return_value = ["https://second.example/feed", "https://first.example/feed"]
        first = Mock()
        first.feed = {"title": "First"}
        first.entries = [{"link": "https://first.example/1"}, {"link": "https://first.example/2"}]
        second = Mock()
        second.feed = {"title": "Second"}
        second.entries = [{"link": "https://second.example/1"}]
        fetch_feed.side_effect = [second, first]
        events = []

        def attempt(*args):
            events.append("attempt")
            if len(events) == 1:
                raise ValueError("failed")
            return False

        process.side_effect = attempt
        sleep.side_effect = lambda delay: events.append(("sleep", delay))

        with self.assertLogs("rssnewsfetcher", level="WARNING"):
            rssnewsfetcher.main(["--database", ":memory:"])

        self.assertEqual(events, ["attempt", ("sleep", 4), "attempt", ("sleep", 4), "attempt"])
        self.assertEqual(uniform.call_args_list, [unittest.mock.call(3, 5)] * 2)

    @patch.dict("os.environ", {"RSS_RATE_LIMITED_HOSTS": "limited.example"})
    @patch("rssnewsfetcher.time.monotonic")
    @patch("rssnewsfetcher.time.sleep")
    @patch("rssnewsfetcher.random.uniform")
    @patch("rssnewsfetcher.process_feed_item")
    @patch("rssnewsfetcher.fetch_feed")
    @patch("rssnewsfetcher.read_feed_urls")
    def test_interleaves_articles_during_configured_site_cooldowns(
        self, read_feeds, fetch_feed, process, uniform, sleep, monotonic
    ):
        read_feeds.return_value = ["https://second.example/feed", "https://first.example/feed"]
        first = Mock()
        first.feed = {"title": "First"}
        first.entries = [
            {"link": "https://www.telegraph.co.uk/1"},
            {"link": "https://www.telegraph.co.uk/2"},
            {"link": "https://sub.limited.example/1"},
            {"link": "https://limited.example/2"},
        ]
        second = Mock()
        second.feed = {"title": "Second"}
        second.entries = [{"link": "https://other.example/1"}]
        fetch_feed.side_effect = [second, first]
        clock = [0]
        attempts = []
        monotonic.side_effect = lambda: clock[0]
        sleep.side_effect = lambda delay: clock.__setitem__(0, clock[0] + delay)
        uniform.side_effect = lambda low, high: low

        def attempt(item, *args):
            attempts.append((item["link"], clock[0]))
            if item["link"].endswith("telegraph.co.uk/1"):
                raise ValueError("failed")
            return True

        process.side_effect = attempt
        with self.assertLogs("rssnewsfetcher", level="WARNING"):
            rssnewsfetcher.main(["--database", ":memory:"])

        self.assertEqual(
            attempts,
            [
                ("https://www.telegraph.co.uk/1", 0),
                ("https://sub.limited.example/1", 3),
                ("https://other.example/1", 6),
                ("https://www.telegraph.co.uk/2", 10),
                ("https://limited.example/2", 13),
            ],
        )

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
