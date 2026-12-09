# Inbrief news fetcher

Fetch recent Google News stories, resolve and print their original publisher URLs, extract the publisher's title and article, and save an LLM-generated title and rewrite of at least 60 words to SQLite. The article's lead-image URL is stored when available. Articles are deduplicated by their decoded source URL.

## Setup

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

By default, the script uses `http://local.seekgpt.org/v1` with model `gemma4-lite` and no API key. Set `OPENAI_BASE_URL` and `OPENAI_MODEL`, or pass `--base-url` and `--model`, to use another provider. If that provider requires authentication, set `OPENAI_API_KEY`; do not commit credentials. The provider must support `POST /chat/completions`. API requests time out after 300 seconds by default; use `--api-timeout` to change this for slower models.

## Run

```sh
python newsfetcher.py --country IN --language en --period 3h --topic TECHNOLOGY --topic BUSINESS
python newsfetcher.py --country US --query "artificial intelligence" --max-results 5
```

Use `--topic` and `--query` multiple times, including together. With neither, the default is top news. Other categories are WORLD, NATION, BUSINESS, TECHNOLOGY, ENTERTAINMENT, SPORTS, SCIENCE, and HEALTH. Use `--database` to change the default `news.db` path and `--help` for all options.

The `articles` table contains `source_url`, `title`, `body`, and nullable `image_url`. Existing databases are updated automatically; previous image BLOBs remain in their original columns, and their image URLs cannot be recovered from those BLOBs. The model should return only the title and body as JSON, with at least 60 whitespace-separated words in the body. Responses missing the required fields, containing extra fields, or falling below the minimum length are retried up to three times and then skipped. Missing images do not prevent storage. Fetching and extraction can fail for paywalled or inaccessible articles, which are skipped. Article text is sent to the configured model provider; use it in accordance with publisher rights and provider terms.

Run the local tests with `python -m unittest -v test_newsfetcher`.