"""funda transport: plain curl_cffi with chrome TLS on the JSON services
behind www.funda.nl and its app. No browser, no login, no cookie. One
session per request thread on the exit config.FUNDA_EXIT names (the
server's own IP in production); a retryable failure drops the session, so
the retry rides a fresh connection.

The upstreams (every one answered 200 from the production pod on 2026-12-02):

  the search service   https://listing-search-wonen.funda.nl  (the site's
                       own search index; it answers only a request that
                       names the app: a `Dart/…` user-agent with
                       x-funda-app-platform, else 403)
    POST /_msearch/template
                  lines of {"index"} / {"id": "search_result_<version>",
                  "params"}: one page of 15 listings or projects with the
                  total. An error comes back with HTTP 200 inside the
                  response (an unknown radius shape, a page past 10,000).
    POST /geo-wonen-alias-prod/_search/template
                  {"id": "searchbox_<version>", "params": {value,
                  area_types}}: 10 areas by name.
    The template version is `queryVersion` in the home page's config. It
    is seeded from config.FUNDA_QUERY_VERSION and read again from the home
    page when the service answers that it does not know the template.

  the app's detail services
    listing-detail-page.funda.io/api/v4/listing/object/<lang>/<id>
    listing-detail-page.funda.io/api/v4/listing/object/<lang>/tinyId/<link number>
                  one listing. Unknown: 404; a project's number: 204.
    project-detail-page.funda.io/api/v1/project/<lang>/<id> | tinyId/<link number>
                  one new-build project. Unknown: 404.

  the page's own data calls
    contacts-flows-bff.funda.io/api/v1/contacts-flows/listings/<id>/contact-block
                  the offices of a listing: name, phone, contact person.
                  Unknown: 404.
    brokerpresentation-office-pages-bff.funda.io/api/v3.0/office-page/wonen/<office>/<lang>
                  one office. Unknown: 204.
    .../office-page/wonen/<office>/nl/listings
                  every listing of the office, grouped by status.
    marketinsights.funda.io/v2/localinsights/preview/<city>/<neighbourhood>
                  three figures of a neighbourhood. Unknown: 204.
    www.funda.nl/beoordeel-makelaar/api/reviews-bff/api/v1/...
                  reviews of an office, its score and its review counts.
                  Unknown office, or no review of the type asked: 404.
    POST www.funda.nl/makelaar-zoeken/api/agents/
                  10 offices of a city, municipality or province.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  FundaUpstreamError  transport failure / 5xx / unexpected body   retryable
  FundaBlocked        401 / 403 / 429 / a page where JSON was due  retryable
  FundaBadRequest     the site rejected the parameters             never retried
  FundaNotFound       unknown listing, project, office or place    never retried
"""
import json
import re
import threading

import config
import egress
import identity_pool
from funda.refs import SITE
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
TIMEOUT = 25

SEARCH_HOST = "https://listing-search-wonen.funda.nl"
LISTINGS_INDEX = "listings-wonen-searcher-alias-prod"
GEO_INDEX = "geo-wonen-alias-prod"
LISTING_API = "https://listing-detail-page.funda.io/api/v4/listing/object"
PROJECT_API = "https://project-detail-page.funda.io/api/v1/project"
CONTACTS_API = "https://contacts-flows-bff.funda.io/api/v1/contacts-flows/listings"
OFFICE_API = "https://brokerpresentation-office-pages-bff.funda.io/api/v3.0/office-page/wonen"
INSIGHTS_API = "https://marketinsights.funda.io/v2/localinsights/preview"
REVIEWS_API = SITE + "/beoordeel-makelaar/api/reviews-bff/api/v1"
AGENTS_API = SITE + "/makelaar-zoeken/api/agents/"

AREA_TYPES = ["country", "city", "province", "region", "municipality", "street", "postal_code", "neighborhood",
              "wijk"]
VERSION_REFRESH_INTERVAL = 300      # seconds between two reads of the home page for the template version

# The app's own headers (the search service and the detail services are the
# app's calls): the user-agent names the app's runtime, not a browser.
APP_HEADERS = {
    "user-agent": "Dart/3.11 (dart:io)",
    "accept-encoding": "gzip",
    "x-funda-app-platform": "android",
    "x-funda-app-version": "7.14.11",
    "content-type": "application/json",
}
# What a funda.nl page sends for a data call to one of the *.funda.io services.
PAGE_HEADERS = {
    "accept": "*/*",
    "origin": SITE,
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "cross-site",
    "priority": "u=1, i",
}
# ... and for a call to www.funda.nl itself.
SITE_HEADERS = {
    "accept": "application/json",
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "priority": "u=1, i",
}
SITE_POST_HEADERS = {**SITE_HEADERS, "content-type": "application/json", "origin": SITE}
HOME_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

_QUERY_VERSION_RE = re.compile(r'queryVersion:\s*"([0-9]{6,12})"')


class FundaUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class FundaBlocked(FundaUpstreamError, Blocked):
    """401 / 403 / 429, or a page where JSON was expected — retryable."""


class FundaBadRequest(BadRequest):
    """The site rejected the parameters — never retried."""


class FundaNotFound(NotFound):
    """No such listing, project, office or place — never retried."""


class _StaleTemplate(Exception):
    """The search service does not know the template version that was sent."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads). The calls are stateless: no cookie or token is carried.
_local = threading.local()


def _session():
    return sessions.thread_session(
        _local, lambda: egress.exit_session(config.FUNDA_EXIT, impersonate=IMPERSONATE))


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() under the shared retry policy: only FundaUpstreamError (Blocked
    included) is retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, FundaUpstreamError, lambda e: _drop_session())


# ---- one request ---------------------------------------------------------------------

def _send(method, url, label, headers, body=None, params=None):
    try:
        if method == "POST":
            return _session().post(url, data=body, headers=headers, timeout=TIMEOUT)
        return _session().get(url, params=params, headers=headers, timeout=TIMEOUT)
    except Exception as e:
        raise FundaUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")


def _decode(resp, label):
    try:
        return resp.json()
    except Exception:
        raise FundaBlocked(f"non-JSON answer for {label}: {resp.text[:120]!r}")


def _refused(resp, label):
    """401 / 403 / 429 -> Blocked, 5xx and anything unexpected -> upstream error."""
    if resp.status_code in (401, 403, 429):
        raise FundaBlocked(f"HTTP {resp.status_code} for {label}")
    raise FundaUpstreamError(f"HTTP {resp.status_code} for {label}")


def _get_json(url, label, headers, missing=(404,), not_found=None, params=None):
    """GET -> the decoded JSON. A status in `missing` (or an empty 200) raises
    FundaNotFound(not_found), or answers None when `not_found` is None."""
    def once():
        resp = _send("GET", url, label, headers, params=params)
        status = resp.status_code
        if status in missing or (status == 200 and not resp.content):
            if not_found is None:
                return None
            raise FundaNotFound(not_found)
        if status == 400:
            raise FundaBadRequest(f"the site rejected {label}")
        if status != 200:
            _refused(resp, label)
        return _decode(resp, label)
    return _retrying(once)


# ---- the template version ------------------------------------------------------------

def parse_query_version(page):
    """The search templates' version in the home page's config, or None."""
    match = _QUERY_VERSION_RE.search(page or "")
    return match.group(1) if match else None


def _read_query_version(key="", hint=None):
    """The pool's mint: the version the site's own pages send right now (one
    request: its home page)."""
    resp = _send("GET", SITE + "/", "the home page", HOME_HEADERS)
    if resp.status_code != 200:
        _refused(resp, "the home page")
    version = parse_query_version(resp.text)
    if not version:
        raise FundaUpstreamError("the search template version is not in the home page")
    return identity_pool.Identity(version)


# Shared by every request thread: seeded from config, read again from the
# home page when the search service does not know the version. One read per
# refusal wave; a second one inside the interval gets the same version back.
_versions = identity_pool.Pool("funda-query-version", _read_query_version,
                               min_interval=VERSION_REFRESH_INTERVAL,
                               seed={"": config.FUNDA_QUERY_VERSION})


def _with_version(call, label):
    """call(version) with the current template version; when the service
    does not know it, once more with the version read from the home page."""
    ident = _versions.get()
    try:
        return call(ident.value)
    except _StaleTemplate:
        fresh = _versions.get(replace=ident)
        if fresh.value == ident.value:
            raise FundaUpstreamError(f"the search service refused the template of {label}")
        try:
            return call(fresh.value)
        except _StaleTemplate:
            raise FundaUpstreamError(f"the search service refused the template of {label}")


# ---- the search service --------------------------------------------------------------

def search_body(params, version, template="search_result"):
    """The two lines of one search, as the site's page writes them."""
    return (json.dumps({"index": LISTINGS_INDEX}) + "\n"
            + json.dumps({"id": f"{template}_{version}", "params": params}) + "\n")


def _search_error(error, label):
    """An error the search service reports inside its HTTP 200 answer."""
    error = error if isinstance(error, dict) else {"reason": str(error)}
    causes = [c for c in (error.get("root_cause") or []) if isinstance(c, dict)]
    reason = str((causes[0].get("reason") if causes else None) or error.get("reason") or error.get("type"))[:300]
    whole = json.dumps(error)        # the cause sits at the top or under root_cause, by the kind of error
    if "Result window is too large" in whole:
        return None                 # a page past the 10,000th row: an empty page
    if "Shape with ID" in whole and "not found" in whole:
        raise FundaNotFound("location not found")
    if "No mapping found" in whole:
        raise FundaBadRequest(f"the site rejected {label}: {reason}")
    raise FundaUpstreamError(f"search error for {label}: {reason}")


def fetch_search(params, label="search"):
    """One page of the listing search -> the service's response object
    ({hits: {total, hits}}), or None for a page past the site's depth."""
    def once(version):
        resp = _send("POST", SEARCH_HOST + "/_msearch/template", label, APP_HEADERS,
                     body=search_body(params, version))
        if resp.status_code in (400, 404) and "json" in (resp.headers.get("content-type") or ""):
            raise _StaleTemplate()
        if resp.status_code != 200:
            _refused(resp, label)
        payload = _decode(resp, label)
        responses = payload.get("responses") if isinstance(payload, dict) else None
        if not isinstance(responses, list) or not responses or not isinstance(responses[0], dict):
            raise FundaUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
        first = responses[0]
        if "error" in first:
            return _search_error(first["error"], label)
        if not isinstance(first.get("hits"), dict):
            raise FundaUpstreamError(f"{label} answered no hits: {resp.text[:120]!r}")
        return first
    return _retrying(lambda: _with_version(once, label))


def fetch_locations(value, area_types=None):
    """Areas by name -> the location index's response ({hits: {total, hits}})."""
    label = f"locations {value!r}"
    params = {"value": value, "area_types": list(area_types or AREA_TYPES), "timeout": "3s"}

    def once(version):
        resp = _send("POST", f"{SEARCH_HOST}/{GEO_INDEX}/_search/template", label, APP_HEADERS,
                     body=json.dumps({"id": f"searchbox_{version}", "params": params}))
        if resp.status_code in (400, 404) and "json" in (resp.headers.get("content-type") or ""):
            raise _StaleTemplate()
        if resp.status_code != 200:
            _refused(resp, label)
        payload = _decode(resp, label)
        if not isinstance(payload, dict) or not isinstance(payload.get("hits"), dict):
            raise FundaUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
        return payload
    return _retrying(lambda: _with_version(once, label))


# ---- listings and projects -----------------------------------------------------------

def _detail_link(base, language, number, path):
    return f"{base}/{language}/tinyId/{number}" if path == "tiny" else f"{base}/{language}/{number}"


def fetch_listing(number, language, paths):
    """One listing -> its record. `paths` is the order to try the two id
    paths (refs.id_paths). A project's number raises FundaNotFound naming
    the project endpoint; an unknown number FundaNotFound."""
    label = f"listing {number}"

    def once():
        is_project = False
        for path in paths:
            resp = _send("GET", _detail_link(LISTING_API, language, number, path), label, APP_HEADERS)
            status = resp.status_code
            if status == 200 and resp.content:
                payload = _decode(resp, label)
                if not isinstance(payload, dict) or "Identifiers" not in payload:
                    raise FundaUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
                return payload
            if status == 204 or (status == 200 and not resp.content):
                is_project = True
                continue
            if status in (400, 404):
                continue
            _refused(resp, label)
        if is_project:
            raise FundaNotFound(f"{number} is a new-build project, not a listing: use /projects/details")
        raise FundaNotFound(f"listing {number} not found")
    return _retrying(once)


def fetch_project(number, language, paths):
    """One new-build project -> its record. Unknown number -> FundaNotFound."""
    label = f"project {number}"

    def once():
        for path in paths:
            resp = _send("GET", _detail_link(PROJECT_API, language, number, path), label, APP_HEADERS)
            status = resp.status_code
            if status == 200 and resp.content:
                payload = _decode(resp, label)
                if not isinstance(payload, dict) or "identifiers" not in payload:
                    raise FundaUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
                return payload
            if status in (204, 400, 404) or status == 200:
                continue
            _refused(resp, label)
        raise FundaNotFound(f"project {number} not found")
    return _retrying(once)


def fetch_contact_block(listing_id):
    """The offices of a listing or project (by its id) -> the contact block,
    or None when the site has none for it."""
    return _get_json(f"{CONTACTS_API}/{listing_id}/contact-block", f"contacts of {listing_id}", PAGE_HEADERS,
                     missing=(204, 404))


# ---- agents --------------------------------------------------------------------------

def fetch_agent(office, language):
    """One office -> its record. Unknown office -> FundaNotFound."""
    payload = _get_json(f"{OFFICE_API}/{office}/{language}", f"agent {office}", PAGE_HEADERS,
                        missing=(204, 404), not_found=f"agent {office} not found")
    if not isinstance(payload, dict) or "officeId" not in payload:
        raise FundaUpstreamError(f"unexpected payload for agent {office}: {str(payload)[:120]!r}")
    return payload


def fetch_agent_listings(office):
    """Every listing of an office, grouped by status ({offering: [...]}; an
    unknown office answers no groups)."""
    payload = _get_json(f"{OFFICE_API}/{office}/nl/listings", f"listings of agent {office}", PAGE_HEADERS,
                        missing=(204, 404))
    if payload is None:
        return {"offering": []}
    if not isinstance(payload, dict) or not isinstance(payload.get("offering"), list):
        raise FundaUpstreamError(f"unexpected payload for listings of agent {office}: {str(payload)[:120]!r}")
    return payload


def fetch_review_scores(office):
    """An office's review score ({average, numberOfReviews, selectivityPercentage}), or None."""
    return _get_json(f"{REVIEWS_API}/Wonen/offices/{office}/scores", f"review score of agent {office}", SITE_HEADERS)


def fetch_review_counts(office):
    """An office's review counts by type ({"Sale": 29, "Buy": 12}), or None."""
    return _get_json(f"{REVIEWS_API}/Wonen/offices/{office}/reviews/counts/", f"review counts of agent {office}",
                     SITE_HEADERS)


def fetch_reviews(office, review_type, page, size):
    """One page of an office's reviews of one type ({totalPages, pageSize,
    pageNumber, reviews}), or None when the office has no review of it."""
    params = {"website": "Wonen", "officeIds": office, "transactionType": review_type, "page": page,
              "pageSize": size}
    payload = _get_json(f"{REVIEWS_API}/reviews/", f"reviews of agent {office}", SITE_HEADERS, params=params)
    if payload is not None and (not isinstance(payload, dict) or not isinstance(payload.get("reviews"), list)):
        raise FundaUpstreamError(f"unexpected payload for reviews of agent {office}: {str(payload)[:120]!r}")
    return payload


def past_end_answer(message):
    """The office search refuses a page past the end with "There are only
    391 elements in the results, and page #40 ...": that is an empty page
    of a result of 391."""
    match = re.search(r"only ([0-9]+) elements", message or "")
    return {"data": {"agents": []}, "totalElements": int(match.group(1)) if match else 0}


def fetch_agents_search(service, location, sort, page):
    """One page of the office search (page is 1-based here, 0-based
    upstream) -> its answer; a page past the end is an answer without
    agents. A place the office search cannot find raises FundaNotFound."""
    label = f"agents in {location}"
    body = json.dumps({"service": service, "geoIdentifier": location, "sortBy": sort, "page": max(page - 1, 0)})

    def once():
        resp = _send("POST", AGENTS_API, label, SITE_POST_HEADERS, body=body)
        status = resp.status_code
        if status == 200:
            payload = _decode(resp, label)
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
                raise FundaUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
            return payload
        if status in (400, 404) and "json" in (resp.headers.get("content-type") or ""):
            message = str((_decode(resp, label) or {}).get("message") or "")
            if "elements in the results" in message:
                return past_end_answer(message)
            if status == 404:
                raise FundaNotFound(f"no agents search for location {location!r}: it takes a city, a "
                                    "municipality (gemeente-…) or a province (provincie-…)")
            raise FundaBadRequest(f"the site rejected {label}: {message or 'invalid request'}")
        _refused(resp, label)
    return _retrying(once)


# ---- neighbourhoods ------------------------------------------------------------------

def fetch_neighbourhood(key):
    """The figures of a neighbourhood (city/neighbourhood). Unknown -> FundaNotFound."""
    payload = _get_json(f"{INSIGHTS_API}/{key}", f"neighbourhood {key}", PAGE_HEADERS, missing=(204, 404),
                        not_found=f"neighbourhood {key} not found")
    if not isinstance(payload, dict):
        raise FundaUpstreamError(f"unexpected payload for neighbourhood {key}: {str(payload)[:120]!r}")
    return payload
