"""Offline tests for the /funda/* request schemas and the reference resolvers.

    python -m pytest funda/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from funda import refs, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

LISTING_LINK = "https://www.funda.nl/detail/koop/lienden/huis-het-binnen-3/44683358/"
PROJECT_LINK = "https://www.funda.nl/detail/nieuwbouw/amsterdam/project-elzenhagen-zuidbuurt-parkvilla-15/44596142/"
AGENT_LINK = "https://www.funda.nl/makelaar/24654-scholten-makelaars/"


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query, field):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return error["errors"][field][0]


# ---- refs ----------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("8238995", "8238995"),
    (" 44683358 ", "44683358"),
    (LISTING_LINK, "44683358"),
    (LISTING_LINK + "?utm=x#kenmerken", "44683358"),
    ("https://www.funda.nl/en/detail/huur/amsterdam/huis-van-eeghenstraat-76/44678288/", "44678288"),
    ("https://www.funda.nl/detail/17310621", "17310621"),
    ("www.funda.nl/detail/koop/verkocht/amsterdam/appartement-lijndenstraat-34-b/17393803/", "17393803"),
    ("/detail/43180047/", "43180047"),
    ("https://www.funda.nl/koop/lienden/huis-44683358-het-binnen-3/", "44683358"),
    ("//funda.nl/detail/17310621/", "17310621"),
])
def test_resolve_listing(value, expected):
    assert refs.resolve_listing(value) == expected


@pytest.mark.parametrize("value", [
    "", "abc", "12", "8238995,1", "https://www.funda.com/detail/17310621", "https://example.com/detail/44683358/",
    "https://www.funda.nl/", "https://www.funda.nl/makelaar/24654-scholten-makelaars/", "12345678901",
])
def test_resolve_listing_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_listing(value)
    assert "funda" in str(e.value)


def test_resolve_project():
    assert refs.resolve_project(PROJECT_LINK) == "44596142" and refs.resolve_project("8141789") == "8141789"
    assert refs.resolve_project("https://www.funda.nl/detail/nieuwbouw/44596142/") == "44596142"
    with pytest.raises(ValueError):
        refs.resolve_project("elzenhagen")


def test_id_paths_try_the_likelier_path_first():
    assert refs.id_paths("8238995") == ("global", "tiny") and refs.id_paths("44683358") == ("tiny", "global")


@pytest.mark.parametrize("value, expected", [
    ("24654", "24654"),
    ("024654", "24654"),
    (AGENT_LINK, "24654"),
    ("https://www.funda.nl/makelaars/amsterdam/24654-scholten-makelaars/beoordelingen/aankoop/", "24654"),
    ("https://www.funda.nl/makelaar/24654/", "24654"),
    ("/makelaar/18060-makelaarskantoor-budding-bv/", "18060"),
    ("https://www.funda.nl/en/makelaar/24654-scholten-makelaars/", "24654"),
])
def test_resolve_agent(value, expected):
    assert refs.resolve_agent(value) == expected


@pytest.mark.parametrize("value", ["", "scholten", LISTING_LINK, "https://example.com/makelaar/24654/",
                                   "https://www.funda.nl/makelaar/scholten/", "123456789"])
def test_resolve_agent_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_agent(value)
    assert "office number" in str(e.value)


@pytest.mark.parametrize("value, expected", [
    ("amsterdam", ["amsterdam"]),
    ("Amsterdam, Rotterdam ,amsterdam", ["amsterdam", "rotterdam"]),
    ("Den Haag", ["den-haag"]),
    ("1011 AB", ["1011ab"]),
    ("1011", ["1011"]),
    ("Amsterdam/Wijk-Jordaan", ["amsterdam/wijk-jordaan"]),
    ("provincie-noord-holland,gemeente-amsterdam", ["provincie-noord-holland", "gemeente-amsterdam"]),
    ("'s-gravenhage", None),
])
def test_resolve_locations(value, expected):
    if expected is None:
        with pytest.raises(ValueError):
            refs.resolve_locations(value)
    else:
        assert refs.resolve_locations(value) == expected


def test_resolve_locations_rejects():
    for value in ("", " , ", "a/b/c", "amster dam!", ",".join(f"city{i}" for i in range(11))):
        with pytest.raises(ValueError):
            refs.resolve_locations(value)
    with pytest.raises(ValueError):
        refs.resolve_location("amsterdam,rotterdam")


@pytest.mark.parametrize("key, kind, words", [
    ("amsterdam", "city", "amsterdam"),
    ("den-haag", "city", "den haag"),
    ("nl", "country", "nl"),
    ("1011", "postal_code", "1011"),
    ("1011ab", "postal_code", "1011ab"),
    ("gemeente-amsterdam", "municipality", "amsterdam"),
    ("provincie-noord-holland", "province", "noord holland"),
    ("regio-groot-amsterdam", "region", "groot amsterdam"),
    ("amsterdam/wijk-jordaan", "wijk", "jordaan amsterdam"),
    ("amsterdam/elzenhagen-zuid", "neighborhood", "elzenhagen zuid amsterdam"),
    ("amsterdam/straat-prinsengracht", "street", "prinsengracht amsterdam"),
])
def test_area_type_and_words(key, kind, words):
    assert refs.area_type(key) == kind and refs.area_words(key) == words


def test_resolve_neighbourhood():
    assert refs.resolve_neighbourhood("Amsterdam/Elzenhagen-Zuid") == "amsterdam/elzenhagen-zuid"
    for value in ("amsterdam", "amsterdam/wijk-jordaan", "amsterdam/straat-damrak", ""):
        with pytest.raises(ValueError):
            refs.resolve_neighbourhood(value)


# ---- listings/search -----------------------------------------------------------------

def test_listings_search_defaults():
    data = ok(schemas.ListingsSearchSchema, {})
    assert data["offering_type"] == "buy" and data["sort"] == "relevance" and data["page"] == 1
    assert data["location"] is None and data["availability"] is None and data["agent"] is None


def test_listings_search_accepts_every_kind_of_filter():
    data = ok(schemas.ListingsSearchSchema, {
        "location": "Amsterdam, rotterdam", "offering_type": "RENT", "min_price": "1000", "max_price": "2500",
        "property_type": "house,Apartment", "house_type": "villa", "construction_type": "resale",
        "availability": "available,unavailable", "listed_within_days": "5", "min_floor_area": "50",
        "max_rooms": "4", "keywords": "gracht, dakterras", "energy_label": "a,a+++", "exterior_space": "garden",
        "garden_orientation": "south", "zoning": "recreational", "construction_period": "before_1906,after_2020",
        "surrounding": "by_water", "parking_facility": "parking_garage", "garage_type": "underground",
        "accessibility": "lift", "amenities": "swimming_pool", "open_house": "today",
        "rental_agreement": "temporary_rent", "renting_condition": "furnished", "agent": AGENT_LINK,
        "sort": "price_asc", "page": "666"})
    assert data["location"] == ["amsterdam", "rotterdam"] and data["offering_type"] == "rent"
    assert data["property_type"] == ["house", "apartment"] and data["energy_label"] == ["A", "A+++"]
    assert data["keywords"] == ["gracht", "dakterras"] and data["listed_within_days"] == "5"
    assert data["agent"] == "24654" and data["page"] == 666 and data["min_price"] == 1000


@pytest.mark.parametrize("query, field", [
    ({"offering_type": "lease"}, "offering_type"),
    ({"sort": "cheapest"}, "sort"),
    ({"property_type": "castle"}, "property_type"),
    ({"energy_label": "H"}, "energy_label"),
    ({"listed_within_days": "7"}, "listed_within_days"),
    ({"page": "667"}, "page"),
    ({"page": "0"}, "page"),
    ({"min_price": "-5"}, "min_price"),
    ({"min_price": "500000", "max_price": "400000"}, "min_price"),
    ({"radius_km": "5"}, "radius_km"),
    ({"radius_km": "5", "location": "amsterdam,rotterdam"}, "radius_km"),
    ({"radius_km": "3", "location": "amsterdam"}, "radius_km"),
    ({"rental_agreement": "temporary_rent"}, "rental_agreement"),
    ({"keywords": "a(b"}, "keywords"),
    ({"location": "amster dam!"}, "location"),
    ({"agent": "scholten"}, "agent"),
    ({"colour": "red"}, "colour"),
])
def test_listings_search_rejects(query, field):
    bad(schemas.ListingsSearchSchema, query, field)


def test_listings_search_messages_name_the_choices():
    assert "price_desc" in bad(schemas.ListingsSearchSchema, {"sort": "cheapest"}, "sort")
    assert "apartment" in bad(schemas.ListingsSearchSchema, {"property_type": "castle"}, "property_type")
    assert "offering_type=rent" in bad(schemas.ListingsSearchSchema, {"renting_condition": "furnished"},
                                       "renting_condition")


# ---- the other routes ----------------------------------------------------------------

def test_listing_details():
    assert ok(schemas.ListingDetailsSchema, {"listing": LISTING_LINK}) == {"listing": "44683358", "language": "en"}
    assert ok(schemas.ListingDetailsSchema, {"listing": "8238995", "language": "NL"})["language"] == "nl"
    assert "listing link" in bad(schemas.ListingDetailsSchema, {"listing": "het-binnen-3"}, "listing")
    bad(schemas.ListingDetailsSchema, {}, "listing")
    bad(schemas.ListingDetailsSchema, {"listing": "8238995", "language": "de"}, "language")


def test_projects():
    data = ok(schemas.ProjectsSearchSchema, {"location": "amsterdam", "phase": "sale_started", "sort": "newest"})
    assert data["phase"] == "sale_started" and data["offering_type"] == "buy" and data["page"] == 1
    bad(schemas.ProjectsSearchSchema, {"phase": "finished"}, "phase")
    bad(schemas.ProjectsSearchSchema, {"sort": "price_asc"}, "sort")
    assert ok(schemas.ProjectDetailsSchema, {"project": PROJECT_LINK}) == {"project": "44596142", "language": "en"}
    bad(schemas.ProjectDetailsSchema, {"project": "x"}, "project")


def test_agents():
    data = ok(schemas.AgentsSearchSchema, {"location": "Amsterdam"})
    assert data == {"location": "amsterdam", "service": "verkoop", "sort": "relevance", "page": 1}
    assert ok(schemas.AgentsSearchSchema, {"location": "amsterdam", "service": "rent_out"})["service"] == "verhuur"
    bad(schemas.AgentsSearchSchema, {}, "location")
    bad(schemas.AgentsSearchSchema, {"location": "amsterdam,rotterdam"}, "location")
    bad(schemas.AgentsSearchSchema, {"location": "amsterdam", "service": "valuation"}, "service")
    bad(schemas.AgentsSearchSchema, {"location": "amsterdam", "sort": "name"}, "sort")
    assert ok(schemas.AgentDetailsSchema, {"agent": AGENT_LINK}) == {"agent": "24654", "language": "en"}
    assert ok(schemas.AgentListingsSchema, {"agent": "24654"}) == {"agent": "24654", "status": "for_sale", "page": 1}
    assert ok(schemas.AgentListingsSchema, {"agent": "24654", "status": "SOLD"})["status"] == "sold"
    bad(schemas.AgentListingsSchema, {"agent": "24654", "status": "withdrawn"}, "status")
    assert ok(schemas.AgentReviewsSchema, {"agent": "24654"}) == {"agent": "24654", "type": "sale", "page": 1}
    assert ok(schemas.AgentReviewsSchema, {"agent": "24654", "type": "rent_out", "page": "2"})["type"] == "rent_out"
    bad(schemas.AgentReviewsSchema, {"agent": "24654", "type": "rent"}, "type")
    bad(schemas.AgentReviewsSchema, {"type": "sale"}, "agent")


def test_locations_and_neighbourhoods():
    assert ok(schemas.LocationsSearchSchema, {"query": " amster "}) == {"query": "amster"}
    bad(schemas.LocationsSearchSchema, {}, "query")
    assert ok(schemas.NeighbourhoodSchema, {"neighbourhood": "Lienden/Lienden"}) == {"neighbourhood": "lienden/lienden"}
    assert "city/neighbourhood" in bad(schemas.NeighbourhoodSchema, {"neighbourhood": "lienden"}, "neighbourhood")


def test_every_field_has_a_description():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name} has no description"
