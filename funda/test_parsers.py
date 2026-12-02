"""Offline tests for funda/parsers.py against the raw captures in fixtures/
(taken 2026-11-28 and 2026-12-02, untrimmed), plus the transport's reading
of the site's error answers.

    python -m pytest funda/test_parsers.py -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from funda import fetch, parsers, refs  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return json.load(f)


def search(name, page=1, row_parser=parsers.parse_listing_row):
    return parsers.parse_search(load(name)["responses"][0], page, row_parser)


# ---- values --------------------------------------------------------------------------

def test_numbers_follow_the_language():
    assert parsers.numbers("80 tot 203 m²") == [80, 203] and parsers.numbers("80 to 203 m²", "en") == [80, 203]
    assert parsers.first_number("€ 4.459") == 4459 and parsers.first_number("€ 4,459", "en") == 4459
    assert parsers.first_number("3.528") == 3528 and parsers.first_number("3,528", "en") == 3528
    assert parsers.first_number("1.238.500 m²") == 1238500 and parsers.first_number("104,5 m²") == 104.5
    assert parsers.number_range("€ 501.000 - € 1.225.000 v.o.n.") == (501000, 1225000)
    assert parsers.number_range("€ 501,000 - € 1,225,000 v.o.n.", "en") == (501000, 1225000)
    assert parsers.number_range("98 m²") == (98, 98) and parsers.number_range(None) == (None, None)
    assert parsers.first_number("") is None and parsers.first_number(True) is None and parsers.first_number(12) == 12


def test_small_helpers():
    assert parsers.snake("ExistingConstruction") == "existing_construction" and parsers.snake(None) is None
    assert parsers.spaced("NvmMakelaarEnTaxateur") == "Nvm Makelaar En Taxateur"
    assert parsers.text_date("October 30, 2026") == "2026-10-30" and parsers.text_date("30 oktober 2026") == "2026-10-30"
    assert parsers.text_date("3 weken") is None
    assert parsers.price_condition("€ 825.000 k.k.") == "kosten_koper"
    assert parsers.price_condition("€ 614,000 v.o.n.") == "vrij_op_naam"
    assert parsers.price_condition("€ 3.350 /mnd") == "per_month" and parsers.price_condition(None) is None


# ---- the listing search --------------------------------------------------------------

def test_search_page():
    page = search("search_buy_amsterdam.json")
    assert page["pagination"] == {"page": 1, "items_per_page": 15, "total_pages": 474, "total_count": 7110}
    assert len(page["results"]) == 15
    row = page["results"][0]
    assert row["id"] == 8246812 and row["title"] == "Bolestein 506" and row["property_type"] == "apartment"
    assert row["link"] == "https://www.funda.nl/detail/koop/amsterdam/appartement-bolestein-506/80055811/"
    assert row["status"] == "available" and row["offering_types"] == ["buy"] and row["construction_type"] == "resale"
    assert row["pricing"] == {"currency": "EUR", "sale_price": 700000, "sale_price_type": "regular",
                              "sale_price_condition": "kosten_koper", "rent_price": None, "rent_price_type": None,
                              "rent_price_condition": None}
    assert (row["living_area_m2"], row["rooms"], row["bedrooms"], row["energy_label"]) == (91, 3, 2, "D")
    assert row["published_at"] == "2026-11-27T19:10:15Z"
    assert row["photos"][0].startswith("https://cloud.funda.nl/tiara-media/") and len(row["photos"]) == 39
    assert row["address"]["postal_code"] == "1081EH" and row["address"]["district"] == "Buitenveldert-West"
    assert "amsterdam" in row["address"]["location_ids"]
    assert row["agents"][0] == {"id": 82109, "name": "Expat property",
                                "link": "https://www.funda.nl/makelaar/82109-expat-property/", "association": "MZV",
                                "logo": row["agents"][0]["logo"], "is_primary": True}
    assert row["project"] is None and "highlight_text" not in row
    assert all(r["id"] and r["link"] and r["address"]["city"] == "Amsterdam" for r in page["results"])


def test_search_rent_row_carries_both_prices_when_the_home_is_for_sale_too():
    rows = search("search_rent_amsterdam.json")["results"]
    both = next(r for r in rows if r["offering_types"] == ["buy", "rent"])
    assert both["pricing"]["sale_price"] and both["pricing"]["rent_price"]
    assert both["pricing"]["rent_price_condition"] == "per_month"
    assert all(r["pricing"]["rent_price"] for r in rows)


def test_search_sold_rows():
    rows = search("search_sold_amsterdam.json")["results"]
    assert rows and {r["status"] for r in rows} <= {"sold", "rented"}


def test_search_other_kinds_have_no_rooms_or_living_area():
    parking = search("search_parking_amsterdam.json")["results"]
    assert parking and all(r["property_type"] == "parking" and r["rooms"] is None and r["living_area_m2"] is None
                           for r in parking)
    kinds = {r["property_type"] for r in search("search_land_berth.json")["results"]}
    assert "land" in kinds
    land = next(r for r in search("search_land_berth.json")["results"] if r["property_type"] == "land")
    assert land["plot_area_m2"] and land["energy_label"] is None


def test_search_row_of_a_project_home_names_its_project():
    rows = search("search_rows_with_project.json")["results"]
    project = next(r["project"] for r in rows if r["project"])
    assert project["id"] and project["name"] and project["link"].startswith("https://www.funda.nl/detail/nieuwbouw/")


def test_search_open_house_and_contact_person():
    row = search("search_open_house.json")["results"][0]
    assert row["open_houses"][0] == {"date": "2026-12-04", "starts_at": "2026-12-04T13:45:00Z",
                                     "ends_at": "2026-12-04T14:45:00Z", "is_nvm_open_house_day": False}
    assert row["contact_people"][0]["name"] == "Michael Wielinga" and row["contact_people"][0]["agent_id"] == 24858


def test_search_empty_pages():
    assert search("search_no_result.json")["results"] == []
    assert search("search_no_result.json")["pagination"]["total_count"] == 0
    past = search("search_past_end.json", page=475)
    assert past["results"] == [] and past["pagination"]["total_count"] == 7110
    assert parsers.parse_search(None, 667)["results"] == []


def test_project_rows():
    page = search("search_projects_amsterdam.json", row_parser=parsers.parse_project_row)
    assert page["pagination"]["total_count"] == 72 and len(page["results"]) == 15
    row = page["results"][0]
    assert row["id"] == 8141789 and row["name"] == "Elzenhagen Zuidbuurt Parkvilla 15"
    assert row["link"].endswith("/project-elzenhagen-zuidbuurt-parkvilla-15/44596142/")
    assert row["pricing"]["sale_price"] == 501000 and row["pricing"]["sale_price_max"] == 1225000
    assert row["pricing"]["sale_price_condition"] == "vrij_op_naam"
    assert (row["living_area_m2_min"], row["living_area_m2_max"]) == (80, 203)
    assert row["phases"]["sale"] == {"from": "2026-09-21T22:00:00Z", "until": None}
    assert row["highlight_text"].startswith("Nog appartementen") and len(row["agents"]) == 2
    assert "energy_label" not in row          # every project row says "unknown": a project has no label of its own


# ---- locations -----------------------------------------------------------------------

def test_locations():
    rows = parsers.parse_locations(load("locations_amster.json"))
    assert len(rows) == 10
    assert rows[0] == {"id": "amsterdam", "name": "Amsterdam", "type": "city",
                       "parent": {"id": "provincie-noord-holland", "name": "Noord-Holland", "type": "province"},
                       "parents": [{"id": "gemeente-amsterdam", "name": "Amsterdam", "type": "municipality"},
                                   {"id": "provincie-noord-holland", "name": "Noord-Holland", "type": "province"}],
                       "latitude": 52.37343684554567, "longitude": 4.904525007531616}
    assert "gemeente-amsterdam" in parsers.location_ids(load("locations_amster.json"))
    assert parsers.parse_locations(load("locations_no_result.json")) == []


# ---- a listing -----------------------------------------------------------------------

def test_listing_for_sale():
    d = parsers.parse_listing(load("listing_buy_house_44683358.json"), load("contact_block_8238995.json"), "nl")
    assert d["id"] == 8238995 and d["title"] == "Het Binnen 3" and d["status"] == "available"
    assert d["link"] == "https://www.funda.nl/detail/koop/lienden/huis-het-binnen-3/17310621/"
    assert d["property_type"] == "house" and d["offering_types"] == ["buy"] and d["construction_type"] == "resale"
    assert d["published_date"] == "2026-11-20"
    assert d["pricing"] == {"currency": "EUR", "sale_price": 825000, "sale_price_text": "€ 825.000 k.k.",
                            "sale_price_condition": "kosten_koper", "rent_price": None, "rent_price_text": None,
                            "rent_price_condition": None, "price_per_m2": 4459, "is_auction": False}
    assert (d["living_area_m2"], d["plot_area_m2"], d["rooms"], d["bedrooms"]) == (185, 435, 8, 5)
    assert (d["energy_label"], d["year_built"], d["views"], d["saves"]) == ("A", 1987, 3528, 23)
    assert d["description"].startswith("Op zoek naar een royaal") and "<" not in d["description"]
    assert d["highlights"][0] == {"category": "sustainability_and_energy", "title": "Uitgebreid duurzaam pakket",
                                  "description": "28 zonnepanelen, hybride warmtepomp, thuisbatterij en isolatie."}
    assert d["characteristics"]["has_garden"] is True and d["characteristics"]["has_balcony"] is False
    assert d["characteristics"]["has_solar_panels"] is True
    assert d["transaction"] is None
    assert d["address"]["postal_code"] == "4033EN" and d["address"]["neighbourhood_id"] == "lienden/lienden"
    assert d["address"]["latitude"] == 51.945744
    assert [s["id"] for s in d["features"]][:3] == ["overdracht", "bouw", "afmetingen"]
    assert parsers.feature_value(d["features"], "bouw-bouwjaar") == "1987"
    assert parsers.feature_value(d["features"], "afmetingen-gebruiksoppervlakten-wonen") == "185 m²"   # a nested row
    media = d["media"]
    assert len(media["photos"]) == 66 and media["photos"][0] == "https://cloud.funda.nl/valentina_media/238/241/580.jpg"
    assert media["videos"][0]["link"].endswith("/manifest/video.m3u8")
    assert media["floor_plans"][0]["link"] == "https://www.funda.nl/detail/17310621/floorplan/1/"
    assert media["floor_plans"][0]["name"] == "Begane grond" and len(media["photos_360"]) == 19
    assert media["brochure"] == "https://cloud.funda.nl/valentina_media/238/368/517.pdf"
    assert d["agents"] == [{"id": 18060, "name": "Makelaarskantoor Budding BV",
                            "link": "https://www.funda.nl/makelaar/18060/", "association": "NVM",
                            "phone": "0344-641608", "logo": "https://cloud.funda.nl/valentina_media/208/638/848.jpg",
                            "banner": "https://cloud.funda.nl/valentina_media/232/844/053.jpg", "is_contactable": True,
                            "contact_person": {"name": "Ardie van Zoest",
                                               "photo": "https://cloud.funda.nl/valentina_media/178/231/792.jpg"}}]


def test_listing_in_english_reads_english_numbers():
    d = parsers.parse_listing(load("listing_buy_house_en_44683358.json"), None, "en")
    assert d["views"] == 3528 and d["pricing"]["price_per_m2"] == 4459 and d["pricing"]["sale_price"] == 825000
    assert d["features"][0]["name"] == "Transfer of ownership" or d["features"][0]["items"][0]["name"] == "Listed since"
    assert d["language"] == "en"
    # without a contact block the offices carry their numbers alone
    assert d["agents"] == [{"id": 18060, "name": None, "link": "https://www.funda.nl/makelaar/18060/",
                            "association": "NVM", "phone": None, "logo": None, "banner": None,
                            "is_contactable": None, "contact_person": None}]


def test_listing_for_rent():
    d = parsers.parse_listing(load("listing_rent_house_44678288.json"), None, "nl")
    assert d["offering_type"] == "rent" and d["offering_types"] == ["rent"]
    assert d["pricing"]["rent_price"] == 27000 and d["pricing"]["rent_price_condition"] == "per_month"
    assert d["pricing"]["sale_price"] is None and d["year_built"] is None      # the site wrote "vo", not a year
    assert d["media"]["virtual_tours"][0]["embed_link"] == "https://my.matterport.com/show/?m=puAPWTZ65Pq"
    assert d["characteristics"]["is_monument"] is True


def test_listing_for_sale_and_for_rent():
    d = parsers.parse_listing(load("listing_buy_or_rent_44697243.json"), None, "nl")
    assert d["offering_types"] == ["buy", "rent"]
    assert d["pricing"]["sale_price"] == 995000 and d["pricing"]["rent_price"] == 4250


@pytest.mark.parametrize("name, language, label, weeks", [
    ("listing_sold_44666530.json", "nl", "Verkocht", "3 weken"),
    ("listing_sold_en_44666530.json", "en", "Sold", "3 weeks"),
])
def test_listing_sold(name, language, label, weeks):
    d = parsers.parse_listing(load(name), load("contact_block_sold_8211177.json"), language)
    assert d["status"] == "sold" and d["is_sold_or_rented"] is True and d["labels"] == [label]
    assert d["transaction"] == {"listed_date": "2026-10-30", "date": "2026-11-23", "time_on_market": weeks}
    assert d["pricing"]["sale_price"] == 300000           # the last asking price: the site shows no sale price
    assert d["bedrooms"] is None and d["media"]["floor_plans"] == []
    assert d["agents"][0]["name"] == "B.V. Deltam Makelaardij o.g." and d["agents"][0]["contact_person"] is None


def test_listing_rented():
    d = parsers.parse_listing(load("listing_rented_44523457.json"), None, "nl")
    assert d["status"] == "rented" and d["transaction"]["date"] == "2026-11-26"


def test_listing_sparse_kinds():
    land = parsers.parse_listing(load("listing_land_44677508.json"), None, "nl")
    assert land["property_type"] == "land" and land["plot_area_m2"] == 3200 and land["living_area_m2"] is None
    assert land["construction_type"] is None and land["energy_label"] is None and land["bedrooms"] is None
    parking = parsers.parse_listing(load("listing_parking_80052192.json"), None, "nl")
    assert parking["property_type"] == "parking" and parking["views"] is None and parking["saves"] is None
    assert parking["highlights"] == [] and parking["pricing"]["sale_price"] == 30000
    assert len(parking["features"]) == 4


def test_listing_parser_survives_an_empty_record():
    d = parsers.parse_listing({}, None, "nl")
    assert d["id"] is None and d["features"] == [] and d["media"]["photos"] == [] and d["agents"] == []


def test_contacts():
    offices = parsers.parse_contacts(load("contact_block_project_8141789.json"))
    assert [o["id"] for o in offices] == [24697, 24587] and offices[1]["phone"] == "020-4357040"
    assert parsers.parse_contacts(load("contact_block_not_found.json")) == []
    assert parsers.parse_contacts(None) == []


# ---- a project -----------------------------------------------------------------------

def test_project():
    p = parsers.parse_project(load("project_44596142.json"), load("contact_block_project_8141789.json"), "nl")
    assert p["id"] == 8141789 and p["name"] == "Elzenhagen Zuidbuurt Parkvilla 15"
    assert p["link"].endswith("/detail/nieuwbouw/amsterdam/project-elzenhagen-zuidbuurt-parkvilla-15/44596142/")
    assert p["offering_type"] == "buy" and p["project_type"] == "new_construction"
    assert p["published_date"] == "2026-09-08" and p["sale_start_date"] == "2026-09-22" and p["phase"] == "In verkoop"
    assert p["pricing"] == {"currency": "EUR", "price_min": 501000, "price_max": 1225000,
                            "price_text": "€ 501.000 - € 1.225.000 v.o.n.", "price_condition": "vrij_op_naam"}
    assert (p["living_area_m2_min"], p["living_area_m2_max"], p["rooms_min"], p["rooms_max"]) == (80, 203, 1, 5)
    assert p["units"] == {"total": 26, "available": 12, "under_option": 7, "unavailable": 7, "expected": 0}
    assert p["website"] == "https://woneninelzenhagen.nl" and "utm_source=funda" in p["website_link"]
    assert p["address"]["postal_code"] == "1025WK" and p["address"]["neighbourhood_id"] == "amsterdam/elzenhagen-zuid"
    assert len(p["media"]["photos"]) == 12 and p["media"]["brochure"].endswith(".pdf")
    assert len(p["media"]["photos_360"]) == 6 and p["media"]["videos"][0]["link"].endswith("video.m3u8")
    assert len(p["house_types"]) == 5
    dara = p["house_types"][0]
    assert dara["name"] == "DARA" and (dara["price_min"], dara["price_max"]) == (614000, 663000)
    assert dara["units"]["total"] == 8 and len(dara["listings"]) == 8
    assert dara["listings"][0] == {"id": 8167062, "link": "https://www.funda.nl/detail/17249798/",
                                   "title": "DARA (Bouwnr. 55)", "status": "Beschikbaar", "is_available": True,
                                   "price": 614000, "price_text": "€ 614.000 v.o.n.", "living_area_m2": 98, "rooms": 4}
    assert [a["id"] for a in p["agents"]] == [24697, 24587]


def test_project_in_english():
    p = parsers.parse_project(load("project_en_44596142.json"), None, "en")
    assert p["pricing"]["price_max"] == 1225000 and p["living_area_m2_max"] == 203 and p["phase"] == "For sale"
    assert p["house_types"][0]["price_max"] == 663000 and p["agents"] == []


# ---- agents --------------------------------------------------------------------------

def test_agents_search():
    page = parsers.parse_agents_search(load("agents_search_amsterdam_by_reviews.json"), 1)
    assert page["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 40, "total_count": 391}
    assert page["search_area"]["id"] == "amsterdam" and page["search_area"]["type"] == "city"
    row = page["results"][0]
    assert row["id"] == 24002 and row["name"] == "Onkenhout Makelaars B.V." and row["rating"] == 10
    assert row["link"] == "https://www.funda.nl/makelaar/24002/" and row["reviews_count"] == 7
    assert row["address"] == {"street": "Pa Verkuijllaan", "house_number": "8", "city": "Badhoevedorp",
                              "latitude": 52.33666838802889, "longitude": 4.781630578427712}
    last = parsers.parse_agents_search(load("agents_search_amsterdam_last_page.json"), 40)
    assert len(last["results"]) == 1 and last["pagination"]["total_pages"] == 40


def test_agents_search_past_the_end_is_an_empty_page():
    message = load("agents_search_past_end.json")["message"]
    page = parsers.parse_agents_search(fetch.past_end_answer(message), 41)
    assert page["results"] == [] and page["pagination"]["total_count"] == 391
    assert page["pagination"]["total_pages"] == 40 and page["search_area"] is None


def test_agent():
    a = parsers.parse_agent(load("agent_24654.json"), load("agent_review_scores_24654.json"),
                            {"Sale": 29, "Buy": 12}, "nl")
    assert a["id"] == 24654 and a["name"] == "Scholten Makelaars" and a["association"] == "NVM"
    assert a["link"] == "https://www.funda.nl/makelaar/24654/"
    assert a["rating"] == {"average": 9.5, "reviews_count": 41, "best_rating": 10, "selectivity_percent": 65,
                           "reviews_by_type": {"sale": 29, "buy": 12}}
    assert a["website"] == "http://www.scholten.nl" and a["email"] == "makelaardij@scholten.nl"
    assert a["phone"] == "020-689 05 05" and a["whatsapp"] == "+31624107318"
    assert a["social"] == {"facebook": "https://www.facebook.com/ScholtenMakelaardij/?ref=page_internal",
                           "instagram": "https://www.instagram.com/scholten_makelaars/", "linkedin": None,
                           "twitter": None}
    assert a["address"] == {"street": "Willem de Zwijgerlaan", "house_number": "121", "house_number_suffix": "H",
                            "postal_code": "1056JK", "city": "Amsterdam", "location_id": "amsterdam"}
    assert a["description"].startswith("Thuis in Amsterdam") and "<" not in a["description"]
    assert a["services"] == ["Verkoop", "Verhuur", "Aankoop", "Taxaties"]
    assert a["certificates"] == [{"code": "NWWI", "name": "Nederlands Woning Waarde Instituut"}]
    assert a["employees"][0] == {"name": "Joost Scholten", "role": "Makelaar Directeur",
                                 "photo": "https://cloud.funda.nl/valentina_media/178/370/429.jpg"}
    assert a["opening_hours"][0] == {"day": "Monday", "is_by_appointment": False,
                                     "hours": [{"opens": "09:00", "closes": "17:00"}]}
    assert a["logo"] == "https://cloud.funda.nl/valentina_media/148/986/131.jpg" and len(a["photos"]) == 8
    assert parsers.office_uuid(load("agent_24654.json")) == "e39ede5c-7c8b-455e-8ccc-f2ddc395ebfc"
    # the keys of the website's contacts block, in the order the route closes it
    keys = list(a)
    assert keys.index("website") < keys.index("email") < keys.index("phone") < keys.index("social")


def test_agent_email_can_be_left_out():
    a = parsers.parse_agent(load("agent_24654.json"), None, None, "nl", with_email=False)
    assert a["email"] is None and a["phone"] == "020-689 05 05" and a["rating"] is None


def test_agent_sparse_and_english():
    a = parsers.parse_agent(load("agent_18060.json"), {}, {}, "nl")
    assert a["website"] == "https://www.buddingbv.nl" and a["whatsapp"] is None and a["specialties"] == []
    assert a["social"]["linkedin"] == "https://www.linkedin.com/company/17965983/admin/"
    assert a["employees"][1]["name"] == "Dian van Zoest" and a["rating"] is None
    en = parsers.parse_agent(load("agent_en_24654.json"), None, None, "en")
    assert en["services"][:2] == ["Sale", "Rental"] and en["slogan"] == "At home in Amsterdam"


def test_agent_listings():
    groups, counts = parsers.parse_agent_listings(load("agent_listings_18060.json"))
    assert counts == {"sold": 32, "for_sale": 18, "purchased": 4, "rented_out": 4, "for_rent": 1}
    sold = groups["sold"][0]
    assert sold == {"id": 7735684, "link": "https://www.funda.nl/detail/43180047/", "title": "Hoogendijkstraat 36",
                    "status": "sold", "price": 329000, "currency": "EUR", "price_type": "regular",
                    "price_condition": "kosten_koper", "published_at": "2025-09-29T11:51:40Z",
                    "transaction_date": "2025-10-22",
                    "photo": "https://cloud.funda.nl/valentina_media/218/067/118.jpg",
                    "address": {"street": "Hoogendijkstraat", "house_number": "36", "house_number_suffix": None,
                                "postal_code": "4005AT", "city": "Tiel", "latitude": 51.893112,
                                "longitude": 5.4415064}}
    assert groups["for_rent"][0]["price_condition"] == "per_month" and groups["for_rent"][0]["transaction_date"] is None
    assert parsers.parse_agent_listings(load("agent_listings_not_found.json")) == ({}, {})


def test_reviews():
    page = parsers.parse_reviews(load("agent_reviews_buy_24654.json"), 1, total_count=12, review_type="buy")
    assert page["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": 3, "total_count": 12}
    first = page["results"][0]
    assert first == {"id": "9655e790-353a-4220-baf6-26c2f4b5e0db", "date": "2026-10-09", "type": "buy",
                     "reviewer_name": "Olga Zhuravleva", "is_anonymous": False, "address": None,
                     "listing_id": 8079660, "is_recommended": True,
                     "rating": {"average": 10, "expertise": 10, "local_market_knowledge": 10,
                                "price_and_quality": 10, "service_and_guidance": 10, "best_rating": 10},
                     "text": first["text"],
                     "reply": {"date": "2026-10-09",
                               "text": "Dank jullie wel Olga & Massimo voor deze mooie beoordeling!"}}
    anonymous = page["results"][1]
    assert anonymous["is_anonymous"] is True and anonymous["reviewer_name"] is None
    assert anonymous["address"] == "Ookmeerweg 7 C" and anonymous["reply"] is None
    sale = parsers.parse_reviews(load("agent_reviews_sale_24654.json"), 1, total_count=29, review_type="sale")
    assert sale["results"][0]["type"] == "sale" and sale["results"][0]["rating"]["average"] == 10
    rent_out = parsers.parse_reviews(load("agent_reviews_rent_out_24605.json"), 1, total_count=1)
    assert rent_out["results"][0]["type"] == "rent_out"


def test_reviews_empty_pages():
    past = parsers.parse_reviews(load("agent_reviews_past_end.json"), 7, total_count=29, review_type="sale")
    assert past["results"] == [] and past["pagination"]["total_count"] == 29
    none = parsers.parse_reviews(None, 1, total_count=0, review_type="buy")
    assert none == {"results": [], "pagination": {"page": 1, "items_per_page": 100, "total_pages": 0,
                                                  "total_count": 0}}


def test_rating_of_an_office_without_reviews():
    assert parsers.parse_rating(None, None) is None and parsers.parse_rating({}, {}) is None
    assert parsers.parse_rating(None, load("agent_review_counts_24605.json"))["reviews_by_type"] == {
        "buy": 9, "sale": 128, "rent_out": 1}


# ---- neighbourhoods ------------------------------------------------------------------

def test_neighbourhood():
    assert parsers.parse_neighbourhood(load("neighbourhood_lienden.json"), "lienden/lienden") == {
        "id": "lienden/lienden", "name": "Lienden", "city": "Lienden", "inhabitants": 3555,
        "families_with_children_percent": 38.62, "average_asking_price_per_m2": 4475, "currency": "EUR"}
    sparse = parsers.parse_neighbourhood(load("neighbourhood_elzenhagen_zuid.json"), "amsterdam/elzenhagen-zuid")
    assert sparse["average_asking_price_per_m2"] is None and sparse["inhabitants"] == 1830


# ---- the transport's reading of the site's answers -----------------------------------

def test_search_errors_inside_a_200():
    too_deep = load("search_too_deep.json")["responses"][0]["error"]
    assert fetch._search_error(too_deep, "search") is None            # a page past row 10,000: an empty page
    unknown_shape = load("search_unknown_radius_shape.json")["responses"][0]["error"]
    with pytest.raises(fetch.FundaNotFound):
        fetch._search_error(unknown_shape, "search")
    with pytest.raises(fetch.FundaUpstreamError):
        fetch._search_error({"type": "search_phase_execution_exception", "reason": "all shards failed"}, "search")


def test_search_body_is_two_lines():
    body = fetch.search_body({"offering_type": "buy", "page": {"from": 0}}, "20260227")
    lines = body.split("\n")
    assert body.endswith("\n") and len(lines) == 3
    assert json.loads(lines[0]) == {"index": "listings-wonen-searcher-alias-prod"}
    assert json.loads(lines[1]) == {"id": "search_result_20260227",
                                    "params": {"offering_type": "buy", "page": {"from": 0}}}


def test_query_version_is_read_from_the_page_config():
    page = 'openSearch:{url:"https://listing-search-wonen.funda.nl",geoIndex:"geo-wonen-alias-prod",queryVersion:"20260301"}'
    assert fetch.parse_query_version(page) == "20260301"
    assert fetch.parse_query_version("<html></html>") is None and fetch.parse_query_version(None) is None


def test_stale_template_answers_are_json_errors():
    assert load("search_stale_template.json") == {"error": "Invalid argument", "status": 400}
    assert "unable to find script" in load("locations_stale_template.json")["error"]


def test_photo_links_have_two_forms():
    assert refs.photo_link("238/241/580") == "https://cloud.funda.nl/valentina_media/238/241/580.jpg"
    assert refs.photo_link("tiara-media/a/b") == "https://cloud.funda.nl/tiara-media/a/b"
    assert refs.photo_link(None) is None and refs.photo_link("") is None
