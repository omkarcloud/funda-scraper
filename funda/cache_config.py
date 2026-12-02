"""Cache TTL per /funda/* surface (cache.py, keyed on the validated params).

funda adds listings all day (27 new homes in Amsterdam on the morning of
2026-12-02) and a home's status moves from available to under offer to
sold within weeks, so nothing a buyer watches is kept for long.
"""
from datetime import timedelta

# listings/search, projects/search: a result page moves with every new listing
SEARCH_CACHE = timedelta(minutes=15)
# listings/details: price, status and the view / save counters, which rise through the day
LISTING_CACHE = timedelta(hours=1)
# projects/details: the units left of a new-build project change with each sale
PROJECT_CACHE = timedelta(hours=2)
# agents/search: an office list changes when an office joins or leaves a place
AGENTS_SEARCH_CACHE = timedelta(hours=12)
# the office record behind agents/details and the agent filter of listings/search
AGENT_CACHE = timedelta(hours=12)
# agents/listings: the office's whole portfolio, one upstream call for every status and page
AGENT_LISTINGS_CACHE = timedelta(hours=1)
# an office's review score and counts: move only with a new review
REVIEW_SCORES_CACHE = timedelta(hours=6)
# agents/reviews pages: an office gains a review every few days
REVIEWS_CACHE = timedelta(hours=6)
# locations/search and the check that a location exists: the area index follows the land register
LOCATIONS_CACHE = timedelta(days=7)
# ... but "this place is not in the index" is kept an hour only, so one odd answer cannot hide a place for a week
LOCATION_MISSING_CACHE = timedelta(hours=1)
# neighbourhoods/details: resident counts are yearly figures, the asking price per m² moves slowly
NEIGHBOURHOOD_CACHE = timedelta(days=1)
