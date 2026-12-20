# Inbrief news fetcher

Fetch recent Google News stories, resolve and print their original publisher URLs, extract the publisher's title and article, and save an LLM-generated title and rewrite of at least 60 words to Supabase. The article's lead-image URL is stored in the `inbrief_articles` table. Articles are deduplicated by their decoded source URL.

The RSS fetcher reads `rssfeeds.txt` and preserves each article's feed URL, publisher name, original title, original link, and image link. Its AI-rewritten body is constrained to 60-70 words.

## Setup

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

By default, the script uses `http://local.seekgpt.org/v1` with model `gemma4-lite` and no API key. Set `OPENAI_BASE_URL` and `OPENAI_MODEL`, or pass `--base-url` and `--model`, to use another provider. If that provider requires authentication, set `OPENAI_API_KEY`; do not commit credentials. The provider must support `POST /chat/completions`. API requests time out after 300 seconds by default; use `--api-timeout` to change this for slower models.
Copy `.env.example` to `.env` and configure `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, and `SUPABASE_SECRET_KEY`. Apply `supabase_schema.sql` to create the `public.inbrief_articles` table and public read policy. The secret key is used only by server-side fetchers; the publishable key is used for web reads.
## Run

```sh
python newsfetcher.py --country IN --language en --period 3h --topic TECHNOLOGY --topic BUSINESS
python newsfetcher.py --country US --query "artificial intelligence" --max-results 5
python rssnewsfetcher.py --feeds-file rssfeeds.txt --max-results 10
python webapp.py
```

Use `--topic` and `--query` multiple times, including together. With neither, the default is top news. Other categories are WORLD, NATION, BUSINESS, TECHNOLOGY, ENTERTAINMENT, SPORTS, SCIENCE, and HEALTH. Use `--help` for all options.

The `public.inbrief_articles` table contains `source_url`, `link_key`, `feed_url`, `publisher_name`, `original_title`, `title`, `body`, `image_url`, `published_at`, `category`, and `created_at`. `published_at` preserves the publisher or feed publication timestamp. `category` is assigned from one of the 30 supported relevance tags. The model should return only the title and body as JSON, with at least 60 whitespace-separated words in the body; the RSS fetcher enforces an upper limit of 70 words. Invalid responses are retried up to three times and then skipped. Missing images do not prevent storage. Fetching and extraction can fail for paywalled or inaccessible articles, which are skipped. Article text is sent to the configured model provider; use it in accordance with publisher rights and provider terms.

Run the local tests with `python -m unittest -v test_newsfetcher test_rssnewsfetcher test_webapp`.

## Story view

Run `python webapp.py` after fetching stories, then open `http://127.0.0.1:8000`. The homepage displays each news image and title in a responsive archive grouped by year, month, and day, with the newest content first. Clicking a card opens its direct `/news/title-slug` story. Story pages support vertical scrolling, touch swiping, wheel scrolling, navigation buttons, and the arrow/Page Up/Page Down keys. The bottom action row provides the publisher link, direct-link copy, and a Share button that sends or downloads a generated 1080×1350 branded story card. Every direct article URL server-renders its title, description, canonical URL, share-card image, Open Graph tags, and Twitter card tags for link previews. Use `--host` and `--port` when needed.

## Docker

Build the Ubuntu 26.04 image and start the web app plus RSS scheduler with one command:

```sh
docker compose up --build -d
```

Open `http://localhost:8000`. The Compose setup reads Supabase configuration from `.env`; it does not mount a local SQLite database. The scheduler runs `rssnewsfetcher.py` at 00:00 (12 AM), 06:00 (6 AM), 12:00 (12 PM), and 18:00 (6 PM) every day in the `Asia/Kolkata` timezone.

Set environment variables before starting Compose when needed:

```sh
TZ=Asia/Kolkata
INBRIEF_PORT=8000
OPENAI_BASE_URL=http://local.seekgpt.org/v1
OPENAI_MODEL=gemma4-lite
OPENAI_API_KEY=
RUN_FETCHER_ON_START=false
```

`RUN_FETCHER_ON_START=true` performs an immediate fetch before waiting for the next scheduled time. Override `SCHEDULE_HOURS` to change the four-times-daily local schedule (default `0,6,12,18`). Stop everything with `docker compose down`.

## Background translations

Apply `supabase_schema.sql` to create `public.inbrief_translated`. The dedicated `translation-worker` service compares `inbrief_articles` with `inbrief_translated` and translates only missing article/language pairs. It translates the title and body separately using [translate.py](/Users/sn/projects/narzary-apps/web-apps/inbrief/translate.py), waits at least five seconds between Bhashini API calls, and uses longer backoff for HTTP 429/5xx responses. Set `TRANSLATION_INTERVAL_SECONDS` to a value greater than or equal to 5 to control API-call spacing. Set `TRANSLATION_POLL_INTERVAL_SECONDS` to control how often the worker checks for newly published articles; the default is 5 seconds, so articles added at 00:00, 06:00, 12:00, or 18:00 are detected immediately after publication.

Run RSS/news services in [docker-compose.yml](/Users/sn/projects/narzary-apps/web-apps/inbrief/docker-compose.yml). Run the translation worker and Squid proxy in the separate [docker-compose.translate.yml](/Users/sn/projects/narzary-apps/web-apps/inbrief/docker-compose.translate.yml):

```sh
docker compose up -d
docker compose -f docker-compose.translate.yml up -d --build
```

Squid is available to the translation worker as `http://bhashini-squid:3128` and exposed locally on `127.0.0.1:8080`. Override `BHASHINI_HTTP_PROXIES` only when using an authorized external proxy pool.

The translation container disables IPv6 through Docker sysctls and forces Python/urllib3 DNS resolution to IPv4. It also uses [openssl-inbrief.cnf](/Users/sn/projects/narzary-apps/web-apps/inbrief/openssl-inbrief.cnf), which restricts TLS groups to classical X25519/P-256/P-384/P-521 curves and enables `IgnoreUnexpectedEOF`.

Each request rotates an internally consistent browser profile and browser-like headers. The request timeout defaults to 60 seconds and can be changed with `BHASHINI_REQUEST_TIMEOUT_SECONDS` (minimum 30 seconds).  To distribute requests across authorized proxy endpoints, set `BHASHINI_HTTP_PROXIES` to an authorized proxy URL. Do not configure proxies unless their provider authorizes the traffic.

Run locally with:

```sh
python translate_worker.py
```

Run one missing pair for validation with:

```sh
python translate_worker.py --once
```
