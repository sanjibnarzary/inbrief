import argparse
import os

import requests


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

def make_bhashini_request(url, headers, data, timeout=30):
    """Make a POST request to the Bhashini inference API."""
    try:
        response = requests.post(url, headers=headers, json=data, timeout=timeout)
        response.raise_for_status()
        return response.json()
    except (requests.exceptions.RequestException, OSError) as exc:
        response = getattr(exc, "response", None)
        status = response.status_code if response is not None else 502
        detail = response.text.strip()[:500] if response is not None else str(exc)
        return {"error": str(exc), "status": status, "detail": detail}


def translate(text, target_language="hi", source_language="en"):
    """Translate text with Bhashini and return the target text or an error object."""
    api_key = os.getenv("BHASHINI_INFERENCE_API_KEY")
    headers = {"Content-Type": "application/json"}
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

    result = make_bhashini_request(URL, headers, data)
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