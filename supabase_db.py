"""Supabase REST access for Inbrief data."""

import os

import requests

import network_config


ARTICLES_TABLE = "inbrief_articles"
TRANSLATED_TABLE = "inbrief_translated"


class SupabaseError(RuntimeError):
    pass


class SupabaseClient:
    def __init__(self, url=None, publishable_key=None, secret_key=None, timeout=30):
        self.memory = url == "memory://"
        self._memory_rows = []
        self._memory_tables = {}
        if self.memory:
            self.url = "memory://"
            self.publishable_key = publishable_key or "memory"
            self.secret_key = secret_key or "memory"
            self.timeout = timeout
            return
        self.url = (url or os.getenv("SUPABASE_URL", "https://supabase.narzary.com")).rstrip("/")
        self.publishable_key = publishable_key or os.getenv("SUPABASE_PUBLISHABLE_KEY")
        self.secret_key = secret_key or os.getenv("SUPABASE_SECRET_KEY")
        self.timeout = timeout

        if not self.url:
            raise SupabaseError("SUPABASE_URL is required")
        if not self.publishable_key and not self.secret_key:
            raise SupabaseError("SUPABASE_PUBLISHABLE_KEY or SUPABASE_SECRET_KEY is required")

    def _headers(self, write=False):
        key = self.secret_key if write and self.secret_key else self.publishable_key
        if not key:
            key = self.secret_key
        headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "Connection": "close",
        }
        return headers

    def _response(self, response):
        try:
            response.raise_for_status()
        except requests.RequestException as error:
            detail = ""
            try:
                detail = response.text.strip()
            except Exception:
                pass
            raise SupabaseError(detail or str(error)) from error
        if not response.content:
            return []
        return response.json()

    def select(self, columns="*", filters=None, order=None, limit=None, offset=None):
        if self.memory:
            rows = [dict(row) for row in self._memory_rows]
            if filters:
                for key, value in filters.items():
                    if key in {"limit", "offset", "select", "order"}:
                        continue
                    if key == "or":
                        matches = []
                        for expression in str(value).strip("()").split(","):
                            field, operator_value = expression.split(".", 1)
                            if operator_value.startswith("eq."):
                                expected = operator_value[3:].strip('"')
                                matches.extend(row for row in rows if str(row.get(field)) == expected)
                        rows = matches
                        continue
                    prefix = "eq."
                    if isinstance(value, str) and value.startswith(prefix):
                        expected = value[len(prefix):]
                        rows = [row for row in rows if str(row.get(key)) == expected]
            if not limit:
                limit = filters.get("limit") if filters else None
            start = int(offset or 0)
            if limit is not None:
                return rows[start:start + int(limit)]
            return rows[start:]
        params = {"select": columns}
        params.update(filters or {})
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)
        if offset:
            params["offset"] = str(offset)
        try:
            response = requests.get(
                f"{self.url}/rest/v1/{ARTICLES_TABLE}",
                headers=self._headers(),
                params=params,
                timeout=self.timeout,
            )
        except (requests.RequestException, OSError) as error:
            raise SupabaseError(f"Connection error: {error}") from error
        return self._response(response)

    def insert(self, row):
        if self.memory:
            existing = next((item for item in self._memory_rows if item.get("source_url") == row.get("source_url")), None)
            if existing:
                existing.update(row)
                return [dict(existing)]
            stored = dict(row)
            stored["id"] = max((item["id"] for item in self._memory_rows if "id" in item), default=0) + 1
            stored.setdefault("created_at", "2026-12-13T00:00:00Z")
            self._memory_rows.append(stored)
            return [dict(stored)]
        headers = self._headers(write=True)
        headers["Prefer"] = "resolution=merge-duplicates,return=representation"
        try:
            response = requests.post(
                f"{self.url}/rest/v1/{ARTICLES_TABLE}",
                headers=headers,
                json=row,
                timeout=self.timeout,
            )
        except (requests.RequestException, OSError) as error:
            raise SupabaseError(f"Connection error: {error}") from error
        return self._response(response)

    def select_table(self, table, columns="*", filters=None, order=None, limit=None, offset=None):
        """Select rows from an arbitrary table, including translated article records."""
        if self.memory:
            rows = [dict(row) for row in self._memory_tables.get(table, [])]
            if table == ARTICLES_TABLE and not rows:
                rows = [dict(row) for row in self._memory_rows]
            for key, value in (filters or {}).items():
                if key in {"limit", "offset", "select", "order"}:
                    continue
                if isinstance(value, str) and value.startswith("eq."):
                    expected = value[3:].strip('"')
                    rows = [row for row in rows if str(row.get(key)) == expected]
            start = int(offset or 0)
            return rows[start:start + int(limit)] if limit is not None else rows[start:] if offset else rows

        params = {"select": columns}
        params.update(filters or {})
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)
        if offset:
            params["offset"] = str(offset)
        try:
            response = requests.get(
                f"{self.url}/rest/v1/{table}",
                headers=self._headers(),
                params=params,
                timeout=self.timeout,
            )
        except (requests.RequestException, OSError) as error:
            raise SupabaseError(f"Connection error: {error}") from error
        return self._response(response)

    def upsert_table(self, table, row, on_conflict="id"):
        """Insert or merge a row in an arbitrary table."""
        if self.memory:
            rows = self._memory_tables.setdefault(table, [])
            key = None
            if on_conflict == "article_id,language_code":
                key = (row.get("article_id"), row.get("language_code"))
                existing = next((item for item in rows if (item.get("article_id"), item.get("language_code")) == key), None)
            else:
                existing = next((item for item in rows if item.get(on_conflict) == row.get(on_conflict)), None)
            if existing:
                existing.update(row)
                return [dict(existing)]
            stored = dict(row)
            stored.setdefault("id", max((item.get("id", 0) for item in rows), default=0) + 1)
            rows.append(stored)
            return [dict(stored)]

        headers = self._headers(write=True)
        headers["Prefer"] = "resolution=merge-duplicates,return=representation"
        try:
            response = requests.post(
                f"{self.url}/rest/v1/{table}",
                headers=self._headers(write=True),
                params={"on_conflict": on_conflict},
                json=row,
                timeout=self.timeout,
            )
        except (requests.RequestException, OSError) as error:
            raise SupabaseError(f"Connection error: {error}") from error
        return self._response(response)

    def close(self):
        pass
