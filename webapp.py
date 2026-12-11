"""Serve the Inbrief story-view frontend from SQLite."""

import argparse
import json
import mimetypes
import re
import sqlite3
import unicodedata
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"


def article_slug(title):
	normalized = unicodedata.normalize("NFKD", title or "").encode(
		"ascii", "ignore"
	).decode("ascii").lower()
	slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
	return slug[:160].rstrip("-") or "story"


def serialize_article(row):
	return {
		"id": row["id"],
		"slug": article_slug(row["title"]),
		"direct_url": f"/news/{article_slug(row['title'])}",
		"source_url": row["source_url"],
		"publisher_name": row["publisher_name"],
		"original_title": row["original_title"],
		"title": row["title"],
		"body": row["body"],
		"image_url": (
			row["image_url"]
			if row["image_url"]
			else f"/api/news/{row['id']}/image" if row["image"] else None
		),
		"created_at": row["created_at"],
	}


def article_query(connection):
	columns = {row[1] for row in connection.execute("PRAGMA table_info(articles)")}
	image_expression = "image" if "image" in columns else "NULL"
	image_type_expression = (
		"image_content_type" if "image_content_type" in columns else "NULL"
	)
	return f"""SELECT id, source_url, publisher_name, original_title,
					  title, body, image_url, {image_expression} AS image,
					  {image_type_expression} AS image_content_type,
					  created_at
			   FROM articles"""


def read_articles(database, limit=100, offset=0):
	connection = sqlite3.connect(f"{Path(database).resolve().as_uri()}?mode=ro", uri=True)
	try:
		connection.row_factory = sqlite3.Row
		rows = connection.execute(
			f"""{article_query(connection)}
			   ORDER BY datetime(created_at) DESC, id DESC
			   LIMIT ? OFFSET ?""",
			(limit, offset),
		).fetchall()
	finally:
		connection.close()
	return [serialize_article(row) for row in rows]


def read_article_by_slug(database, slug):
	connection = sqlite3.connect(f"{Path(database).resolve().as_uri()}?mode=ro", uri=True)
	try:
		connection.row_factory = sqlite3.Row
		rows = connection.execute(
			f"{article_query(connection)} ORDER BY datetime(created_at) DESC, id DESC"
		).fetchall()
		row = next((row for row in rows if article_slug(row["title"]) == slug), None)
	finally:
		connection.close()
	return serialize_article(row) if row else None


def read_image(database, article_id):
	connection = sqlite3.connect(f"{Path(database).resolve().as_uri()}?mode=ro", uri=True)
	try:
		columns = {
			row[1] for row in connection.execute("PRAGMA table_info(articles)")
		}
		if "image" not in columns:
			return None
		image_type_expression = (
			"image_content_type" if "image_content_type" in columns else "NULL"
		)
		row = connection.execute(
			f"SELECT image, {image_type_expression} FROM articles WHERE id = ?",
			(article_id,),
		).fetchone()
	finally:
		connection.close()
	if not row or not row[0]:
		return None
	return row[0], row[1] or "application/octet-stream"


def article_document(html_content, article, origin):
	title = article["title"] if article else "Inbrief — Latest news"
	body = re.sub(r"\s+", " ", article["body"]).strip() if article else (
		"Read the latest news in concise stories, with the original publisher source."
	)
	description = body[:157].rstrip() + ("…" if len(body) > 157 else "")
	page_url = urljoin(origin, article["direct_url"] if article else "/")
	image_url = article.get("image_url") if article else None
	image_url = urljoin(origin, image_url) if image_url else urljoin(origin, "/assets/share-image.svg")
	metadata = (
		f'<title>{escape(title)}</title>'
		f'<meta name="description" content="{escape(description, quote=True)}">'
		f'<link rel="canonical" href="{escape(page_url, quote=True)}">'
		f'<meta property="og:type" content="{"article" if article else "website"}">'
		f'<meta property="og:site_name" content="Inbrief">'
		f'<meta property="og:title" content="{escape(title, quote=True)}">'
		f'<meta property="og:description" content="{escape(description, quote=True)}">'
		f'<meta property="og:url" content="{escape(page_url, quote=True)}">'
		f'<meta property="og:image" content="{escape(image_url, quote=True)}">'
		f'<meta name="twitter:card" content="summary_large_image">'
		f'<meta name="twitter:title" content="{escape(title, quote=True)}">'
		f'<meta name="twitter:description" content="{escape(description, quote=True)}">'
		f'<meta name="twitter:image" content="{escape(image_url, quote=True)}">'
	)
	without_social = re.sub(
		r'<title>.*?</title>|'
		r'<meta (?:name|property)="(?:description|twitter:[^"]+|og:[^"]+)".*?>|'
		r'<link rel="canonical".*?>',
		"",
		html_content,
		flags=re.IGNORECASE | re.DOTALL,
	)
	return without_social.replace("</head>", f"{metadata}</head>", 1)


class NewsRequestHandler(BaseHTTPRequestHandler):
	server_version = "Inbrief/1.0"

	def do_GET(self):
		path = urlsplit(self.path).path
		if path == "/api/news":
			self.send_news()
		elif path.startswith("/api/news/slug/"):
			self.send_news_by_slug(path.removeprefix("/api/news/slug/"))
		elif path.startswith("/api/news/") and path.endswith("/image"):
			self.send_image(path)
		elif path == "/":
			self.send_app_document()
		elif path.startswith("/news/") and path.count("/") == 2:
			slug = unquote(path.removeprefix("/news/"))
			article = read_article_by_slug(self.server.database, slug)
			if not article:
				self.send_error(404)
				return
			self.send_app_document(article)
		elif path.startswith("/assets/"):
			self.send_frontend_file(path.removeprefix("/assets/"))
		else:
			self.send_error(404)

	def send_news(self):
		query = urlsplit(self.path).query
		parameters = dict(
			part.split("=", 1) for part in query.split("&") if "=" in part
		)
		try:
			limit = min(max(int(parameters.get("limit", "100")), 1), 100)
			offset = max(int(parameters.get("offset", "0")), 0)
		except ValueError:
			self.send_json({"error": "limit and offset must be integers"}, 400)
			return
		try:
			articles = read_articles(self.server.database, limit, offset)
		except sqlite3.Error as error:
			self.send_json({"error": f"Could not read database: {error}"}, 503)
			return
		self.send_json({"articles": articles})

	def send_news_by_slug(self, slug):
		try:
			article = read_article_by_slug(self.server.database, slug)
		except sqlite3.Error as error:
			self.send_json({"error": f"Could not read database: {error}"}, 503)
			return
		if not article:
			self.send_json({"error": "Article not found"}, 404)
			return
		self.send_json({"article": article})

	def send_image(self, path):
		try:
			article_id = int(path.split("/")[3])
		except (IndexError, ValueError):
			self.send_error(404)
			return
		try:
			image = read_image(self.server.database, article_id)
		except sqlite3.Error:
			self.send_error(503)
			return
		if not image:
			self.send_error(404)
			return
		content, content_type = image
		self.send_response(200)
		self.send_header("Content-Type", content_type)
		self.send_header("Cache-Control", "public, max-age=86400")
		self.send_header("Content-Length", str(len(content)))
		self.end_headers()
		self.wfile.write(content)

	def send_frontend_file(self, relative_path):
		path = (FRONTEND / relative_path).resolve()
		try:
			path.relative_to(FRONTEND.resolve())
		except ValueError:
			self.send_error(404)
			return
		if not path.is_file():
			self.send_error(404)
			return
		content = path.read_bytes()
		content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
		self.send_response(200)
		self.send_header("Content-Type", content_type)
		self.send_header("Cache-Control", "no-cache")
		self.send_header("Content-Length", str(len(content)))
		self.end_headers()
		self.wfile.write(content)

	def send_app_document(self, article=None):
		path = (FRONTEND / "index.html").resolve()
		if not path.is_file():
			self.send_error(404)
			return
		scheme = self.headers.get("X-Forwarded-Proto", "http").split(",", 1)[0].strip()
		origin = f"{scheme}://{self.headers.get('Host', '127.0.0.1')}"
		content = article_document(path.read_text(encoding="utf-8"), article, origin)
		encoded = content.encode("utf-8")
		self.send_response(200)
		self.send_header("Content-Type", "text/html; charset=utf-8")
		self.send_header("Cache-Control", "no-cache")
		self.send_header("Content-Length", str(len(encoded)))
		self.end_headers()
		self.wfile.write(encoded)

	def send_json(self, payload, status=200):
		content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
		self.send_response(status)
		self.send_header("Content-Type", "application/json; charset=utf-8")
		self.send_header("Cache-Control", "no-store")
		self.send_header("Content-Length", str(len(content)))
		self.end_headers()
		self.wfile.write(content)

	def log_message(self, format_string, *args):
		print(f"{self.address_string()} - {format_string % args}")


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--database", default=str(ROOT / "news.db"), help="SQLite database path")
	parser.add_argument("--host", default="127.0.0.1", help="Interface to bind")
	parser.add_argument("--port", type=int, default=8000, help="Port to bind")
	args = parser.parse_args(argv)
	database = Path(args.database).resolve()
	if not database.is_file():
		parser.error(f"database does not exist: {database}")
	server = ThreadingHTTPServer((args.host, args.port), NewsRequestHandler)
	server.database = database
	print(f"Inbrief is available at http://{args.host}:{args.port}", flush=True)
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass
	finally:
		server.server_close()


if __name__ == "__main__":
	main()
