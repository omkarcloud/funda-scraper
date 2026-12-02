"""Marshmallow request schemas for every /funda/* route.

ONE param per input (never a sibling `url` / `id` pair):

    listing        a listing id (8238995), the number of a listing link
                   (44683358) OR a funda.nl listing link
    project        the same three forms for a new-build project
    agent          an office number (24654) OR a funda.nl office link
    location       the site's area key (amsterdam, 1011ab,
                   amsterdam/wijk-jordaan, provincie-noord-holland);
                   the listing and project searches take up to 10,
                   comma-separated
    neighbourhood  city/neighbourhood (amsterdam/elzenhagen-zuid)

Every filter value is one the site's own search offers; a value it does
not have is a 400 here, never an unfiltered answer. The site serves 15
listings a page and stops at page 666.
"""
from marshmallow import ValidationError, validates_schema

from funda import refs
from schema_fields import (BaseSchema, ChoiceField, CommaListField, PageField, PositiveInt, QueryField, RefField,
                           StrippedString)

MAX_KEYWORDS = 5
MAX_KEYWORD_LENGTH = 60
MAX_AGENT_PAGES = 1000
MAX_REVIEW_PAGES = 1000
MAX_AMOUNT = 100_000_000
MAX_AREA = 10_000_000


class ListingRefField(RefField):
    resolver = staticmethod(refs.resolve_listing)


class ProjectRefField(RefField):
    resolver = staticmethod(refs.resolve_project)


class AgentRefField(RefField):
    resolver = staticmethod(refs.resolve_agent)


class LocationsField(RefField):
    """'amsterdam, rotterdam' -> the area keys, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_locations)


class LocationField(RefField):
    resolver = staticmethod(refs.resolve_location)


class NeighbourhoodRefField(RefField):
    resolver = staticmethod(refs.resolve_neighbourhood)


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


class KeywordsField(StrippedString):
    """'gracht, dakterras' -> ['gracht', 'dakterras']: words a listing's text must all hold."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        words = []
        for part in value.split(","):
            word = part.strip()
            if not word:
                continue
            if len(word) > MAX_KEYWORD_LENGTH or any(c in word for c in '()"\\'):
                raise ValidationError(f"A keyword is at most {MAX_KEYWORD_LENGTH} characters, without brackets "
                                      "or quotes.")
            if word.lower() not in [w.lower() for w in words]:
                words.append(word)
        if len(words) > MAX_KEYWORDS:
            raise ValidationError(f"At most {MAX_KEYWORDS} keywords.")
        return words or None


def _choices(values, what, **kwargs):
    return CommaListField(allowed=values, upper=False, max_items=len(values), metadata={
        "description": f"{what}, comma-separated. One or more of: {', '.join(values)}."}, **kwargs)


def _minimum(what, max_value=MAX_AREA):
    return PositiveInt(max_value=max_value, metadata={"description": f"Smallest {what}."})


def _maximum(what, max_value=MAX_AREA):
    return PositiveInt(max_value=max_value, metadata={"description": f"Largest {what}."})


def _check_ranges(data, *names):
    for name in names:
        low, high = data.get(f"min_{name}"), data.get(f"max_{name}")
        if low is not None and high is not None and low > high:
            raise ValidationError(f"min_{name} must not be above max_{name}.", f"min_{name}")


_LOCATION_TEXT = ("Where to search: a funda area key (amsterdam, den-haag, 1011 or 1011ab, provincie-noord-holland, "
                  "gemeente-amsterdam, amsterdam/wijk-jordaan, amsterdam/elzenhagen-zuid, "
                  "amsterdam/straat-prinsengracht), as /locations/search returns it. Up to 10, "
                  "comma-separated. Left out: the whole of the Netherlands.")
_LANGUAGE = {"description": "Language of the labels and texts the site translates: en (default) or nl. "
                            "A description stays in the language its agent wrote it in."}


class ListingsSearchSchema(BaseSchema):
    location = LocationsField(required=False, load_default=None, metadata={"description": _LOCATION_TEXT})
    radius_km = ChoiceField(refs.RADIUS_KM, metadata={
        "description": "Also search this many kilometres around the location (one location only): "
                       "1, 2, 5, 10, 15, 30 or 50."})
    offering_type = DefaultedChoice(refs.OFFERING_TYPES, load_default="buy", metadata={
        "description": "Homes for sale (buy, the default) or for rent (rent)."})
    min_price = _minimum("price in euros (the asking price, or the monthly rent with offering_type=rent)", MAX_AMOUNT)
    max_price = _maximum("price in euros (the asking price, or the monthly rent with offering_type=rent)", MAX_AMOUNT)
    property_type = _choices(refs.PROPERTY_TYPES, "Kind of property")
    house_type = _choices(refs.HOUSE_TYPES, "Kind of house (searches houses)")
    house_orientation = _choices(refs.HOUSE_ORIENTATIONS, "How a house stands to its neighbours (searches houses)")
    apartment_type = _choices(refs.APARTMENT_TYPES, "Kind of apartment (searches apartments)")
    apartment_orientation = _choices(refs.APARTMENT_ORIENTATIONS, "Apartment building form (searches apartments)")
    parking_type = _choices(refs.PARKING_TYPES, "Kind of parking place (searches parking places)")
    construction_type = _choices(refs.CONSTRUCTION_TYPES, "New-build or existing homes")
    availability = _choices(refs.AVAILABILITY, "Availability (available and negotiations when left out; "
                                               "unavailable lists sold and rented homes)")
    listed_within_days = ChoiceField(refs.LISTED_WITHIN_DAYS, metadata={
        "description": "Only homes listed in the last 1, 3, 5, 10 or 30 days."})
    min_floor_area = _minimum("living area in m²")
    max_floor_area = _maximum("living area in m²")
    min_plot_area = _minimum("plot area in m²")
    max_plot_area = _maximum("plot area in m²")
    min_rooms = _minimum("number of rooms", 100)
    max_rooms = _maximum("number of rooms", 100)
    min_bedrooms = _minimum("number of bedrooms", 100)
    max_bedrooms = _maximum("number of bedrooms", 100)
    min_bathrooms = _minimum("number of bathrooms", 100)
    max_bathrooms = _maximum("number of bathrooms", 100)
    keywords = KeywordsField(metadata={
        "description": "Words the listing's text must all hold, comma-separated (gracht, dakterras). Up to 5."})
    energy_label = _choices(refs.ENERGY_LABELS, "Energy label")
    exterior_space = _choices(refs.EXTERIOR_SPACES, "Outdoor space")
    garden_orientation = _choices(refs.GARDEN_ORIENTATIONS, "Which way the garden faces")
    min_garden_size = _minimum("garden in m²")
    zoning = _choices(refs.ZONINGS, "Residential homes (the default) or recreational homes")
    construction_period = _choices(refs.CONSTRUCTION_PERIODS, "When the home was built")
    surrounding = _choices(refs.SURROUNDINGS, "Location of the home")
    parking_facility = _choices(refs.PARKING_FACILITIES, "Parking at the home")
    garage_type = _choices(refs.GARAGE_TYPES, "Kind of garage")
    min_garage_capacity = _minimum("number of cars the garage holds", 100)
    accessibility = _choices(refs.ACCESSIBILITY, "Accessibility")
    amenities = _choices(refs.AMENITIES, "Amenities")
    open_house = ChoiceField(refs.OPEN_HOUSE, metadata={
        "description": "Only homes with an open house: all (any planned), coming_weekend or today."})
    rental_agreement = _choices(refs.RENTAL_AGREEMENTS, "Rental agreement (with offering_type=rent)")
    renting_condition = _choices(refs.RENTING_CONDITIONS, "Rental condition (with offering_type=rent)")
    agent = AgentRefField(required=False, load_default=None, metadata={
        "description": "Only the listings of one estate agent: its office number (24654) or its funda.nl link."})
    sort = DefaultedChoice(list(refs.SORTS), load_default="relevance", metadata={
        "description": "Order of the results: relevance (default), newest, oldest, price_asc, price_desc, "
                       "floor_area_desc, plot_area_desc, city_asc, postal_code_asc."})
    page = PageField(max_page=refs.MAX_SEARCH_PAGE, metadata={
        "description": "Page of 15 results, from 1. The site serves 666 pages of one search at most."})

    @validates_schema
    def _check(self, data, **kwargs):
        _check_ranges(data, "price", "floor_area", "plot_area", "rooms", "bedrooms", "bathrooms")
        locations = data.get("location") or []
        if data.get("radius_km") and len(locations) != 1:
            raise ValidationError("radius_km needs exactly one location.", "radius_km")
        if data.get("radius_km") and locations == ["nl"]:
            raise ValidationError("radius_km needs a place, not the whole country.", "radius_km")
        if data.get("offering_type") != "rent":
            for name in ("rental_agreement", "renting_condition"):
                if data.get(name):
                    raise ValidationError(f"{name} needs offering_type=rent.", name)


class ListingDetailsSchema(BaseSchema):
    listing = ListingRefField(metadata={
        "description": "A funda listing: its id (8238995), the number in its link (44683358) or its funda.nl "
                       "link (https://www.funda.nl/detail/koop/lienden/huis-het-binnen-3/44683358/)."})
    language = DefaultedChoice(refs.LANGUAGES, load_default="en", metadata=_LANGUAGE)


class ProjectsSearchSchema(BaseSchema):
    location = LocationsField(required=False, load_default=None, metadata={"description": _LOCATION_TEXT})
    radius_km = ChoiceField(refs.RADIUS_KM, metadata={
        "description": "Also search this many kilometres around the location (one location only): "
                       "1, 2, 5, 10, 15, 30 or 50."})
    offering_type = DefaultedChoice(refs.OFFERING_TYPES, load_default="buy", metadata={
        "description": "New-build projects for sale (buy, the default) or for rent (rent)."})
    phase = ChoiceField(refs.PROJECT_PHASES, metadata={
        "description": "Only projects in one phase: in_preparation, pre_registration_started, sale_started, "
                       "construction_started or delivery_started."})
    min_price = _minimum("price in euros: projects with a home at or above it", MAX_AMOUNT)
    max_price = _maximum("price in euros: projects with a home at or below it", MAX_AMOUNT)
    sort = DefaultedChoice(list(refs.PROJECT_SORTS), load_default="relevance", metadata={
        "description": "Order of the results: relevance (default), newest or oldest."})
    page = PageField(max_page=refs.MAX_SEARCH_PAGE, metadata={
        "description": "Page of 15 results, from 1."})

    @validates_schema
    def _check(self, data, **kwargs):
        _check_ranges(data, "price")
        locations = data.get("location") or []
        if data.get("radius_km") and (len(locations) != 1 or locations == ["nl"]):
            raise ValidationError("radius_km needs exactly one location.", "radius_km")


class ProjectDetailsSchema(BaseSchema):
    project = ProjectRefField(metadata={
        "description": "A funda new-build project: its id (8141789), the number in its link (44596142) or its "
                       "funda.nl link."})
    language = DefaultedChoice(refs.LANGUAGES, load_default="en", metadata=_LANGUAGE)


class AgentsSearchSchema(BaseSchema):
    location = LocationField(metadata={
        "description": "Where the agents work: a city (amsterdam), a municipality (gemeente-amsterdam) or a "
                       "province (provincie-noord-holland), as /locations/search returns it."})
    service = DefaultedChoice(refs.AGENT_SERVICES, load_default="verkoop", metadata={
        "description": "What the agent does for you: sell (default), buy or rent_out."})
    sort = DefaultedChoice(refs.AGENT_SORTS, load_default="relevance", metadata={
        "description": "Order of the results: relevance (default), reviews or transactions."})
    page = PageField(max_page=MAX_AGENT_PAGES, metadata={"description": "Page of 10 agents, from 1."})


class AgentDetailsSchema(BaseSchema):
    agent = AgentRefField(metadata={
        "description": "An estate agent's office: its number (24654) or its funda.nl link "
                       "(https://www.funda.nl/makelaar/24654-scholten-makelaars/)."})
    language = DefaultedChoice(refs.LANGUAGES, load_default="en", metadata=_LANGUAGE)


class AgentListingsSchema(BaseSchema):
    agent = AgentRefField(metadata={
        "description": "An estate agent's office: its number (24654) or its funda.nl link."})
    status = DefaultedChoice(list(refs.LISTING_STATUSES), load_default="for_sale", metadata={
        "description": "Which of the office's listings: for_sale (default), for_rent, sold, rented_out or "
                       "purchased (homes it bought for its clients)."})
    page = PageField(max_page=1000, metadata={"description": "Page of 100 listings, from 1."})


class AgentReviewsSchema(BaseSchema):
    agent = AgentRefField(metadata={
        "description": "An estate agent's office: its number (24654) or its funda.nl link."})
    type = DefaultedChoice(list(refs.REVIEW_TYPES), load_default="sale", metadata={
        "description": "Reviews by what the agent did for the reviewer: sale (sold their home, the default), "
                       "buy (bought one for them) or rent_out."})
    page = PageField(max_page=MAX_REVIEW_PAGES, metadata={"description": "Page of 100 reviews, newest first, from 1."})


class LocationsSearchSchema(BaseSchema):
    query = QueryField(max_length=100, metadata={
        "description": "The start of a place name, a street or a postcode (amster, jordaan, 1011)."})


class NeighbourhoodSchema(BaseSchema):
    neighbourhood = NeighbourhoodRefField(metadata={
        "description": "A neighbourhood as city/neighbourhood (amsterdam/elzenhagen-zuid): the "
                       "`neighbourhood_id` of a listing."})
