"""Run the RSS news fetcher at configured local times."""

import argparse
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent


def parse_hours(value):
	hours = sorted({int(hour.strip()) for hour in value.split(",") if hour.strip()})
	if not hours or any(hour < 0 or hour > 23 for hour in hours):
		raise ValueError("schedule hours must be comma-separated values from 0 to 23")
	return hours


def next_run(now, hours):
	for day_offset in (0, 1):
		date = now.date() + timedelta(days=day_offset)
		for hour in hours:
			candidate = datetime.combine(
				date,
				datetime.min.time().replace(hour=hour),
				tzinfo=now.tzinfo,
			)
			if candidate > now:
				return candidate
	raise RuntimeError("Could not determine next fetch time")


def fetch_news(database, feeds_file):
	command = [
		sys.executable,
		str(ROOT / "rssnewsfetcher.py"),
		"--database",
		str(database),
		"--feeds-file",
		str(feeds_file),
	]
	LOGGER.info("Starting RSS fetch: %s", " ".join(command))
	result = subprocess.run(command, cwd=ROOT, check=False)
	if result.returncode:
		LOGGER.error("RSS fetcher exited with status %s", result.returncode)
		return False
	LOGGER.info("RSS fetch completed successfully")
	return True


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument(
		"--timezone",
		default=os.getenv("TZ", "Asia/Kolkata"),
		help="IANA timezone used for schedule times",
	)
	parser.add_argument(
		"--hours",
		default=os.getenv("SCHEDULE_HOURS", "8,18"),
		help="Comma-separated local hours, e.g. 8,18",
	)
	parser.add_argument("--database", default="/data/news.db")
	parser.add_argument("--feeds-file", default=str(ROOT / "rssfeeds.txt"))
	parser.add_argument(
		"--run-on-start",
		action="store_true",
		default=os.getenv("RUN_FETCHER_ON_START", "").lower() in {"1", "true", "yes"},
	)
	args = parser.parse_args(argv)
	try:
		timezone = ZoneInfo(args.timezone)
		hours = parse_hours(args.hours)
	except (ValueError, KeyError) as error:
		parser.error(str(error))

	logging.basicConfig(
		level=logging.INFO,
		format="%(asctime)s %(levelname)s: %(message)s",
	)
	if args.run_on_start:
		fetch_news(args.database, args.feeds_file)
	while True:
		now = datetime.now(timezone)
		run_at = next_run(now, hours)
		LOGGER.info(
			"Next RSS fetch at %s (%s)",
			run_at.strftime("%Y-%m-%d %H:%M:%S %Z"),
			args.timezone,
		)
		time.sleep(max((run_at - now).total_seconds(), 0))
		fetch_news(args.database, args.feeds_file)


if __name__ == "__main__":
	main()
