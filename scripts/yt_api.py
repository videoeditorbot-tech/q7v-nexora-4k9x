"""Client for the official YouTube APIs, with paging, backoff and a request budget.

Uses its own token (YT_ANALYTICS_TOKEN_JSON) so the upload login is never touched.
Errors never include tokens: this repository's Actions logs are public.
"""
import json
import os
import random
import time

import requests

DATA = "https://www.googleapis.com/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
REPORTING = "https://youtubereporting.googleapis.com/v1"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
RETRY_STATUS = (429, 500, 502, 503, 504)
TRIES = 5


class AuthError(RuntimeError):
    """The login is missing, expired or lacks a permission: nothing else will work."""


class APIError(RuntimeError):
    def __init__(self, status: int, reason: str, message: str = ""):
        super().__init__(f"YouTube API {status} {reason}: {message[:200]}")
        self.status, self.reason = status, reason


class BudgetExceeded(RuntimeError):
    pass


class Client:
    def __init__(self, token_json: str = "", session=None, budget: int = 150, sleep=time.sleep):
        token_json = token_json or os.environ.get("YT_ANALYTICS_TOKEN_JSON", "").strip()
        if not token_json:
            raise AuthError("YT_ANALYTICS_TOKEN_JSON is not set")
        try:
            self.creds = json.loads(token_json)
            missing = [k for k in ("client_id", "client_secret", "refresh_token") if not self.creds.get(k)]
        except (ValueError, AttributeError):
            missing = ["valid JSON"]
        if missing:
            raise AuthError(f"YT_ANALYTICS_TOKEN_JSON is missing: {', '.join(missing)}")
        self.session, self.sleep = session or requests.Session(), sleep
        self.budget, self.used, self.token = budget, 0, ""

    def refresh(self) -> None:
        r = self.session.post(TOKEN_URI, data={
            "client_id": self.creds["client_id"], "client_secret": self.creds["client_secret"],
            "refresh_token": self.creds["refresh_token"], "grant_type": "refresh_token"}, timeout=30)
        if r.status_code != 200:
            try:
                why = r.json().get("error", "")
            except ValueError:
                why = ""
            if r.status_code < 500:
                raise AuthError(f"Google refused the login ({why or r.status_code}). Make a new analytics token.")
            raise APIError(r.status_code, "token_refresh")
        self.token = r.json()["access_token"]

    def request(self, method: str, url: str, params=None, body=None, raw: bool = False):
        if not self.token:
            self.refresh()
        refreshed, attempt = False, 0
        while True:
            if self.used >= self.budget:
                raise BudgetExceeded(f"request budget of {self.budget} used up, the next run continues")
            self.used += 1
            attempt += 1
            try:
                r = self.session.request(method, url, params=params, json=body, timeout=60,
                                         headers={"Authorization": f"Bearer {self.token}"})
            except requests.RequestException as exc:
                if method != "GET" or attempt >= TRIES:
                    raise APIError(0, "network", type(exc).__name__) from exc
                self.sleep(2 ** attempt + random.random())
                continue
            if r.status_code < 300:
                return r.content if raw else r.json()
            reason, message = "", ""
            try:
                error = r.json()["error"]
                message = error.get("message", "")
                reason = (error.get("errors") or [{}])[0].get("reason", "") or error.get("status", "")
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
            if r.status_code == 401 and not refreshed:
                refreshed = True
                self.refresh()
                continue
            limited = reason in ("rateLimitExceeded", "userRateLimitExceeded") or r.status_code == 429
            # a write that failed on the server may still have happened: only reads are repeated
            if (limited or (method == "GET" and r.status_code in RETRY_STATUS)) and attempt < TRIES:
                wait = r.headers.get("Retry-After", "")
                self.sleep(min(60, float(wait)) if wait.isdigit() else 2 ** attempt + random.random())
                continue
            if r.status_code == 401 or reason in ("insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"):
                raise AuthError("the analytics token lacks a permission, authorize it again")
            raise APIError(r.status_code, reason, message)

    def pages(self, url: str, params: dict, key: str):
        """Follow nextPageToken."""
        token = None
        while True:
            page = self.request("GET", url, {**params, **({"pageToken": token} if token else {})})
            yield from page.get(key, [])
            token = page.get("nextPageToken")
            if not token:
                return

    def report(self, **params) -> list:
        """One Analytics query as a list of dictionaries. An empty list means no data."""
        data = self.request("GET", ANALYTICS, {"ids": "channel==MINE", **params})
        names = [h["name"] for h in data.get("columnHeaders", [])]
        return [dict(zip(names, row)) for row in data.get("rows") or []]
