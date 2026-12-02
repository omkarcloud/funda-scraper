"""Configuration for the Funda Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT          port the API listens on (default 8000)
    FUNDA_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                  (default: none. No proxy needed: funda answers your own connection)
    CACHE         0 fetches anew on every call (default 1: an answer is kept in memory for
                  a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

FUNDA_PROXY = os.environ.get("FUNDA_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
FUNDA_EXIT = FUNDA_PROXY      # the exit every session leaves through: your proxy, or direct
FUNDA_QUERY_VERSION = '20260227'
FUNDA_RETURN_AGENT_EMAIL = True
MAX_RETRIES = 3
RETRY_BACKOFF = 2
