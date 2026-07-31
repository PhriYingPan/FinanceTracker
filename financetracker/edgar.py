"""Client for the SEC EDGAR public data APIs.

No API key required. The SEC asks that every request declare a contact address
in the User-Agent header and that clients stay under 10 requests/second.
Set SEC_USER_AGENT to your own "Name email@example.com" before heavy use.
"""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FILING_INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/"

DEFAULT_USER_AGENT = "FinanceTracker/0.1 (set SEC_USER_AGENT to your contact email)"
CACHE_TTL_SECONDS = 24 * 60 * 60
_MIN_REQUEST_INTERVAL = 0.15  # stay well under the SEC's 10 req/s ceiling

_last_request_at = 0.0


class EdgarError(RuntimeError):
    """Raised when EDGAR cannot satisfy a request."""


def user_agent() -> str:
    return os.environ.get("SEC_USER_AGENT") or DEFAULT_USER_AGENT


def cache_dir() -> Path:
    override = os.environ.get("FINANCETRACKER_CACHE")
    path = Path(override) if override else Path.home() / ".cache" / "financetracker"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_path(key: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in key)
    return cache_dir() / f"{safe}.json"


def _ssl_context() -> ssl.SSLContext:
    """A verifying TLS context that still works on stock python.org macOS builds.

    Those installs ship no OpenSSL CA bundle until "Install Certificates.command"
    has been run, so fall back to certifi's bundle when one is missing. Never
    falls back to unverified TLS.
    """
    context = ssl.create_default_context()
    paths = ssl.get_default_verify_paths()
    has_system_bundle = (paths.cafile and os.path.exists(paths.cafile)) or (
        paths.capath and os.path.isdir(paths.capath)
    )
    if not has_system_bundle:
        try:
            import certifi

            context.load_verify_locations(cafile=certifi.where())
        except ImportError:
            raise EdgarError(
                "No TLS certificate bundle found. Run "
                '"/Applications/Python 3.x/Install Certificates.command" '
                "or install certifi."
            ) from None
    return context


def _throttle() -> None:
    global _last_request_at
    elapsed = time.monotonic() - _last_request_at
    if elapsed < _MIN_REQUEST_INTERVAL:
        time.sleep(_MIN_REQUEST_INTERVAL - elapsed)
    _last_request_at = time.monotonic()


def fetch_json(url: str, cache_key: str, *, refresh: bool = False) -> dict:
    """GET a JSON document, memoised on disk for CACHE_TTL_SECONDS."""
    path = _cache_path(cache_key)
    if not refresh and path.exists():
        if time.time() - path.stat().st_mtime < CACHE_TTL_SECONDS:
            try:
                return json.loads(path.read_text())
            except json.JSONDecodeError:
                pass  # corrupt cache entry, fall through and refetch

    _throttle()
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent(),
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urllib.request.urlopen(
            request, timeout=30, context=_ssl_context()
        ) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise EdgarError(f"EDGAR has no document at {url}") from exc
        if exc.code == 403:
            raise EdgarError(
                "EDGAR rejected the request (403). Set SEC_USER_AGENT to "
                '"Your Name your.email@example.com" and retry.'
            ) from exc
        raise EdgarError(f"EDGAR returned HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise EdgarError(f"Could not reach EDGAR: {exc.reason}") from exc

    path.write_text(payload)
    return json.loads(payload)


def ticker_map(*, refresh: bool = False) -> dict[str, dict]:
    """Map upper-case ticker -> {cik, ticker, title}."""
    raw = fetch_json(TICKER_MAP_URL, "company_tickers", refresh=refresh)
    out: dict[str, dict] = {}
    for entry in raw.values():
        symbol = entry["ticker"].upper()
        out[symbol] = {
            "cik": f"{int(entry['cik_str']):010d}",
            "ticker": symbol,
            "title": entry["title"],
        }
    return out


def resolve_ticker(ticker: str, *, refresh: bool = False) -> dict:
    """Look up a ticker, raising a helpful error with near-misses if unknown."""
    symbol = ticker.strip().upper()
    mapping = ticker_map(refresh=refresh)
    if symbol in mapping:
        return mapping[symbol]

    close = sorted(t for t in mapping if t.startswith(symbol[:2]))[:8]
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    raise EdgarError(f"'{ticker}' is not a ticker EDGAR knows about.{hint}")


def company_facts(cik: str, *, refresh: bool = False) -> dict:
    """Every XBRL fact the company has ever filed, keyed by taxonomy and tag."""
    return fetch_json(
        COMPANY_FACTS_URL.format(cik=cik), f"facts_{cik}", refresh=refresh
    )


def submissions(cik: str, *, refresh: bool = False) -> dict:
    """Company metadata plus the most recent ~1000 filings."""
    return fetch_json(
        SUBMISSIONS_URL.format(cik=cik), f"subs_{cik}", refresh=refresh
    )


def recent_filings(cik: str, *, forms: list[str] | None = None, limit: int = 20,
                   refresh: bool = False) -> list[dict]:
    """Recent filings, newest first, optionally filtered to specific form types."""
    data = submissions(cik, refresh=refresh)
    recent = data.get("filings", {}).get("recent", {})
    wanted = {f.upper() for f in forms} if forms else None

    out = []
    for i, form in enumerate(recent.get("form", [])):
        if wanted and form.upper() not in wanted:
            continue
        accn = recent["accessionNumber"][i]
        out.append(
            {
                "form": form,
                "filed": recent["filingDate"][i],
                "period": recent.get("reportDate", [""] * (i + 1))[i],
                "accession": accn,
                "description": recent.get("primaryDocDescription", [""] * (i + 1))[i],
                "url": FILING_INDEX_URL.format(
                    cik_int=int(cik), accn_nodash=accn.replace("-", "")
                ),
            }
        )
        if len(out) >= limit:
            break
    return out
