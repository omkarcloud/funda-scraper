"""Offline tests for funda/api.py: the search params it builds and how the
endpoints put their pieces together (the transport is stubbed).

    python -m pytest funda/test_api.py -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cache import DontCache  # noqa: E402
from funda import api, fetch, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return json.load(f)


def query(schema, **params):
    data, error = load_query(schema, params)
    assert error is None, error
    return data


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    def call(namespace, data, fn, ttl, **kw):
        result = fn(**data)
        return result.data if isinstance(result, DontCache) else result     # as cache.cached_call hands it back
    monkeypatch.setattr(api, "cached_call", call)


# ---- the search params ---------------------------------------------------------------

def test_default_search_params_are_the_sites_own():
    params = api._search_params(query(schemas.ListingsSearchSchema, location="amsterdam"), "single")
    assert params == {
        "agent_office_id": None, "collapse_projects": False, "offering_type": "buy",
        "publication_date": {"no_preference": True}, "availability": ["available", "negotiations"],
        "page": {"from": 0}, "zoning": ["residential"], "type": ["single"],
        "sort": {"field": None, "order": None}, "selected_area": ["amsterdam"]}


def test_search_params_of_every_filter():
    data = query(schemas.ListingsSearchSchema, location="amsterdam", offering_type="rent", min_price="1000",
                 max_price="2500", property_type="apartment", house_type="villa", availability="unavailable",
                 listed_within_days="5", min_floor_area="50", max_rooms="4", min_bedrooms="2",
                 keywords="gracht, lift", energy_label="A,B", exterior_space="garden", garden_orientation="south",
                 min_garden_size="100", zoning="recreational", construction_period="after_2020",
                 surrounding="by_water", parking_facility="parking_garage", garage_type="underground",
                 min_garage_capacity="2", accessibility="lift", amenities="bathtub", open_house="today",
                 rental_agreement="temporary_rent", renting_condition="furnished", sort="price_desc", page="3")
    params = api._search_params(data, "single")
    assert params["price"] == {"rent_price": {"from": 1000, "to": 2500}}
    assert params["sort"] == {"field": "price.rent_price", "order": "desc"} and params["page"] == {"from": 30}
    assert params["object_type"] == ["apartment", "house"] and params["object_type_house"] == ["villa"]
    assert params["availability"] == ["unavailable"] and params["publication_date"] == {"5": True}
    assert params["floor_area"] == {"from": 50, "to": None} and params["rooms"] == {"from": None, "to": 4}
    assert params["bedrooms"] == {"from": 2, "to": None}
    assert params["free_text_search"] == "(gracht) AND (lift)" and params["energy_label"] == ["A", "B"]
    assert params["exterior_space_type"] == ["garden"] and params["exterior_space_garden_orientation"] == ["south"]
    assert params["exterior_space_garden_size"] == {"from": 100, "to": None}
    assert params["garage_capacity"] == {"from": 2, "to": None} and params["zoning"] == ["recreational"]
    assert params["open_house"] == {"today": True} and params["rental_agreement"] == ["temporary_rent"]
    assert params["renting_condition"] == ["furnished"] and params["amenities"] == ["bathtub"]


def test_radius_replaces_the_area():
    params = api._search_params(query(schemas.ListingsSearchSchema, location="1011", radius_km="5"), "single")
    assert "selected_area" not in params
    assert params["radius_search"] == {"index": "geo-wonen-alias-prod", "id": "1011-0", "path": "area_with_radius.5"}


def test_sale_price_sort_and_project_phase():
    params = api._search_params(query(schemas.ListingsSearchSchema, sort="price_asc"), "single")
    assert params["sort"] == {"field": "price.selling_price", "order": "asc"} and "selected_area" not in params
    params = api._search_params(query(schemas.ProjectsSearchSchema, phase="sale_started", sort="newest"), "group")
    assert params["type"] == ["group"] and params["project_phase"] == {"sale_started": True}
    assert params["sort"] == {"field": "publish_date_sort_order", "order": "desc"}


# ---- the endpoints -------------------------------------------------------------------

def test_listings_search_filters_on_the_offices_uuid(monkeypatch):
    sent = {}
    monkeypatch.setattr(api, "fetch_agent", lambda agent, language: load("agent_24654.json"))
    monkeypatch.setattr(api, "fetch_search",
                        lambda params, label: sent.update(params) or load("search_buy_amsterdam.json")["responses"][0])
    out = api.listings_search(**query(schemas.ListingsSearchSchema, location="amsterdam", agent="24654"))
    assert sent["agent_office_id"] == "e39ede5c-7c8b-455e-8ccc-f2ddc395ebfc"
    assert out["location"] == ["amsterdam"] and len(out["results"]) == 15
    assert out["pagination"]["total_count"] == 7110


def test_an_empty_search_over_an_unknown_place_is_not_found(monkeypatch):
    monkeypatch.setattr(api, "fetch_search", lambda params, label: load("search_no_result.json")["responses"][0])
    monkeypatch.setattr(api, "fetch_locations", lambda value, types=None: load("locations_no_result.json"))
    with pytest.raises(fetch.FundaNotFound) as e:
        api.listings_search(**query(schemas.ListingsSearchSchema, location="zzzqqqxxx"))
    assert "zzzqqqxxx" in str(e.value) and "/locations/search" in str(e.value)


def test_an_empty_search_over_a_real_place_is_an_empty_page(monkeypatch):
    asked = {}
    monkeypatch.setattr(api, "fetch_search", lambda params, label: load("search_no_result.json")["responses"][0])
    monkeypatch.setattr(api, "fetch_locations",
                        lambda value, types=None: asked.update(value=value, types=types) or load("locations_amster.json"))
    out = api.listings_search(**query(schemas.ListingsSearchSchema, location="gemeente-amsterdam", keywords="zzzqqq"))
    assert out["results"] == [] and asked == {"value": "amsterdam", "types": ["municipality"]}


def test_an_empty_search_stays_empty_when_the_place_check_fails(monkeypatch):
    def down(value, types=None):
        raise fetch.FundaUpstreamError("down")
    monkeypatch.setattr(api, "fetch_search", lambda params, label: load("search_no_result.json")["responses"][0])
    monkeypatch.setattr(api, "fetch_locations", down)
    assert api.listings_search(**query(schemas.ListingsSearchSchema, location="amsterdam"))["results"] == []


def test_listing_details_joins_the_contact_block(monkeypatch):
    calls = []
    monkeypatch.setattr(api, "fetch_listing",
                        lambda number, language, paths: calls.append((number, language, paths))
                        or load("listing_buy_house_44683358.json"))
    monkeypatch.setattr(api, "fetch_contact_block", lambda listing_id: calls.append(listing_id)
                        or load("contact_block_8238995.json"))
    out = api.listing_details(listing="44683358", language="nl")
    assert calls == [("44683358", "nl", ("tiny", "global")), 8238995]
    assert out["agents"][0]["phone"] == "0344-641608"


def test_listing_details_survives_a_failing_contact_block(monkeypatch):
    def down(listing_id):
        raise fetch.FundaBlocked("HTTP 403")
    monkeypatch.setattr(api, "fetch_listing", lambda *a: load("listing_buy_house_44683358.json"))
    monkeypatch.setattr(api, "fetch_contact_block", down)
    out = api.listing_details(listing="8238995", language="nl")
    assert out["id"] == 8238995 and out["agents"][0] == {**out["agents"][0], "id": 18060, "phone": None}


def test_details_served_without_a_failed_contact_block_are_not_cached(monkeypatch):
    def down(listing_id):
        raise fetch.FundaUpstreamError("HTTP 503")
    monkeypatch.setattr(api, "fetch_listing", lambda *a: load("listing_buy_house_44683358.json"))
    monkeypatch.setattr(api, "fetch_project", lambda *a: load("project_44596142.json"))
    monkeypatch.setattr(api, "fetch_contact_block", down)
    listing, project = api._listing_details("8238995", "nl"), api._project_details("44596142", "nl")
    assert isinstance(listing, DontCache) and listing.data["agents"][0]["name"] is None
    assert isinstance(project, DontCache) and project.data["id"] == 8141789 and project.data["agents"] == []
    # the site has no block for it (its 404 is None): the answer is whole, and kept
    monkeypatch.setattr(api, "fetch_contact_block", lambda listing_id: None)
    assert api._listing_details("8238995", "nl")["agents"][0]["id"] == 18060
    assert api._project_details("44596142", "nl")["agents"] == []
    monkeypatch.setattr(api, "fetch_contact_block", lambda listing_id: load("contact_block_8238995.json"))
    assert api._listing_details("8238995", "nl")["agents"][0]["phone"] == "0344-641608"


def test_agent_details_reads_the_email_switch(monkeypatch):
    monkeypatch.setattr(api, "fetch_agent", lambda agent, language: load("agent_24654.json"))
    monkeypatch.setattr(api, "fetch_review_scores", lambda agent: load("agent_review_scores_24654.json"))
    monkeypatch.setattr(api, "fetch_review_counts", lambda agent: {"Sale": 29, "Buy": 12})
    monkeypatch.setattr(api.config, "FUNDA_RETURN_AGENT_EMAIL", True)
    out = api.agent_details(agent="24654", language="nl")
    assert out["email"] == "makelaardij@scholten.nl" and out["rating"]["reviews_by_type"] == {"sale": 29, "buy": 12}
    monkeypatch.setattr(api.config, "FUNDA_RETURN_AGENT_EMAIL", False)
    assert api.agent_details(agent="24654", language="nl")["email"] is None


def test_agent_details_without_reviews(monkeypatch):
    monkeypatch.setattr(api, "fetch_agent", lambda agent, language: load("agent_18060.json"))
    monkeypatch.setattr(api, "fetch_review_scores", lambda agent: None)        # the site answers 404
    monkeypatch.setattr(api, "fetch_review_counts", lambda agent: None)
    assert api.agent_details(agent="18060", language="nl")["rating"] is None


def test_agent_listings_slices_one_fetch(monkeypatch):
    monkeypatch.setattr(api, "fetch_agent_listings", lambda agent: load("agent_listings_18060.json"))
    out = api.agent_listings(agent="18060", status="sold", page=1)
    assert out["counts"] == {"for_sale": 18, "for_rent": 1, "sold": 32, "rented_out": 4, "purchased": 4}
    assert len(out["results"]) == 32 and out["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": 1,
                                                               "total_count": 32}
    assert api.agent_listings(agent="18060", status="sold", page=2)["results"] == []


def test_agent_listings_of_an_unknown_office_is_not_found(monkeypatch):
    def unknown(agent, language):
        raise fetch.FundaNotFound(f"agent {agent} not found")
    monkeypatch.setattr(api, "fetch_agent_listings", lambda agent: load("agent_listings_not_found.json"))
    monkeypatch.setattr(api, "fetch_agent", unknown)
    with pytest.raises(fetch.FundaNotFound):
        api.agent_listings(agent="99999999", status="for_sale", page=1)


def test_agent_reviews(monkeypatch):
    asked = []
    monkeypatch.setattr(api, "fetch_review_counts", lambda agent: {"Sale": 29, "Buy": 12})
    monkeypatch.setattr(api, "fetch_reviews", lambda agent, kind, page, size: asked.append((agent, kind, page, size))
                        or load("agent_reviews_buy_24654.json"))
    out = api.agent_reviews(agent="24654", type="buy", page=1)
    assert asked == [("24654", "Buy", 1, 100)]
    assert out["counts"] == {"sale": 29, "buy": 12, "rent_out": 0} and out["pagination"]["total_count"] == 12
    # no review of the type asked: an empty page, and the reviews call is not made
    out = api.agent_reviews(agent="24654", type="rent_out", page=1)
    assert out["results"] == [] and out["pagination"]["total_count"] == 0 and len(asked) == 1


def test_agent_reviews_of_an_unknown_office_is_not_found(monkeypatch):
    def unknown(agent, language):
        raise fetch.FundaNotFound(f"agent {agent} not found")
    monkeypatch.setattr(api, "fetch_review_counts", lambda agent: None)
    monkeypatch.setattr(api, "fetch_agent", unknown)
    with pytest.raises(fetch.FundaNotFound):
        api.agent_reviews(agent="99999999", type="sale", page=1)


def test_agents_search_names_the_service_as_the_caller_did(monkeypatch):
    monkeypatch.setattr(api, "fetch_agents_search",
                        lambda service, location, sort, page: load("agents_search_amsterdam_by_reviews.json"))
    out = api.agents_search(**query(schemas.AgentsSearchSchema, location="amsterdam", service="rent_out",
                                    sort="reviews"))
    assert out["service"] == "rent_out" and out["sort"] == "reviews" and len(out["results"]) == 10


def test_locations_and_neighbourhood(monkeypatch):
    monkeypatch.setattr(api, "fetch_locations", lambda value, types=None: load("locations_amster.json"))
    out = api.locations_search(query="amster")
    assert out["query"] == "amster" and out["count"] == 10 and out["results"][0]["id"] == "amsterdam"
    monkeypatch.setattr(api, "fetch_neighbourhood", lambda key: load("neighbourhood_lienden.json"))
    assert api.neighbourhood_details(neighbourhood="lienden/lienden")["inhabitants"] == 3555
