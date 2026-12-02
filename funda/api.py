"""The /funda/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, on the upstream pieces as well as
on the answers, so endpoints that read the same thing pay one fetch:

  funda.agent            an office's record; agents/details reads it, and
                         so do the `agent` filter of listings/search (the
                         search wants the office's other key) and the
                         "does this office exist" checks of agents/listings
                         and agents/reviews
  funda.agent_listings   an office's whole portfolio: every status and
                         page of agents/listings is a slice of one fetch
  funda.review_counts    an office's review counts by type: the rating of
                         agents/details and the totals of agents/reviews
  funda.location_exists  whether an area key is in the site's location index

A search over a place the site does not know answers no rows and no
error upstream; here it is a 404 (the place is looked up in the location
index when a search comes back empty).
"""
import config
from cache import DontCache, cached_call
from funda import cache_config as ttl
from funda import parsers
from funda import refs
from funda.fetch import (GEO_INDEX, FundaNotFound, FundaUpstreamError, fetch_agent, fetch_agent_listings,
                         fetch_agents_search, fetch_contact_block, fetch_listing, fetch_locations,
                         fetch_neighbourhood, fetch_project, fetch_review_counts, fetch_review_scores,
                         fetch_reviews, fetch_search)

_SORT_FIELDS = {"buy": "selling_price", "rent": "rent_price"}
# public list filter -> the search template's param
_LIST_FILTERS = (
    ("construction_type", "construction_type"), ("energy_label", "energy_label"),
    ("exterior_space", "exterior_space_type"), ("garden_orientation", "exterior_space_garden_orientation"),
    ("construction_period", "construction_period"), ("surrounding", "surrounding"),
    ("parking_facility", "parking_facility"), ("garage_type", "garage_type"),
    ("accessibility", "accessibility"), ("amenities", "amenities"),
    ("rental_agreement", "rental_agreement"), ("renting_condition", "renting_condition"),
)
# a filter on a kind of home searches that kind: (public filter, template param, the property type it belongs to)
_TYPE_FILTERS = (
    ("house_type", "object_type_house", "house"), ("house_orientation", "object_type_house_orientation", "house"),
    ("apartment_type", "object_type_apartment", "apartment"),
    ("apartment_orientation", "object_type_apartment_orientation", "apartment"),
    ("parking_type", "object_type_parking", "parking"),
)
_RANGE_FILTERS = (("floor_area", "floor_area"), ("plot_area", "plot_area"), ("rooms", "rooms"),
                  ("bedrooms", "bedrooms"), ("bathrooms", "bathrooms"))


def _soft(fn, *args):
    """An optional lookup: an upstream failure answers None instead of failing the endpoint."""
    try:
        return fn(*args)
    except FundaUpstreamError:
        return None


# ---- agents (shared) -----------------------------------------------------------------

def _fetch_agent(agent, language):
    return fetch_agent(agent, language)


def _agent_record(agent, language="nl"):
    """An office's raw record (cached). Unknown office -> FundaNotFound."""
    return cached_call("funda.agent", {"agent": agent, "language": language}, _fetch_agent, ttl.AGENT_CACHE)


def _fetch_review_counts(agent):
    return fetch_review_counts(agent) or {}


def _review_counts(agent):
    """{"Sale": 29, "Buy": 12}; {} for an office without reviews."""
    return cached_call("funda.review_counts", {"agent": agent}, _fetch_review_counts, ttl.REVIEW_SCORES_CACHE)


# ---- locations (shared) --------------------------------------------------------------

def _fetch_location_exists(location):
    payload = fetch_locations(refs.area_words(location), [refs.area_type(location)])
    return location in parsers.location_ids(payload)


def _location_exists(location):
    return cached_call("funda.location_exists", {"location": location}, _fetch_location_exists,
                       lambda data, found: ttl.LOCATIONS_CACHE if found else ttl.LOCATION_MISSING_CACHE)


def _check_locations(locations):
    """After a search that found nothing: a place the site does not know is a 404."""
    for location in locations or []:
        if _soft(_location_exists, location) is False:
            raise FundaNotFound(f"location {location!r} not found: /locations/search finds a place's key")


# ---- the listing search --------------------------------------------------------------

def _range(low, high):
    return {"from": low, "to": high}


def _search_params(data, kind):
    """The search template's params, as the site's own page builds them
    (its defaults first, then what the caller chose)."""
    offering = data.get("offering_type") or "buy"
    field, order = refs.SORTS[data.get("sort") or "relevance"]
    params = {
        "agent_office_id": None,
        "collapse_projects": False,
        "offering_type": offering,
        "publication_date": {str(data["listed_within_days"]): True} if data.get("listed_within_days")
        else {"no_preference": True},
        "availability": data.get("availability") or list(refs.DEFAULT_AVAILABILITY),
        "page": {"from": (data["page"] - 1) * refs.SEARCH_PAGE_SIZE},
        "zoning": data.get("zoning") or ["residential"],
        "type": [kind],
        "sort": {"field": field.format(price=_SORT_FIELDS[offering]) if field else None, "order": order},
    }
    locations = data.get("location")
    if data.get("radius_km") and locations:
        params["radius_search"] = {"index": GEO_INDEX, "id": f"{locations[0]}-0",
                                   "path": f"area_with_radius.{data['radius_km']}"}
    elif locations:
        params["selected_area"] = list(locations)
    if data.get("min_price") is not None or data.get("max_price") is not None:
        params["price"] = {_SORT_FIELDS[offering]: _range(data.get("min_price"), data.get("max_price"))}
    object_types = list(data.get("property_type") or [])
    for name, param, owner in _TYPE_FILTERS:
        if data.get(name):
            params[param] = data[name]
            if owner not in object_types:
                object_types.append(owner)
    if object_types:
        params["object_type"] = object_types
    for name, param in _LIST_FILTERS:
        if data.get(name):
            params[param] = data[name]
    for name, param in _RANGE_FILTERS:
        if data.get(f"min_{name}") is not None or data.get(f"max_{name}") is not None:
            params[param] = _range(data.get(f"min_{name}"), data.get(f"max_{name}"))
    if data.get("min_garden_size") is not None:
        params["exterior_space_garden_size"] = _range(data["min_garden_size"], None)
    if data.get("min_garage_capacity") is not None:
        params["garage_capacity"] = _range(data["min_garage_capacity"], None)
    if data.get("keywords"):
        params["free_text_search"] = " AND ".join(f"({word})" for word in data["keywords"])
    if data.get("open_house"):
        params["open_house"] = {data["open_house"]: True}
    if data.get("phase"):
        params["project_phase"] = {data["phase"]: True}
    return params


def _search(data, kind, row_parser, agent=None):
    params = _search_params(data, kind)
    if agent:
        params["agent_office_id"] = parsers.office_uuid(_agent_record(agent)) or agent
    label = f"{kind} search in {','.join(data.get('location') or []) or 'nl'}"
    page = parsers.parse_search(fetch_search(params, label), data["page"], row_parser)
    if not page["results"] and not page["pagination"]["total_count"]:
        _check_locations(data.get("location"))
    return page


def _listings_search(**data):
    page = _search(data, "single", parsers.parse_listing_row, agent=data.get("agent"))
    return {
        "location": data.get("location"),
        "offering_type": data.get("offering_type"),
        "sort": data.get("sort"),
        **page,
    }


def listings_search(**data):
    return cached_call("funda.listings_search", data, _listings_search, ttl.SEARCH_CACHE)


def _projects_search(**data):
    page = _search(data, "group", parsers.parse_project_row)
    return {
        "location": data.get("location"),
        "offering_type": data.get("offering_type"),
        "sort": data.get("sort"),
        **page,
    }


def projects_search(**data):
    return cached_call("funda.projects_search", data, _projects_search, ttl.SEARCH_CACHE)


# ---- one listing, one project --------------------------------------------------------

def _contact_block(listing_id):
    """(the contact block of a listing or project, whether its call failed).
    An optional lookup like _soft: a failing call does not fail the
    endpoint, but the caller is told, so an answer served without its
    offices is not kept in the cache (None without a failure is the site
    saying it has no block: that answer is whole)."""
    if not listing_id:
        return None, False
    try:
        return fetch_contact_block(listing_id), False
    except FundaUpstreamError:
        return None, True


def _listing_details(listing, language):
    raw = fetch_listing(listing, language, refs.id_paths(listing))
    listing_id = parsers.to_int(parsers.g(raw, "Identifiers", "GlobalId", default=None))
    contacts, failed = _contact_block(listing_id)
    record = parsers.parse_listing(raw, contacts, language)
    return DontCache(record) if failed else record      # without its offices' names and phones: the next ask tries again


def listing_details(**data):
    return cached_call("funda.listing_details", data, _listing_details, ttl.LISTING_CACHE)


def _project_details(project, language):
    raw = fetch_project(project, language, refs.id_paths(project))
    project_id = parsers.to_int(parsers.g(raw, "identifiers", "globalId", default=None))
    contacts, failed = _contact_block(project_id)
    record = parsers.parse_project(raw, contacts, language)
    return DontCache(record) if failed else record      # without its offices: the next ask tries again


def project_details(**data):
    return cached_call("funda.project_details", data, _project_details, ttl.PROJECT_CACHE)


# ---- agents --------------------------------------------------------------------------

def _agents_search(location, service, sort, page):
    payload = fetch_agents_search(service, location, sort, page)
    return {
        "service": next((name for name, token in refs.AGENT_SERVICES.items() if token == service), service),
        "sort": sort,
        **parsers.parse_agents_search(payload, page),
    }


def agents_search(**data):
    return cached_call("funda.agents_search", data, _agents_search, ttl.AGENTS_SEARCH_CACHE)


def _fetch_review_scores(agent):
    return fetch_review_scores(agent) or {}


def _agent_details(agent, language):
    raw = _agent_record(agent, language)
    scores = _soft(cached_call, "funda.review_scores", {"agent": agent}, _fetch_review_scores,
                   ttl.REVIEW_SCORES_CACHE)
    counts = _soft(_review_counts, agent)
    return parsers.parse_agent(raw, scores, counts, language, with_email=config.FUNDA_RETURN_AGENT_EMAIL)


def agent_details(**data):
    return _agent_details(**data)


def _fetch_agent_listings(agent):
    groups, counts = parsers.parse_agent_listings(fetch_agent_listings(agent))
    return {"groups": groups, "counts": counts}


def agent_listings(agent, status, page):
    portfolio = cached_call("funda.agent_listings", {"agent": agent}, _fetch_agent_listings,
                            ttl.AGENT_LISTINGS_CACHE)
    if not portfolio["counts"]:
        _agent_record(agent)        # an office without listings answers no groups, as an unknown office does
    rows = portfolio["groups"].get(status) or []
    size = refs.AGENT_LISTINGS_PAGE_SIZE
    counts = {name: portfolio["counts"].get(name, 0) for name in refs.LISTING_STATUSES}
    return {
        "agent_id": int(agent),
        "status": status,
        "counts": counts,
        "results": rows[(page - 1) * size:page * size],
        "pagination": {
            "page": page,
            "items_per_page": size,
            "total_pages": -(-len(rows) // size),
            "total_count": len(rows),
        },
    }


def _agent_reviews(agent, type, page):
    counts = _review_counts(agent)
    if not counts:
        _agent_record(agent)        # no review counts: an office without reviews, or an unknown office
    review_type = refs.REVIEW_TYPES[type]
    total = parsers.to_int(counts.get(review_type)) or 0
    payload = fetch_reviews(agent, review_type, page, refs.REVIEWS_PAGE_SIZE) if total else None
    return {
        "agent_id": int(agent),
        "type": type,
        "counts": {name: parsers.to_int(counts.get(token)) or 0 for name, token in refs.REVIEW_TYPES.items()},
        **parsers.parse_reviews(payload, page, total_count=total, review_type=type),
    }


def agent_reviews(**data):
    return cached_call("funda.agent_reviews", data, _agent_reviews, ttl.REVIEWS_CACHE)


# ---- locations and neighbourhoods ----------------------------------------------------

def _locations_search(query):
    results = parsers.parse_locations(fetch_locations(query))
    return {"query": query, "count": len(results), "results": results}


def locations_search(**data):
    return cached_call("funda.locations_search", data, _locations_search, ttl.LOCATIONS_CACHE)


def _neighbourhood_details(neighbourhood):
    return parsers.parse_neighbourhood(fetch_neighbourhood(neighbourhood), neighbourhood)


def neighbourhood_details(**data):
    return cached_call("funda.neighbourhood_details", data, _neighbourhood_details, ttl.NEIGHBOURHOOD_CACHE)
