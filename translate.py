import argparse
import os
import random

import requests

import network_config


URL = os.getenv(
    "BHASHINI_INFERENCE_URL",
    "https://anuvaad.bhashini.gov.in/v1/pipeline",
)
SERVICE_ID = "ai4bharat/indictrans-v2-all-gpu--t4"

LANGUAGES = {
    "as": "Assamese",
    "bn": "Bengali",
    "brx": "Bodo",
    "doi": "Dogri",
    "gu": "Gujarati",
    "hi": "Hindi",
    "kn": "Kannada",
    "ks": "Kashmiri",
    "gom": "Konkani",
    "mai": "Maithili",
    "ml": "Malayalam",
    "mni": "Manipuri",
    "mr": "Marathi",
    "ne": "Nepali",
    "or": "Odia",
    "pa": "Punjabi",
    "sa": "Sanskrit",
    "sat": "Santali",
    "sd": "Sindhi",
    "ta": "Tamil",
    "te": "Telugu",
    "ur": "Urdu",
}

BROWSER_PROFILES = (
    {
        "sec-ch-ua": '"Not;A=Brand";v="8", "Chromium";v="150", "Google Chrome";v="150"',
        "sec-ch-ua-mobile": "?1",
        "sec-ch-ua-platform": '"Android"',
        "user-agent": "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Mobile Safari/537.36",
    },
    {
        "sec-ch-ua": '"Not_A Brand";v="99", "Chromium";v="150", "Google Chrome";v="150"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
    },
    {
        "sec-ch-ua": '"Not_A Brand";v="99", "Chromium";v="150", "Google Chrome";v="150"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
        "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
    },
)


def random_browser_headers():
    """Return one internally consistent browser profile for a Bhashini request."""
    profile = random.choice(BROWSER_PROFILES)
    return {
        "Priority": "u=1, i",
        "Referer": "https://anuvaad.bhashini.gov.in/text-to-text-translation",
        "sec-ch-ua": profile["sec-ch-ua"],
        "sec-ch-ua-mobile": profile["sec-ch-ua-mobile"],
        "sec-ch-ua-platform": profile["sec-ch-ua-platform"],
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "User-Agent": profile["user-agent"],
    }


def configured_proxy():
    """Randomly choose an authorized proxy URL configured by the operator."""
    configured = os.getenv("BHASHINI_HTTP_PROXIES") or os.getenv("BHASHINI_PROXIES") or ""
    proxies = [item.strip() for item in configured.split(",") if item.strip()]
    return random.choice(proxies) if proxies else None


def make_bhashini_request(url, headers, data, timeout=60):
    """Make a POST request with rotated browser headers and an authorized proxy."""
    try:
        request_headers = random_browser_headers()
        request_headers.update(headers)
        proxy = configured_proxy()
        kwargs = {
            "headers": request_headers,
            "json": data,
            "timeout": timeout,
        }

        if proxy:
            try:
                proxy_response = requests.post(
                    url,
                    proxies={"http": proxy, "https": proxy},
                    **kwargs,
                )
                proxy_response.raise_for_status()
                return proxy_response.json()
            except (requests.exceptions.RequestException, OSError):
                pass

        try:
            response = requests.post(
                url,
                proxies={"http": None, "https": None},
                **kwargs,
            )
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.RequestException, OSError) as exc:
            raise exc
    except (requests.exceptions.RequestException, OSError) as exc:
        response = getattr(exc, "response", None)
        if response is not None:
            status = response.status_code
        elif isinstance(exc, requests.exceptions.Timeout):
            status = 504
        else:
            status = 502
        detail = response.text.strip()[:500] if response is not None else str(exc)
        return {"error": str(exc), "status": status, "detail": detail}


def translate(text, target_language="hi", source_language="en"):
    """Translate text with Bhashini and return the target text or an error object."""
    api_key = os.getenv("BHASHINI_INFERENCE_API_KEY")
    headers = {"Content-Type": "application/json", "Connection": "close"}
    if api_key:
        headers["Authorization"] = api_key

    data = {
        "pipelineTasks": [
            {
                "taskType": "translation",
                "config": {
                    "language": {
                        "sourceLanguage": source_language,
                        "targetLanguage": target_language,
                    },
                    "serviceId": SERVICE_ID,
                },
            }
        ],
        "inputData": {"input": [{"source": text}], "audio": []},
    }

    try:
        timeout = float(os.getenv("BHASHINI_REQUEST_TIMEOUT_SECONDS", "60"))
    except (TypeError, ValueError):
        timeout = 60.0
    timeout = max(timeout, 30.0)

    result = make_bhashini_request(URL, headers, data, timeout=timeout)
    if "error" in result:
        return None, result

    try:
        target = result["pipelineResponse"][0]["output"][0]["target"]
    except (KeyError, IndexError, TypeError):
        return None, {"error": "Unexpected API response", "detail": str(result)[:500]}
    return target, None


def main():
    parser = argparse.ArgumentParser(description="Test English-to-Indic translation using BHASHINI")
    parser.add_argument("--text", default="Testing with a text", help="Text to translate")
    parser.add_argument("--language", action="append", help="Target ISO code; repeat for multiple languages")
    parser.add_argument("--all", action="store_true", help="Test all 22 scheduled Indian languages")
    args = parser.parse_args()

    targets = list(LANGUAGES) if args.all else args.language or ["hi"]

    if "dhruva-api.bhashini.gov.in" in URL and not os.getenv("BHASHINI_INFERENCE_API_KEY"):
        print("Missing BHASHINI_INFERENCE_API_KEY; the Dhruva endpoint requires an inference key.")

    failures = 0
    for code in targets:
        name = LANGUAGES.get(code, code)
        translated, error = translate(args.text, code)
        if error:
            failures += 1
            print(f"FAIL {code:4s} {name:12s} status={error.get('status')} error={error.get('error')}")
        else:
            print(f"PASS {code:4s} {name:12s} {translated}")

    if failures:
        raise SystemExit(1)

if __name__ == "__main__":
    main()