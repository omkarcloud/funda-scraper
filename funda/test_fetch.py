"""Offline tests for funda/fetch.py: how each upstream answer is read
(the session is a stub that plays back the fixtures).

    python -m pytest funda/test_fetch.py -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from funda import fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


class Answer:
    def __init__(self, status=200, text="", content_type="application/json"):
        self.status_code = status
        self.text = text
        self.content = text.encode("utf-8")
        self.headers = {"content-type": content_type}

    def json(self):
        return json.loads(self.text)


class Session:
    """Plays back a list of answers and keeps what was sent."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.sent = []

    def _next(self, method, url, **kw):
        self.sent.append({"method": method, "url": url, **kw})
        return self.answers.pop(0)

    def get(self, url, **kw):
        return self._next("GET", url, **kw)

    def post(self, url, **kw):
        return self._next("POST", url, **kw)

    def close(self):
        pass


@pytest.fixture
def play(monkeypatch):
    monkeypatch.setattr(fetch.config, "MAX_RETRIES", 2, raising=False)
    monkeypatch.setattr(fetch.config, "RETRY_BACKOFF", 0, raising=False)
    monkeypatch.setattr(fetch, "_drop_session", lambda: None)
    fetch._versions.reset()

    def start(*answers):
        session = Session(answers)
        monkeypatch.setattr(fetch, "_session", lambda: session)
        return session
    yield start
    fetch._versions.reset()


# ---- the search service --------------------------------------------------------------

def test_search_sends_the_apps_headers_and_the_two_lines(play):
    session = play(Answer(text=raw("search_buy_amsterdam.json")))
    response = fetch.fetch_search({"offering_type": "buy", "page": {"from": 0}})
    assert response["hits"]["total"]["value"] == 7110
    sent = session.sent[0]
    assert sent["url"] == "https://listing-search-wonen.funda.nl/_msearch/template"
    assert sent["headers"]["user-agent"].startswith("Dart/") and sent["headers"]["x-funda-app-platform"] == "android"
    assert sent["data"] == fetch.search_body({"offering_type": "buy", "page": {"from": 0}},
                                             fetch.config.FUNDA_QUERY_VERSION)


def test_search_past_the_sites_depth_is_no_page(play):
    play(Answer(text=raw("search_too_deep.json")))
    assert fetch.fetch_search({"page": {"from": 9990}}) is None


def test_search_with_an_unknown_radius_shape_is_not_found(play):
    play(Answer(text=raw("search_unknown_radius_shape.json")))
    with pytest.raises(fetch.FundaNotFound):
        fetch.fetch_search({"radius_search": {"id": "zzzqqq-0"}})


def test_a_stale_template_version_is_read_again_from_the_home_page(play):
    home = '<script>window.__NUXT__={config:{public:{openSearch:{queryVersion:"20270101"}}}}</script>'
    session = play(Answer(400, raw("search_stale_template.json")), Answer(text=home, content_type="text/html"),
                   Answer(text=raw("search_buy_amsterdam.json")))
    assert fetch.fetch_search({"page": {"from": 0}})["hits"]["total"]["value"] == 7110
    assert [s["url"] for s in session.sent] == ["https://listing-search-wonen.funda.nl/_msearch/template",
                                                "https://www.funda.nl/",
                                                "https://listing-search-wonen.funda.nl/_msearch/template"]
    assert '"search_result_20270101"' in session.sent[2]["data"]


def test_a_stale_location_template_is_read_again_too(play):
    home = 'openSearch:{geoIndex:"geo-wonen-alias-prod",queryVersion:"20270101"}'
    session = play(Answer(404, raw("locations_stale_template.json")), Answer(text=home, content_type="text/html"),
                   Answer(text=raw("locations_amster.json")))
    assert len(fetch.fetch_locations("amster")["hits"]["hits"]) == 10
    assert json.loads(session.sent[2]["data"])["id"] == "searchbox_20270101"
    assert json.loads(session.sent[2]["data"])["params"]["area_types"] == fetch.AREA_TYPES


def test_a_refused_search_is_blocked_and_retried(play):
    session = play(Answer(403, "<HTML><TITLE>Access Denied</TITLE></HTML>", "text/html"),
                   Answer(text=raw("search_no_result.json")))
    assert fetch.fetch_search({"page": {"from": 0}})["hits"]["hits"] == []
    assert len(session.sent) == 2
    play(Answer(403, "Access Denied", "text/html"), Answer(403, "Access Denied", "text/html"))
    with pytest.raises(fetch.FundaBlocked):
        fetch.fetch_search({"page": {"from": 0}})


# ---- listings and projects -----------------------------------------------------------

def test_listing_tries_the_other_id_path_after_a_404(play):
    session = play(Answer(404, ""), Answer(text=raw("listing_buy_house_44683358.json")))
    record = fetch.fetch_listing("8238995", "nl", ("tiny", "global"))
    assert record["Identifiers"]["GlobalId"] == 8238995
    assert [s["url"] for s in session.sent] == [
        "https://listing-detail-page.funda.io/api/v4/listing/object/nl/tinyId/8238995",
        "https://listing-detail-page.funda.io/api/v4/listing/object/nl/8238995"]


def test_listing_unknown_and_project_numbers(play):
    play(Answer(404, ""), Answer(404, ""))
    with pytest.raises(fetch.FundaNotFound) as e:
        fetch.fetch_listing("99999999", "nl", ("tiny", "global"))
    assert "listing 99999999 not found" in str(e.value)
    play(Answer(204, ""), Answer(404, ""))
    with pytest.raises(fetch.FundaNotFound) as e:
        fetch.fetch_listing("44596142", "nl", ("tiny", "global"))
    assert "/projects/details" in str(e.value)
    play(Answer(400, ""), Answer(400, ""))
    with pytest.raises(fetch.FundaNotFound):
        fetch.fetch_listing("123456", "nl", ("global", "tiny"))


def test_project_and_its_not_found(play):
    session = play(Answer(text=raw("project_44596142.json")))
    assert fetch.fetch_project("44596142", "en", ("tiny", "global"))["identifiers"]["globalId"] == 8141789
    assert session.sent[0]["url"] == "https://project-detail-page.funda.io/api/v1/project/en/tinyId/44596142"
    play(Answer(404, ""), Answer(404, ""))
    with pytest.raises(fetch.FundaNotFound):
        fetch.fetch_project("44683358", "nl", ("tiny", "global"))


def test_contact_block_missing_is_none(play):
    play(Answer(404, raw("contact_block_not_found.json")))
    assert fetch.fetch_contact_block(999999999) is None
    session = play(Answer(text=raw("contact_block_8238995.json")))
    assert fetch.fetch_contact_block(8238995)["listingId"] == 8238995
    assert session.sent[0]["headers"]["origin"] == "https://www.funda.nl"


# ---- agents --------------------------------------------------------------------------

def test_agent_unknown_is_an_empty_204(play):
    play(Answer(204, ""))
    with pytest.raises(fetch.FundaNotFound):
        fetch.fetch_agent("99999999", "nl")
    play(Answer(text=raw("agent_24654.json")))
    assert fetch.fetch_agent("24654", "nl")["officeId"]["officeNumber"] == 24654


def test_agent_listings_of_an_unknown_office_have_no_groups(play):
    play(Answer(text=raw("agent_listings_not_found.json")))
    assert fetch.fetch_agent_listings("99999999") == {"offering": []}


def test_reviews_and_scores_missing_are_none(play):
    play(Answer(404, raw("agent_reviews_not_found.json")))
    assert fetch.fetch_reviews("99999999", "Sale", 1, 100) is None
    play(Answer(404, raw("agent_review_scores_not_found.json")))
    assert fetch.fetch_review_scores("99999999") is None
    session = play(Answer(text=raw("agent_reviews_sale_24654.json")))
    assert len(fetch.fetch_reviews("24654", "Sale", 1, 100)["reviews"]) == 5
    assert session.sent[0]["params"] == {"website": "Wonen", "officeIds": "24654", "transactionType": "Sale",
                                         "page": 1, "pageSize": 100}


def test_agents_search_answers(play):
    session = play(Answer(text=raw("agents_search_amsterdam_by_reviews.json")))
    assert fetch.fetch_agents_search("verkoop", "amsterdam", "reviews", 1)["totalElements"] == 391
    assert json.loads(session.sent[0]["data"]) == {"service": "verkoop", "geoIdentifier": "amsterdam",
                                                   "sortBy": "reviews", "page": 0}
    play(Answer(400, raw("agents_search_past_end.json")))
    assert fetch.fetch_agents_search("verkoop", "amsterdam", "relevance", 41) == {"data": {"agents": []},
                                                                                 "totalElements": 391}
    play(Answer(404, raw("agents_search_unknown_location.json")))
    with pytest.raises(fetch.FundaNotFound) as e:
        fetch.fetch_agents_search("verkoop", "zzzqqqxxx", "relevance", 1)
    assert "city" in str(e.value)
    play(Answer(400, raw("agents_search_bad_request.json")))
    with pytest.raises(fetch.FundaBadRequest):
        fetch.fetch_agents_search("bogus", "amsterdam", "relevance", 1)


def test_neighbourhood_unknown_is_an_empty_204(play):
    play(Answer(204, ""))
    with pytest.raises(fetch.FundaNotFound):
        fetch.fetch_neighbourhood("amsterdam/zzzqqq")
    play(Answer(text=raw("neighbourhood_lienden.json")))
    assert fetch.fetch_neighbourhood("lienden/lienden")["inhabitants"] == 3555
