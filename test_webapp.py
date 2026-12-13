import json
import io
import os
import tempfile
import unittest

import webapp
from PIL import Image


class WebAppTests(unittest.TestCase):
    def setUp(self):
        from supabase_db import SupabaseClient
        self.database = SupabaseClient(url="memory://")
        self.database.insert({
            "source_url": "https://example.com/story",
            "publisher_name": "Example News",
            "original_title": "Original headline",
            "title": "Rewritten headline",
            "body": "Rewritten body",
            "image_url": None,
            "published_at": "2026-12-13T08:30:00Z",
            "category": "Technology",
        })

    def test_read_articles_returns_supabase_article(self):
        articles = webapp.read_articles(self.database)

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["publisher_name"], "Example News")
        self.assertIsNone(articles[0]["image_url"])
        self.assertEqual(articles[0]["published_at"], "2026-12-13T08:30:00Z")
        self.assertEqual(articles[0]["category"], "Technology")
        self.assertEqual(articles[0]["direct_url"], "/news/rewritten-headline")
        self.assertNotIn("image", articles[0])

    def test_article_can_be_read_directly_by_title_slug(self):
        article = webapp.read_article_by_slug(
            self.database, "rewritten-headline"
        )

        self.assertIsNotNone(article)
        self.assertEqual(article["title"], "Rewritten headline")
        self.assertIsNone(
            webapp.read_article_by_slug(self.database, "missing-story")
        )

    def test_article_slug_normalizes_punctuation_and_unicode(self):
        self.assertEqual(
            webapp.article_slug("  India’s economy: ₹10 growth!  "),
            "indias-economy-10-growth",
        )

    def test_read_image_returns_none_without_legacy_blob(self):
        self.assertIsNone(webapp.read_image(self.database, 1))

    def test_article_document_contains_share_metadata(self):
        article = webapp.read_article_by_slug(
            self.database, "rewritten-headline"
        )
        document = webapp.article_document(
            "<html><head><title>Old</title>"
            '<meta name="description" content="old"></head><body></body></html>',
            article,
            "https://inbrief.example",
        )

        self.assertIn('<title>Rewritten headline</title>', document)
        self.assertIn(
            '<meta property="og:url" '
            'content="https://inbrief.example/news/rewritten-headline">',
            document,
        )
        self.assertIn(
            '<meta property="og:image" '
            'content="https://inbrief.example/api/news/1/share.png">',
            document,
        )
        self.assertIn('name="twitter:card" content="summary_large_image"', document)

    def test_share_card_is_generated_as_png(self):
        article = webapp.read_article_by_slug(
            self.database, "rewritten-headline"
        )

        content = webapp.render_share_card(self.database, article)

        self.assertTrue(content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(content), 1000)
        image = Image.open(io.BytesIO(content))
        self.assertEqual(image.size, (1080, 1350))


if __name__ == "__main__":
    unittest.main()
