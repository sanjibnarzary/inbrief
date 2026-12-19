"""Background worker that translates Inbrief articles into every supported language."""

import argparse
import logging
import os
import random
import signal
import time

from supabase_db import ARTICLES_TABLE, TRANSLATED_TABLE, SupabaseClient, SupabaseError
from translate import LANGUAGES, translate


LOGGER = logging.getLogger(__name__)


def paginated_rows(database, table, columns, page_size=1000):
    """Read every row from a Supabase table using stable, bounded pages."""
    rows = []
    offset = 0
    while True:
        page = database.select_table(
            table,
            columns=columns,
            order="id.asc" if table == ARTICLES_TABLE else "article_id.asc,language_code.asc",
            limit=page_size,
            offset=offset,
        )
        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    return rows


def find_next_translation(database):
    """Return the oldest article/language pair that is not translated yet."""
    articles = paginated_rows(
        database,
        ARTICLES_TABLE,
        "id,title,body,published_at,created_at",
    )
    translated = paginated_rows(
        database,
        TRANSLATED_TABLE,
        "article_id,language_code",
    )

    completed = {
        (row["article_id"], row["language_code"])
        for row in translated
        if row.get("article_id") is not None and row.get("language_code")
    }

    for article in sorted(
        articles,
        key=lambda row: (row.get("published_at") or row.get("created_at") or ""),
        reverse=True,
    ):
        article_id = article["id"]
        for language_code, language_name in LANGUAGES.items():
            if (article_id, language_code) not in completed:
                return article, language_code, language_name
    return None


def retry_translation(text, language_code, interval, max_attempts=3):
    """Translate once with bounded retries and server-friendly backoff."""
    last_error = None
    for attempt in range(1, max_attempts + 1):
        translated, error = translate(text, target_language=language_code)
        if error is None:
            return translated, None

        last_error = error
        status = error.get("status")
        LOGGER.warning(
            "Translation attempt %s/%s failed for %s (status=%s): %s",
            attempt,
            max_attempts,
            language_code,
            status,
            error.get("detail") or error.get("error"),
        )
        if attempt < max_attempts:
            backoff = 60 if status in {429, 500, 502, 503, 504} else interval
            time.sleep(backoff)
    return None, last_error


def run(database, interval=5.0, poll_interval=5.0, once=False):
    """Continuously translate missing article/language pairs as soon as they appear."""
    interval = max(float(interval), 5.0)
    poll_interval = max(float(poll_interval), 1.0)
    stopping = False

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    while not stopping:
        try:
            work = find_next_translation(database)
            if work is None:
                LOGGER.info("No untranslated article/language pairs found")
                if once:
                    return
                time.sleep(poll_interval)
                continue

            article, language_code, language_name = work
            LOGGER.info(
                "Translating article %s to %s (%s)",
                article["id"],
                language_name,
                language_code,
            )

            title, error = retry_translation(article.get("title") or "", language_code, interval)
            if error:
                LOGGER.error("Could not translate title for article %s", article["id"])
                time.sleep(60)
                if once:
                    return
                continue

            time.sleep(interval)

            body, error = retry_translation(article.get("body") or "", language_code, interval)
            if error:
                LOGGER.error("Could not translate body for article %s", article["id"])
                time.sleep(60)
                if once:
                    return
                continue

            database.upsert_table(
                TRANSLATED_TABLE,
                {
                    "article_id": article["id"],
                    "language_code": language_code,
                    "language_name": language_name,
                    "source_language": "en",
                    "title": title,
                    "body": body,
                },
                on_conflict="article_id,language_code",
            )
            LOGGER.info("Saved article %s translation for %s", article["id"], language_name)

            if once:
                return

            time.sleep(interval)
        except (SupabaseError, OSError) as error:
            LOGGER.error("Translation worker error: %s", error)
            is_connection_error = isinstance(error, SupabaseError) and "Connection error:" in str(error)
            if is_connection_error:
                retry_delay = random.randint(60, 120)
            else:
                retry_delay = max(interval, 30.0)
            LOGGER.info("Retrying translation worker in %s seconds", retry_delay)
            time.sleep(retry_delay)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Translate one missing pair and exit")
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.getenv("TRANSLATION_INTERVAL_SECONDS", "5")),
        help="Minimum seconds between API calls (minimum: 5)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=float(os.getenv("TRANSLATION_POLL_INTERVAL_SECONDS", "5")),
        help="Seconds between checks for newly published articles (minimum: 1)",
    )
    args = parser.parse_args(argv)

    interval = max(args.interval, 5.0)
    poll_interval = max(args.poll_interval, 1.0)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    database = SupabaseClient()
    LOGGER.info(
        "Starting translation worker; api_interval=%ss poll_interval=%ss",
        interval,
        poll_interval,
    )
    run(
        database,
        interval=interval,
        poll_interval=poll_interval,
        once=args.once,
    )


if __name__ == "__main__":
    main()
