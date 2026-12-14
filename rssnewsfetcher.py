"""Fetch RSS articles with a 3-5 second pause and per-site cooldowns.

Add cooldown domains with --rate-limited-host or RSS_RATE_LIMITED_HOSTS
(comma-separated). The Telegraph is always included.
"""

import argparse
import html
import logging
import os
import random
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import feedparser
import requests
from newspaper import Article

from newsfetcher import (
	article_link_key,
	classify_article,
	normalize_published_at,
	open_database,
	resolve_url,
	rewrite_article,
)


LOGGER = logging.getLogger(__name__)
DEFAULT_FEEDS_FILE = Path(__file__).with_name("rssfeeds.txt")
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
DEFAULT_RATE_LIMITED_HOSTS = ("telegraph.co.uk",)


def read_feed_urls(path):
	feeds = []
	for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
		url = line.strip()
		if not url or url.startswith("#"):
			continue
		parsed = urlparse(url)
		if parsed.scheme not in ("http", "https") or not parsed.hostname:
			raise ValueError(f"Invalid RSS feed URL on line {line_number}: {url}")
		feeds.append(url)
	if not feeds:
		raise ValueError(f"No RSS feed URLs found in {path}")
	return feeds


def fetch_feed(feed_url, timeout=30):
	response = requests.get(
		feed_url,
		headers={"User-Agent": "inbrief-rss-news-fetcher/1.0"},
		timeout=timeout,
	)
	response.raise_for_status()
	feed = feedparser.parse(response.content)
	if not feed.entries:
		raise ValueError("Feed did not contain any entries")
	return feed


def publisher_name(feed, feed_url):
	name = (feed.feed.get("title") or feed.feed.get("publisher") or "").strip()
	if name:
		return html.unescape(name)
	hostname = urlparse(feed_url).hostname or ""
	return hostname.removeprefix("www.").split(".", 1)[0].replace("-", " ").title()


def item_link(item):
	link = (item.get("link") or "").strip()
	parsed = urlparse(link)
	if parsed.scheme not in ("http", "https") or not parsed.hostname:
		raise ValueError("Feed item has no valid original link")
	return link


def image_from_item(item, article_url):
	candidates = []
	image = item.get("image")
	if isinstance(image, dict):
		candidates.append(image.get("href") or image.get("url"))
	candidates.extend(
		media.get("url") for media in item.get("media_content", [])
		if isinstance(media, dict) and (
			media.get("medium") == "image"
			or media.get("type", "").startswith("image/")
		)
	)
	candidates.extend(
		thumbnail.get("url") for thumbnail in item.get("media_thumbnail", [])
		if isinstance(thumbnail, dict)
	)
	candidates.extend(
		enclosure.get("href") for enclosure in item.get("links", [])
		if isinstance(enclosure, dict)
		and (
			enclosure.get("type") in IMAGE_TYPES
			or enclosure.get("rel") == "enclosure"
			and enclosure.get("type", "").startswith("image/")
		)
	)
	for candidate in candidates:
		normalized = normalize_image_url(candidate, article_url)
		if normalized:
			return normalized
	return None


def normalize_image_url(candidate, article_url):
	if not candidate or not isinstance(candidate, str):
		return None
	image_url = urljoin(article_url, candidate.strip())
	parsed = urlparse(image_url)
	if parsed.scheme not in ("http", "https") or not parsed.hostname:
		return None
	return image_url


def item_text(item):
	parts = []
	for content in item.get("content", []):
		if isinstance(content, dict) and content.get("value"):
			parts.append(content["value"])
	parts.extend(filter(None, (item.get("summary"), item.get("description"))))
	return "\n".join(
		re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", part))).strip()
		for part in parts
	).strip()


def extract_article(original_link, item):
	original_title = (item.get("title") or "").strip()
	feed_text = item_text(item)
	article = Article(original_link, request_timeout=30)
	try:
		article.download()
		article.parse()
	except Exception as error:
		LOGGER.debug("Publisher extraction failed for %s: %s", original_link, error)
	title = (article.title.strip() if article.title else original_title)
	text = (article.text.strip() if article.text else feed_text)
	if not title:
		raise ValueError("No article title found")
	if not text:
		raise ValueError("No article text extracted")
	published_at = normalize_published_at(
		item.get("published") or item.get("updated") or item.get("published_parsed") or item.get("updated_parsed")
	)
	published_at = published_at or normalize_published_at(getattr(article, "publish_date", None))
	return title, text, normalize_image_url(article.top_image, original_link), published_at


def process_feed_item(item, connection, feed_url, publisher, base_url, model, api_key, api_timeout=300):
	original_link = resolve_url(item_link(item))
	link_key = article_link_key(original_link)
	duplicate = connection.select(
		columns="id",
		filters={"or": f'(link_key.eq."{link_key}",source_url.eq."{original_link}")', "limit": "1"},
	)
	if duplicate:
		LOGGER.info("Skipping already fetched link: %s", original_link)
		return False
	LOGGER.info("Publisher: %s | Original link: %s", publisher, original_link)

	original_title, article_text, article_image, published_at = extract_article(original_link, item)
	image_url = article_image or image_from_item(item, original_link)
	title, body = rewrite_article(
		article_text,
		base_url,
		model,
		api_key,
		api_timeout,
		original_title,
		max_words=70,
	)
	print(
		f"\nPublisher: {publisher}"
		f"\nFeed URL: {feed_url}"
		f"\nOriginal title: {original_title}"
		f"\nOriginal link: {original_link}"
		f"\nImage link: {image_url or 'None'}"
		f"\nAI-generated title: {title}"
		f"\nAI-generated body: {body}\n",
		flush=True,
	)
	tags = [tag.get("term") for tag in (item.get("tags") or []) if isinstance(tag, dict) and tag.get("term")]
	category = classify_article(title, body, tags=tags)
	inserted = connection.insert({
		"source_url": original_link,
		"link_key": link_key,
		"feed_url": feed_url,
		"publisher_name": publisher,
		"original_title": original_title,
		"title": title,
		"body": body,
		"image_url": image_url,
		"published_at": published_at,
		"category": category,
	})
	return bool(inserted)


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument(
		"--feeds-file",
		default=str(DEFAULT_FEEDS_FILE),
		help="Text file containing one RSS feed URL per line",
	)
	parser.add_argument("--max-results", type=int, default=10, help="Maximum articles per feed")
	parser.add_argument("--database", help="Deprecated; Supabase is used instead")
	parser.add_argument("--feed-timeout", type=float, default=30, help="RSS request timeout in seconds")
	parser.add_argument(
		"--rate-limited-host",
		action="append",
		default=[host.strip() for host in os.getenv("RSS_RATE_LIMITED_HOSTS", "").split(",") if host.strip()],
		metavar="DOMAIN",
		help="Add a domain to the 10-20 second article cooldown (repeatable; telegraph.co.uk is always included; also set RSS_RATE_LIMITED_HOSTS)",
	)
	parser.add_argument(
		"--base-url",
		default=os.getenv("OPENAI_BASE_URL", "http://local.seekgpt.org/v1"),
		help="OpenAI-compatible API base URL",
	)
	parser.add_argument(
		"--model",
		default=os.getenv("OPENAI_MODEL", "gemma4-lite"),
		help="Model name, or set OPENAI_MODEL",
	)
	parser.add_argument(
		"--api-timeout",
		type=float,
		default=300,
		help="API request timeout in seconds",
	)
	args = parser.parse_args(argv)
	if not args.model:
		parser.error("--model or OPENAI_MODEL is required")
	if args.max_results < 1:
		parser.error("--max-results must be positive")
	for value, name in ((args.feed_timeout, "--feed-timeout"), (args.api_timeout, "--api-timeout")):
		if not 0 < value < float("inf"):
			parser.error(f"{name} must be a positive finite number")
	rate_limited_hosts = set(DEFAULT_RATE_LIMITED_HOSTS)
	for domain in args.rate_limited_host:
		domain = domain.lower().rstrip(".")
		if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", domain) or ".." in domain:
			parser.error("--rate-limited-host must be a domain name")
		rate_limited_hosts.add(domain)

	logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
	feed_urls = read_feed_urls(args.feeds_file)
	connection = open_database(args.database)
	attempted_article = False
	try:
		pending = []
		for feed_url in feed_urls:
			try:
				feed = fetch_feed(feed_url, args.feed_timeout)
				publisher = publisher_name(feed, feed_url)
				for item in feed.entries[:args.max_results]:
					try:
						hostname = (urlparse(item.get("link") or "").hostname or "").lower().rstrip(".")
					except (AttributeError, ValueError):
						hostname = ""
					host = max(
						(domain for domain in rate_limited_hosts
						 if hostname == domain or hostname.endswith("." + domain)),
						key=len,
						default=None,
					)
					pending.append((item, feed_url, publisher, host))
			except Exception as error:
				LOGGER.warning("Could not fetch RSS feed %s: %s", feed_url, error)

		ready_at = {}
		while pending:
			if attempted_article:
				time.sleep(random.uniform(3, 5))
			now = time.monotonic()
			ready = [
				index for index, (_, _, _, host) in enumerate(pending)
				if host is None or ready_at.get(host, 0) <= now
			]
			if ready:
				ready_index = min(ready, key=lambda index: pending[index][3] is None)
			else:
				ready_index = min(range(len(pending)), key=lambda index: ready_at[pending[index][3]])
				time.sleep(max(0, ready_at[pending[ready_index][3]] - now))
			item, feed_url, publisher, host = pending.pop(ready_index)
			attempted_article = True
			try:
				process_feed_item(
					item,
					connection,
					feed_url,
					publisher,
					args.base_url,
					args.model,
					os.getenv("OPENAI_API_KEY"),
					args.api_timeout,
				)
			except Exception as error:
				LOGGER.warning("Skipping article %s: %s", item.get("link"), error)
			finally:
				if host is not None:
					ready_at[host] = time.monotonic() + random.uniform(10, 20)
	finally:
		connection.close()


if __name__ == "__main__":
	main()
