"""Raw JSON -> clean dicts for every /funda/* endpoint. Pure functions, no
I/O; every parser tolerates a missing or null field (a partial answer
gives a partial result).

The fixtures in fixtures/ are the site's own answers, untrimmed, taken on
2026-11-28 and 2026-12-02.

What the site writes, and what comes out:
  * prices are whole euros. A search row holds them as a list ([700000],
    or [501000, 1225000] for a project's range); a detail record as a
    number next to the text the page shows ("€ 825.000 k.k."). k.k.
    (kosten koper: the buyer pays the transfer costs) and v.o.n. (vrij op
    naam: they are included) come out as the site's own tokens,
    kosten_koper and vrij_op_naam.
  * numbers inside texts follow the language asked for: "3.528" views in
    Dutch, "3,528" in English.
  * a search row's publish date carries its offset and comes out in UTC;
    a detail record's dates are calendar days.
  * one listing has three numbers (refs.py): `id` is the one every data
    call carries, `link` holds the page's own.
"""
import math
import re

from funda import refs
from scraper_utils.dates import dutch_date, iso_date, iso_day, iso_utc
from scraper_utils.links import website_of
from scraper_utils.text import clean, html_to_text, multiline
from scraper_utils.values import as_dict, as_list, bool_or_none, g, number, to_int

CURRENCY = "EUR"

_NUMBER_NL = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?")
_NUMBER_EN = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

_PRICE_CONDITIONS = (("k.k.", "kosten_koper"), ("kosten koper", "kosten_koper"), ("v.o.n.", "vrij_op_naam"),
                     ("vrij op naam", "vrij_op_naam"), ("/mnd", "per_month"), ("per maand", "per_month"),
                     ("/mo", "per_month"), ("per month", "per_month"), ("/jr", "per_year"), ("per jaar", "per_year"),
                     ("per year", "per_year"))
_PROPERTY_TYPES = {"House": "house", "Apartment": "apartment", "BuildingPlot": "land", "Parking": "parking"}
_OFFERING_TYPES = {"Sale": "buy", "Rental": "rent", "Rent": "rent"}
_CONSTRUCTION_TYPES = {"ExistingConstruction": "resale", "NewConstruction": "newly_built"}
_TARGETING_FLAGS = (
    ("has_garden", "tuin"), ("has_balcony", "balkon"), ("has_roof_terrace", "dakterras"),
    ("has_solar_panels", "zonnepanelen"), ("has_heat_pump", "warmtepomp"),
    ("has_parking_on_private_property", "parkeergelegenheidopeigenterrein"),
    ("has_parking_on_enclosed_property", "parkeergelegenheidopafgeslotenterrein"),
    ("is_energy_efficient", "energiezuinig"), ("is_fixer_upper", "kluswoning"),
    ("is_monument", "monumentalestatus"), ("is_national_monument", "rijksmonument"),
    ("has_open_house", "openhuis"),
)


# ---- values --------------------------------------------------------------------------

def numbers(value, language="nl"):
    """Every number inside a text, read the way the language writes it:
    '80 tot 203 m²' -> [80, 203]; '€ 4.459' (nl) -> [4459]; '€ 825,000'
    (en) -> [825000]. A number passes through; [] for None and junk."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float)):
        return [number(value)]
    out = []
    for token in (_NUMBER_EN if language == "en" else _NUMBER_NL).findall(str(value)):
        token = token.replace(",", "") if language == "en" else token.replace(".", "").replace(",", ".")
        parsed = number(token)
        if parsed is not None:
            out.append(parsed)
    return out


def first_number(value, language="nl"):
    found = numbers(value, language)
    return found[0] if found else None


def number_range(value, language="nl"):
    """'80 tot 203 m²' -> (80, 203); '98 m²' -> (98, 98); nothing -> (None, None)."""
    found = numbers(value, language)
    if not found:
        return None, None
    return found[0], found[-1]


def snake(value):
    """'ExistingConstruction' -> 'existing_construction'; None for None / ''."""
    value = clean(value)
    if not value:
        return None
    return re.sub(r"[^a-z0-9]+", "_", _CAMEL.sub("_", value).lower()).strip("_") or None


def spaced(value):
    """'NvmMakelaarEnTaxateur' -> 'Nvm Makelaar En Taxateur'."""
    value = clean(value)
    return _CAMEL.sub(" ", value) if value else None


def text_date(value):
    """'October 30, 2026' / '30 oktober 2026' / '2026-10-30T…' -> '2026-10-30'."""
    return iso_date(value) or dutch_date(value)


def price_condition(text):
    """The condition a shown price ends with ('€ 825.000 k.k.' -> 'kosten_koper')."""
    lowered = (clean(text) or "").lower()
    for marker, token in _PRICE_CONDITIONS:
        if marker in lowered:
            return token
    return None


def _positive(value):
    value = number(value)
    return value if value else None


def _first(value):
    """A search row writes most numbers as a one-item list."""
    items = as_list(value)
    return items[0] if items else (value if isinstance(value, (int, float)) and not isinstance(value, bool) else None)


def _energy_label(value):
    value = clean(value)
    return None if not value or value.lower() == "unknown" else value.upper()


def _total_pages(total, size, cap=None):
    pages = math.ceil(total / size) if total and size else 0
    return min(pages, cap) if cap else pages


def _photos(ids):
    return [link for link in (refs.photo_link(i) for i in as_list(ids)) if link]


def _sized_link(value):
    """'https://…/131.jpg?options=fit=scale-down,width=720 720w' -> 'https://…/131.jpg'
    (the first link of an image-set text, without its size options)."""
    value = clean(value)
    if not value:
        return None
    return value.split(",https://")[0].split(" ")[0].split("?")[0] or None


# ---- the listing search --------------------------------------------------------------

def _row_address(address):
    address = as_dict(address)
    street = clean(address.get("street_name"))
    house_number = clean(address.get("house_number"))
    suffix = clean(address.get("house_number_suffix"))
    title = " ".join(p for p in (street, house_number, suffix) if p) or None
    return title, {
        "street": street,
        "house_number": house_number,
        "house_number_suffix": suffix,
        "postal_code": clean(address.get("postal_code")),
        "city": clean(address.get("city")),
        "municipality": clean(address.get("municipality")),
        "province": clean(address.get("province")),
        "neighbourhood": clean(address.get("neighbourhood")),
        "district": clean(address.get("wijk")),
        "country": clean(address.get("country")),
        "is_registered_address": bool_or_none(address.get("is_bag_address")),
        "location_ids": [i for i in as_list(address.get("identifiers")) if isinstance(i, str)],
    }


def _row_agents(agents):
    out = []
    for agent in as_list(agents):
        if not isinstance(agent, dict):
            continue
        out.append({
            "id": to_int(agent.get("id")),
            "name": clean(agent.get("name")),
            "link": refs.absolute(agent.get("relative_url")),
            "association": clean(agent.get("association")),
            "logo": clean(agent.get("logo_url")),
            "is_primary": bool_or_none(agent.get("is_primary")),
        })
    return out


def _row_contact_people(people):
    out = []
    for person in as_list(people):
        if not isinstance(person, dict):
            continue
        out.append({
            "name": clean(person.get("full_name")),
            "photo": clean(person.get("image_url")),
            "agent_id": to_int(person.get("tiara_office_id")),
            "agent_name": clean(person.get("office_name")),
        })
    return out


def _row_open_houses(slots):
    out = []
    for slot in as_list(slots):
        if not isinstance(slot, dict):
            continue
        out.append({
            "date": iso_day(slot.get("open_house_date")),
            "starts_at": iso_utc(g(slot, "open_house_date_range", "gte", default=None)),
            "ends_at": iso_utc(g(slot, "open_house_date_range", "lte", default=None)),
            "is_nvm_open_house_day": str(slot.get("is_nvm_open_house_day")).lower() == "true",
        })
    return out


def _row_pricing(price, with_range=False):
    price = as_dict(price)
    out = {"currency": CURRENCY}
    for name, key in (("sale", "selling_price"), ("rent", "rent_price")):
        amounts = [a for a in as_list(price.get(key)) if isinstance(a, (int, float)) and not isinstance(a, bool)]
        low = g(price, f"{key}_range", "gte", default=None)
        high = g(price, f"{key}_range", "lte", default=None)
        if low is None and amounts:
            low, high = min(amounts), max(amounts)
        out[f"{name}_price"] = _positive(low)
        if with_range:
            out[f"{name}_price_max"] = _positive(high)
        out[f"{name}_price_type"] = clean(price.get(f"{key}_type"))
        out[f"{name}_price_condition"] = clean(price.get(f"{key}_condition"))
    return out


def _date_range(value):
    value = as_dict(value)
    return {"from": iso_utc(value.get("gte")), "until": iso_utc(value.get("lte"))} if value else None


def _row_status(value):
    value = clean(value)
    return "available" if value in (None, "none") else value


def _row_common(source):
    title, address = _row_address(source.get("address"))
    blikvanger = as_dict(source.get("blikvanger"))
    return title, address, {
        "status": _row_status(source.get("status")),
        "offering_types": [t for t in as_list(source.get("offering_type")) if isinstance(t, str)],
        "construction_type": clean(source.get("construction_type")),
        "zoning": clean(source.get("zoning")),
    }, {
        "promo_text": clean(source.get("promo_text")),
        "highlight_text": clean(blikvanger.get("text")) if blikvanger.get("enabled") is not False else None,
        "published_at": iso_utc(source.get("publish_date")),
        "media_types": [m for m in as_list(source.get("available_media_types")) if isinstance(m, str)],
        "photos": _photos(source.get("photo_image_id")),
        "open_houses": _row_open_houses(source.get("open_house_datetime_slot")),
    }


def _row_project_ref(project):
    """The project a listing row belongs to (a new-build home), in short."""
    project = as_dict(project)
    if not project:
        return None
    return {
        "id": to_int(project.get("id")),
        "name": clean(project.get("name")),
        "link": refs.absolute(project.get("url")),
        "status": _row_status(project.get("status")),
    }


def parse_listing_row(source):
    """One row of the listing search (a home, a plot, a parking place, a berth)."""
    source = as_dict(source)
    title, address, kind, rest = _row_common(source)
    rest.pop("highlight_text")      # the site writes that label on project rows only; a home has its promo_text
    return {
        "id": to_int(source.get("id")),
        "link": refs.absolute(source.get("object_detail_page_relative_url")),
        "title": title,
        "property_type": clean(source.get("object_type")),
        **kind,
        "pricing": _row_pricing(source.get("price")),
        "living_area_m2": _positive(_first(source.get("floor_area"))),
        "plot_area_m2": _positive(_first(source.get("plot_area"))),
        "rooms": to_int(source.get("number_of_rooms")),
        "bedrooms": to_int(source.get("number_of_bedrooms")),
        "energy_label": _energy_label(source.get("energy_label")),
        **rest,
        "address": address,
        "agents": _row_agents(source.get("agent")),
        "contact_people": _row_contact_people(source.get("agent_personal_contact")),
        "project": _row_project_ref(source.get("project")),
    }


def parse_project_row(source):
    """One row of the project search (a new-build project)."""
    source = as_dict(source)
    title, address, kind, rest = _row_common(source)
    return {
        "id": to_int(source.get("id")),
        "link": refs.absolute(source.get("object_detail_page_relative_url")),
        "name": clean(source.get("name")) or title,
        **kind,
        "pricing": _row_pricing(source.get("price"), with_range=True),
        "living_area_m2_min": _positive(g(source, "floor_area_range", "gte", default=None)),
        "living_area_m2_max": _positive(g(source, "floor_area_range", "lte", default=None)),
        "plot_area_m2_min": _positive(g(source, "plot_area_range", "gte", default=None)),
        "plot_area_m2_max": _positive(g(source, "plot_area_range", "lte", default=None)),
        "phases": {
            "pre_registration": _date_range(source.get("pre_registration_date_range")),
            "sale": _date_range(source.get("sale_date_range")),
            "construction": _date_range(source.get("construction_date_range")),
            "handover": _date_range(source.get("handover_date_range")),
        },
        **rest,
        "address": address,
        "agents": _row_agents(source.get("agent")),
        "contact_people": _row_contact_people(source.get("agent_personal_contact")),
    }


def parse_search(response, page, row_parser=parse_listing_row):
    """One answer of the search service -> {results, pagination}. None (a
    page past the site's depth) is an empty page."""
    hits = as_dict(as_dict(response).get("hits"))
    total = to_int(g(hits, "total", "value", default=None))
    rows = [row_parser(hit.get("_source")) for hit in as_list(hits.get("hits")) if isinstance(hit, dict)]
    return {
        "results": rows,
        "pagination": {
            "page": page,
            "items_per_page": refs.SEARCH_PAGE_SIZE,
            "total_pages": _total_pages(total, refs.SEARCH_PAGE_SIZE, refs.MAX_SEARCH_PAGE),
            "total_count": total or 0,
        },
    }


# ---- locations -----------------------------------------------------------------------

def _area(source):
    source = as_dict(source)
    return {
        "id": clean(source.get("geo_identifier")),
        "name": clean(source.get("name")),
        "type": clean(source.get("area_type")),
    }


def parse_location(source):
    source = as_dict(source)
    latitude, _, longitude = (clean(source.get("centroid")) or "").partition(",")
    parent = as_dict(source.get("parent"))
    return {
        **_area(source),
        "parent": _area(parent) if parent else None,
        "parents": [_area(p) for p in as_list(source.get("parent_areas")) if isinstance(p, dict)],
        "latitude": number(latitude),
        "longitude": number(longitude),
    }


def parse_locations(payload):
    """The location index's answer -> the areas, best match first."""
    hits = as_list(g(payload, "hits", "hits", default=None))
    return [parse_location(hit.get("_source")) for hit in hits if isinstance(hit, dict)]


def location_ids(payload):
    """The area keys an answer of the location index holds."""
    return [row["id"] for row in parse_locations(payload) if row["id"]]


# ---- a listing -----------------------------------------------------------------------

def _features(sections):
    """The feature sections of a listing, as the page lists them: a row is
    {id, name, value}, and a row that heads a group has `items`."""
    def rows(items):
        out = []
        for item in as_list(items):
            if not isinstance(item, dict):
                continue
            out.append({
                "id": clean(item.get("Id")),
                "name": clean(item.get("Label")),
                "value": multiline(item.get("Value")),
                "items": rows(item.get("KenmerkenList")),
            })
        return out

    return [{"id": clean(section.get("Id")), "name": clean(section.get("Title")),
             "items": rows(section.get("KenmerkenList"))}
            for section in as_list(sections) if isinstance(section, dict)]


def feature_value(features, feature_id):
    """The value of the feature row with this id, anywhere in the sections."""
    def walk(items):
        for item in items:
            if item.get("id") == feature_id:
                return item.get("value")
            found = walk(item.get("items") or [])
            if found is not None:
                return found
        return None

    for section in features:
        found = walk(section.get("items") or [])
        if found is not None:
            return found
    return None


def _fill(template, **values):
    """'https://…/{id}.jpg' + id -> the link; None when a part is missing."""
    template = clean(template)
    if not template:
        return None
    for name, value in values.items():
        if "{" + name + "}" in template:
            if value in (None, ""):
                return None
            template = template.replace("{" + name + "}", str(value))
    return None if "{" in template else template


def _media_items(block, with_index=False):
    """Floor plans, 360° photos and virtual tours: {name, link, thumbnail, embed_link}."""
    block = as_dict(block)
    out = []
    for index, item in enumerate(as_list(block.get("Items")), start=1):
        if not isinstance(item, dict):
            continue
        out.append({
            "name": clean(item.get("DisplayName")),
            "link": _fill(block.get("MediaBaseUrl"), index=index if with_index else None, id=item.get("Id")),
            "thumbnail": _fill(block.get("ThumbnailBaseUrl"), id=item.get("Id")) if item.get("Id") else None,
            "embed_link": clean(item.get("EmbedUrl")),
        })
    return out


def _listing_media(media):
    media = as_dict(media)
    photos = as_dict(media.get("Photos"))
    videos = as_dict(media.get("Videos"))
    return {
        "photos": [link for link in (_fill(photos.get("MediaBaseUrl"), id=g(item, "Id", default=None))
                                     for item in as_list(photos.get("Items"))) if link],
        "videos": [{"link": _fill(videos.get("MediaBaseUrl"), id=g(item, "Id", default=None)),
                    "thumbnail": _fill(videos.get("ThumbnailBaseUrl"), id=g(item, "Id", default=None))}
                   for item in as_list(videos.get("Items")) if g(item, "Id", default=None)],
        "floor_plans": _media_items(media.get("FloorPlan"), with_index=True),
        "photos_360": _media_items(media.get("Photos360"), with_index=True),
        "virtual_tours": _media_items(media.get("VirtualTour")),
        "brochure": clean(g(media, "Brochure", "CdnUrl", default=None)),
    }


def parse_contacts(block):
    """The contact block of a listing or project -> its offices, the first
    one being the main office."""
    out = []
    for office in as_list(as_dict(block).get("contactBlockDetails")):
        if not isinstance(office, dict):
            continue
        person = as_dict(office.get("personalContactBlockInfo"))
        office_id = to_int(office.get("id"))
        out.append({
            "id": office_id,
            "name": clean(office.get("displayName")),
            "link": refs.agent_link(office_id),
            "association": clean(office.get("associationCode")),
            "phone": clean(office.get("phoneNumber")),
            "logo": clean(office.get("logoUrl")),
            "banner": clean(office.get("bannerUrl")),
            "is_contactable": bool_or_none(office.get("isContactingEnabled")),
            "contact_person": {"name": clean(person.get("fullName")), "photo": clean(person.get("imageUrl"))}
            if person else None,
        })
    return out


def _agents_from_tracking(tracking):
    """Office numbers alone, for a listing whose contact block did not come."""
    out = []
    for broker in as_list(g(tracking, "Values", "brokers", default=None)):
        office_id = to_int(g(broker, "broker_id", default=None))
        if office_id:
            out.append({"id": office_id, "name": None, "link": refs.agent_link(office_id),
                        "association": (clean(g(broker, "broker_association", default=None)) or "").upper() or None,
                        "phone": None, "logo": None, "banner": None, "is_contactable": None,
                        "contact_person": None})
    return out


def _transaction(history):
    """The sale or rental history of a home that is gone: the page's three
    rows, in the site's order (listed since, date of the deal, time on the
    market)."""
    rows = [r for r in as_list(as_dict(history).get("Rows")) if isinstance(r, dict)]
    if not rows:
        return None
    values = [clean(r.get("Value")) for r in rows] + [None, None, None]
    return {
        "listed_date": text_date(values[0]),
        "date": text_date(values[1]),
        "time_on_market": values[2],
    }


def parse_listing(raw, contacts=None, language="nl"):
    """One listing in full. `contacts` is its contact block (None when the
    site gave none: the offices then carry their numbers alone)."""
    raw = as_dict(raw)
    price = as_dict(raw.get("Price"))
    address = as_dict(raw.get("AddressDetails"))
    fast = as_dict(raw.get("FastView"))
    targeting = as_dict(g(raw, "Advertising", "TargetingOptions", default=None))
    features = _features(raw.get("KenmerkSections"))
    insights = as_dict(raw.get("ObjectInsights"))
    sale_price = _positive(price.get("NumericSellingPrice"))
    rent_price = _positive(price.get("NumericRentalPrice"))
    link_number = clean(targeting.get("tinyid")) or clean(g(raw, "Identifiers", "TinyId", default=None))
    offering = _OFFERING_TYPES.get(raw.get("OfferingType"), snake(raw.get("OfferingType")))
    offering_types = [name for name, amount in (("buy", sale_price), ("rent", rent_price)) if amount]
    year = clean(targeting.get("bouwjaar")) or ""
    agents = parse_contacts(contacts) if contacts else _agents_from_tracking(raw.get("Tracking"))
    return {
        "id": to_int(g(raw, "Identifiers", "GlobalId", default=None)),
        "link": clean(g(raw, "Urls", "FriendlyUrl", "FullUrl", default=None)) or refs.listing_link(link_number),
        "share_link": clean(g(raw, "Share", "Url", default=None)),
        "title": clean(address.get("Title")),
        "status": snake(raw.get("Status")),
        "is_sold_or_rented": bool_or_none(raw.get("IsSoldOrRented")),
        "labels": [label for label in (clean(g(item, "Text", default=None)) for item in as_list(raw.get("Labels")))
                   if label],
        "property_type": _PROPERTY_TYPES.get(raw.get("ObjectType"), snake(raw.get("ObjectType"))),
        "offering_type": offering,
        "offering_types": offering_types or ([offering] if offering else []),
        "construction_type": _CONSTRUCTION_TYPES.get(raw.get("ConstructionType"), snake(raw.get("ConstructionType"))),
        "published_date": iso_day(raw.get("PublicationDate")),
        "pricing": {
            "currency": CURRENCY,
            "sale_price": sale_price,
            "sale_price_text": clean(price.get("SellingPrice")),
            "sale_price_condition": price_condition(price.get("SellingPrice")),
            "rent_price": rent_price,
            "rent_price_text": clean(price.get("RentalPrice")),
            "rent_price_condition": price_condition(price.get("RentalPrice")),
            "price_per_m2": first_number(feature_value(features, "overdracht-vraagprijsperm2"), language),
            "is_auction": bool_or_none(price.get("IsAuction")),
        },
        "living_area_m2": first_number(fast.get("LivingArea"), language),
        "plot_area_m2": first_number(fast.get("PlotArea"), language),
        "rooms": to_int(targeting.get("aantalkamers")),
        "bedrooms": to_int(fast.get("NumberOfBedrooms")),
        "energy_label": _energy_label(fast.get("EnergyLabel")),
        "year_built": to_int(year) if re.match(r"^[0-9]{4}$", year) else None,
        "description": multiline(g(raw, "ListingDescription", "Description", default=None)),
        "highlight_text": clean(g(raw, "Promo", "Blikvanger", "Text", default=None)),
        "promo_text": clean(g(raw, "Promo", "PromoText", "Text", default=None)),
        "highlights": [{"category": snake(item.get("Category")), "title": clean(item.get("Title")),
                        "description": clean(item.get("Description"))}
                       for item in as_list(g(raw, "Highlights", "Collection", default=None))
                       if isinstance(item, dict)],
        "characteristics": {name: {"true": True, "false": False}.get(str(targeting.get(key)).lower())
                            for name, key in _TARGETING_FLAGS},
        "features": features,
        "views": to_int(first_number(insights.get("Views"), language)),
        "saves": to_int(first_number(insights.get("Saves"), language)),
        "transaction": _transaction(raw.get("SalesHistory")),
        "address": {
            "street_address": clean(address.get("Title")),
            "house_number": clean(address.get("HouseNumber")),
            "house_number_suffix": clean(address.get("HouseNumberExtension")),
            "postal_code": clean(address.get("PostCode")),
            "city": clean(address.get("City")),
            "province": clean(address.get("Province")),
            "country": clean(address.get("Country")),
            "neighbourhood": clean(address.get("NeighborhoodName")),
            "neighbourhood_id": clean(address.get("NeighborhoodIdentifier")),
            "is_international": bool_or_none(address.get("IsInternational")),
            "latitude": number(g(raw, "Coordinates", "Latitude", default=None)),
            "longitude": number(g(raw, "Coordinates", "Longitude", default=None)),
            "google_maps_link": clean(raw.get("GoogleMapsObjectUrl")),
        },
        "media": _listing_media(raw.get("Media")),
        "agents": agents,
        "language": language,
    }


# ---- a project -----------------------------------------------------------------------

def _units(value):
    value = as_dict(value)
    return {
        "total": to_int(value.get("totalUnits")),
        "available": to_int(value.get("availableUnits")),
        "under_option": to_int(value.get("underOptionUnits")),
        "unavailable": to_int(value.get("unavailableUnits")),
        "expected": to_int(value.get("expectedUnits")),
    }


def _documents(documents):
    """{brochures: [...], sitePlans: [...]} -> [{type, name, link}]."""
    out = []
    for kind, items in as_dict(documents).items():
        for item in as_list(items):
            if isinstance(item, str):
                out.append({"type": snake(kind), "name": None, "link": clean(item)})
            elif isinstance(item, dict):
                link = clean(item.get("cdnUrl") or item.get("url") or item.get("link"))
                out.append({"type": snake(kind), "name": clean(item.get("displayName") or item.get("name")),
                            "link": link})
    return out


def _project_photos(media):
    photos = as_dict(as_dict(media).get("photos"))
    return [link for link in (_fill(photos.get("mediaBaseUrl"), id=g(item, "id", default=None))
                              for item in as_list(photos.get("items"))) if link]


def _project_media(media):
    media = as_dict(media)
    videos = as_dict(media.get("videos"))
    return {
        "photos": _project_photos(media),
        "videos": [{"link": _fill(videos.get("mediaBaseUrl"), id=g(item, "id", default=None)),
                    "thumbnail": _fill(videos.get("thumbnailBaseUrl"), id=g(item, "id", default=None))}
                   for item in as_list(videos.get("items")) if g(item, "id", default=None)],
        "photos_360": [{"name": clean(item.get("displayName")), "embed_link": clean(item.get("embedUrl")),
                        "thumbnail": clean(item.get("thumbnailUrl"))}
                       for item in as_list(g(media, "photos360", "items", default=None)) if isinstance(item, dict)],
        "brochure": clean(g(media, "brochure", "cdnUrl", default=None)),
        "documents": _documents(media.get("documents")),
    }


def _house_type(raw, language):
    raw = as_dict(raw)
    area_min, area_max = number_range(raw.get("livingArea"), language)
    rooms_min, rooms_max = number_range(raw.get("numberOfRooms"), language)
    price_text = clean(g(raw, "price", "sellingPrice", default=None)) or clean(g(raw, "price", "rentalPrice",
                                                                                 default=None))
    price_min, price_max = number_range(price_text, language)
    listings = []
    for item in as_list(raw.get("listings")):
        if not isinstance(item, dict):
            continue
        listings.append({
            "id": to_int(item.get("globalId")),
            "link": clean(item.get("listingUrl")),
            "title": clean(item.get("title")),
            "status": clean(g(item, "status", "value", default=None)),
            "is_available": bool_or_none(g(item, "status", "isAvailable", default=None)),
            "price": _positive(g(item, "price", "numericSellingPrice", default=None))
            or _positive(g(item, "price", "numericRentalPrice", default=None)),
            "price_text": clean(g(item, "price", "sellingPrice", default=None))
            or clean(g(item, "price", "rentalPrice", default=None)),
            "living_area_m2": first_number(item.get("livingSpace"), language),
            "rooms": to_int(item.get("rooms")),
        })
    return {
        "id": to_int(raw.get("globalId")),
        "name": clean(raw.get("name")),
        "building_type": clean(raw.get("buildingType")),
        "price_min": price_min,
        "price_max": price_max,
        "price_text": price_text,
        "living_area_m2_min": area_min,
        "living_area_m2_max": area_max,
        "rooms_min": to_int(rooms_min),
        "rooms_max": to_int(rooms_max),
        "units": _units(raw.get("objectTypeAvailability")),
        "description": multiline(g(raw, "description", "description", default=None)),
        "thumbnail": _sized_link(raw.get("thumbnailUrl")),
        "photos": _project_photos(raw.get("media")),
        "documents": _documents(g(raw, "media", "documents", default=None)),
        "listings": listings,
    }


def parse_project(raw, contacts=None, language="nl"):
    """One new-build project in full, with its house types and their homes."""
    raw = as_dict(raw)
    price = as_dict(raw.get("price"))
    fast = as_dict(raw.get("fastView"))
    address = as_dict(raw.get("addressDetails"))
    timeline = as_dict(fast.get("projectTimeline"))
    price_text = clean(price.get("sellingPrice")) or clean(price.get("rentalPrice"))
    price_min, price_max = number_range(price_text, language)
    area_min, area_max = number_range(fast.get("livingArea"), language)
    rooms_min, rooms_max = number_range(fast.get("numberOfRooms"), language)
    site_link = clean(raw.get("projectSiteUrl"))
    return {
        "id": to_int(g(raw, "identifiers", "globalId", default=None)),
        "link": clean(g(raw, "urls", "canonicalUrl", "fullUrl", default=None))
        or clean(g(raw, "urls", "friendlyUrl", "fullUrl", default=None)),
        "share_link": clean(g(raw, "share", "url", default=None)),
        "name": clean(address.get("title")),
        "project_type": snake(raw.get("projectType")),
        "offering_type": _OFFERING_TYPES.get(raw.get("offeringType"), snake(raw.get("offeringType"))),
        "published_date": iso_day(raw.get("publicationDate")),
        "phase": clean(timeline.get("phase")),
        "sale_start_date": iso_day(g(timeline, "startOfSale", "value", default=None)),
        "pricing": {
            "currency": CURRENCY,
            "price_min": _positive(price.get("numericSellingPrice")) or _positive(price.get("numericRentalPrice"))
            or price_min,
            "price_max": price_max,
            "price_text": price_text,
            "price_condition": price_condition(price_text),
        },
        "living_area_m2_min": area_min,
        "living_area_m2_max": area_max,
        "rooms_min": to_int(rooms_min),
        "rooms_max": to_int(rooms_max),
        "property_types": [t for t in (clean(v) for v in as_list(fast.get("objectTypes"))) if t],
        "units": _units(fast.get("availability")),
        "description": multiline(g(raw, "listingDescription", "description", default=None)),
        "highlight_text": clean(g(raw, "promo", "blikvanger", "text", default=None)),
        "website": website_of(site_link) if site_link else None,
        "website_link": site_link,
        "address": {
            "house_number": clean(address.get("houseNumber")),
            "house_number_suffix": clean(address.get("houseNumberExtension")),
            "postal_code": (clean(address.get("postCode")) or "").replace(" ", "") or None,
            "city": clean(address.get("city")),
            "province": clean(address.get("province")),
            "country": clean(address.get("country")),
            "neighbourhood": clean(address.get("neighborhoodName")),
            "neighbourhood_id": clean(address.get("neighborhoodIdentifier")),
            "is_international": bool_or_none(address.get("isInternational")),
            "latitude": number(g(raw, "coordinates", "latitude", default=None)),
            "longitude": number(g(raw, "coordinates", "longitude", default=None)),
        },
        "media": _project_media(raw.get("media")),
        "house_types": [_house_type(item, language)
                        for item in as_list(g(raw, "projectListings", "objectTypes", default=None))
                        if isinstance(item, dict)],
        "agents": parse_contacts(contacts) if contacts else [],
        "language": language,
    }


# ---- agents --------------------------------------------------------------------------

def parse_agents_search(payload, page):
    """One page of the office search -> {search_area, results, pagination}.
    None (a page past the end) is an empty page."""
    data = as_dict(as_dict(payload).get("data"))
    area = as_dict(data.get("searchArea"))
    rows = []
    for agent in as_list(data.get("agents")):
        if not isinstance(agent, dict):
            continue
        office_id = to_int(agent.get("id"))
        location = as_dict(agent.get("officeLocation"))
        address = as_dict(location.get("address"))
        rows.append({
            "id": office_id,
            "name": clean(agent.get("name")),
            "link": refs.agent_link(office_id),
            "rating": number(agent.get("reviewAverage")) or None,
            "reviews_count": to_int(agent.get("numberOfReviews")),
            "employees_count": to_int(agent.get("employees")),
            "recent_transactions_count": len(as_list(agent.get("transactions"))),
            "logo": _sized_link(agent.get("logoUrl")),
            "address": {
                "street": clean(address.get("street")),
                "house_number": clean(str(address["houseNumber"])) if address.get("houseNumber") is not None else None,
                "city": (clean(address.get("place")) or "").title() or None,
                "latitude": number(g(location, "coordinates", "lat", default=None)),
                "longitude": number(g(location, "coordinates", "lon", default=None)),
            },
        })
    total = to_int(as_dict(payload).get("totalElements"))
    return {
        "search_area": {"id": clean(area.get("geoIdentifier")), "name": clean(area.get("name")),
                        "type": clean(area.get("areaType")),
                        "latitude": number(g(area, "coordinates", "lat", default=None)),
                        "longitude": number(g(area, "coordinates", "lon", default=None))} if area else None,
        "results": rows,
        "pagination": {
            "page": page,
            "items_per_page": refs.AGENTS_PAGE_SIZE,
            "total_pages": to_int(g(payload, "page", "total", default=None)) or _total_pages(total,
                                                                                            refs.AGENTS_PAGE_SIZE),
            "total_count": total or 0,
        },
    }


def _opening_hours(value):
    out = []
    for day in as_list(as_dict(value).get("openHours")):
        if not isinstance(day, dict):
            continue
        out.append({
            "day": clean(day.get("day")),
            "is_by_appointment": bool_or_none(day.get("byAppointment")),
            "hours": [{"opens": clean(t.get("begin")), "closes": clean(t.get("end"))}
                      for t in as_list(day.get("openingTimes")) if isinstance(t, dict)],
        })
    return out


def _largest_picture(pictures):
    links = [_sized_link(p.get("url")) for p in as_list(pictures) if isinstance(p, dict)]
    links = [link for link in links if link]
    return links[-1] if links else None


def parse_rating(scores, counts=None):
    """An office's review score (out of 10) with its review counts by type."""
    scores, counts = as_dict(scores), as_dict(counts)
    if not scores and not counts:
        return None
    return {
        "average": number(scores.get("average")) or None,
        "reviews_count": to_int(scores.get("numberOfReviews")),
        "best_rating": 10,
        "selectivity_percent": number(scores.get("selectivityPercentage")),
        "reviews_by_type": {refs.REVIEW_TYPE_NAMES.get(kind, snake(kind)): to_int(count)
                            for kind, count in counts.items()},
    }


def parse_agent(raw, scores=None, counts=None, language="nl", with_email=True):
    """One office in full. `with_email=False` leaves the office's email
    address out (the site's page shows a contact form, not the address)."""
    raw = as_dict(raw)
    office = as_dict(raw.get("officeId"))
    description = as_dict(raw.get("description"))
    contact = as_dict(raw.get("contactDetails"))
    address = as_dict(contact.get("address"))
    media = as_dict(raw.get("mediaReferences"))
    traits = as_dict(raw.get("characteristics"))
    social = as_dict(raw.get("socialMedia"))
    office_id = to_int(office.get("officeNumber"))
    website = clean(contact.get("websiteUrl"))
    whatsapp = re.sub(r"\D", "", clean(social.get("whatsAppPhoneNumber")) or "")
    return {
        "id": office_id,
        "name": clean(raw.get("displayName")),
        "link": refs.agent_link(office_id),
        "reviews_link": refs.absolute(raw.get("reviewsUrl")),
        "association": clean(raw.get("affiliation")),
        "page_type": snake(raw.get("officePageType")),
        "slogan": clean(description.get("slogan")),
        "short_description": multiline(description.get("shortDescription")),
        "description": html_to_text(description.get("description")),
        "rating": parse_rating(scores, counts),
        "has_listings": bool_or_none(raw.get("hasListings")),
        "website": website_of(website) if website else None,
        "email": (clean(contact.get("email")) if with_email else None),
        "phone": clean(contact.get("phoneNumber")),
        "whatsapp": "+" + whatsapp if whatsapp else None,
        "social": {
            "facebook": clean(social.get("facebookUrl")),
            "instagram": clean(social.get("instagramUrl")),
            "linkedin": clean(social.get("linkedInUrl")),
            "twitter": clean(social.get("twitterUrl")),
        },
        "address": {
            "street": clean(address.get("street")),
            "house_number": clean(address.get("number")),
            "house_number_suffix": clean(address.get("addition")),
            "postal_code": clean(address.get("normalizedPostCode")) or clean(address.get("postcode")),
            "city": clean(address.get("location")),
            "location_id": clean(raw.get("geoIdentifier")),
        },
        "services": [s for s in (clean(v) for v in as_list(traits.get("services"))) if s],
        "specialties": [s for s in (clean(v) for v in as_list(traits.get("specialties"))) if s],
        "languages": [s for s in (clean(v) for v in as_list(traits.get("languages"))) if s],
        "certificates": [{"code": clean(c.get("value")), "name": clean(c.get("description"))}
                         for c in as_list(traits.get("certificates")) if isinstance(c, dict)],
        "employees": [{"name": clean(e.get("name")), "role": spaced(e.get("function")),
                       "photo": _largest_picture(e.get("picture"))}
                      for e in as_list(raw.get("employees")) if isinstance(e, dict)],
        "opening_hours": _opening_hours(raw.get("openingHours")),
        "accepts_appointments_outside_office_hours": bool_or_none(
            g(raw, "openingHours", "acceptsAppointmentsOutsiteOfficeHours", default=None)),
        "logo": _sized_link(media.get("logoImage")),
        "cover_photo": clean(media.get("heroImageOriginal")) or _sized_link(media.get("heroImagesDesktop")),
        "highlight_photo": _sized_link(media.get("officeHighlight")),
        "photos": [link for link in (_sized_link(v) for v in as_list(media.get("imagesCarrousel"))) if link],
        "videos": [link for link in (clean(v) if isinstance(v, str) else clean(g(v, "url", default=None))
                                     for v in as_list(media.get("videosCarrousel"))) if link],
        "related_agents": [{"id": to_int(g(r, "officeId", "officeNumber", default=None)) or to_int(g(r, "id",
                                                                                                    default=None)),
                            "name": clean(g(r, "displayName", default=None)) or clean(g(r, "name", default=None))}
                           for r in as_list(raw.get("relatedOffices")) if isinstance(r, dict)],
        "language": language,
    }


def office_uuid(raw):
    """The office's key in the listing search (its `agent` filter)."""
    return clean(g(raw, "officeId", "id", default=None))


def parse_agent_listings(payload):
    """An office's listings -> ({status: [rows]}, {status: count})."""
    groups, counts = {}, {}
    for group in as_list(as_dict(payload).get("offering")):
        if not isinstance(group, dict):
            continue
        status = refs.LISTING_STATUS_NAMES.get(group.get("type"), snake(group.get("type")))
        rows = []
        for item in as_list(group.get("listings")):
            if not isinstance(item, dict):
                continue
            location = as_dict(item.get("location"))
            address = as_dict(location.get("address"))
            street = clean(address.get("street"))
            parts = [street, clean(address.get("number")), clean(address.get("addition"))]
            rows.append({
                "id": to_int(item.get("listingId")),
                "link": refs.absolute(item.get("detailUrl")),
                "title": " ".join(p for p in parts if p) or None,
                "status": status,
                "price": _positive(item.get("price")),
                "currency": CURRENCY,
                "price_type": snake(item.get("priceType")),
                "price_condition": snake(item.get("priceCondition")),
                "published_at": iso_utc(item.get("publicationDate")),
                "transaction_date": iso_day(item.get("transactionDate")),
                "photo": _sized_link(item.get("image")),
                "address": {
                    "street": street,
                    "house_number": clean(address.get("number")),
                    "house_number_suffix": clean(address.get("addition")),
                    "postal_code": (clean(address.get("postcode")) or "").replace(" ", "") or None,
                    "city": clean(address.get("city")),
                    "latitude": number(location.get("latitude")),
                    "longitude": number(location.get("longitude")),
                },
            })
        groups[status] = rows
        counts[status] = to_int(group.get("listingsTotal")) or len(rows)
    return groups, counts


def parse_review(raw, review_type=None):
    raw = as_dict(raw)
    client = as_dict(raw.get("client"))
    score = as_dict(raw.get("score"))
    reply = as_dict(raw.get("reply"))
    anonymous = raw.get("showAnonymous") is True
    return {
        "id": clean(raw.get("id")),
        "date": iso_day(raw.get("postedDate")),
        "type": refs.REVIEW_TYPE_NAMES.get(raw.get("transactionType"), review_type),
        "reviewer_name": None if anonymous else clean(client.get("userName")),
        "is_anonymous": anonymous,
        "address": clean(raw.get("transactionAddress")),
        "listing_id": to_int(raw.get("transactionId")),
        "is_recommended": bool_or_none(raw.get("wouldRecommend")),
        "rating": {
            "average": number(score.get("average")),
            "expertise": number(score.get("expertise")),
            "local_market_knowledge": number(score.get("localMarketKnowledge")),
            "price_and_quality": number(score.get("priceAndQuality")),
            "service_and_guidance": number(score.get("serviceAndGuidance")),
            "best_rating": 10,
        },
        "text": multiline(raw.get("text")),
        "reply": {"date": iso_day(reply.get("postedDate")), "text": multiline(reply.get("text"))}
        if clean(reply.get("text")) else None,
    }


def parse_reviews(payload, page, total_count=None, review_type=None):
    """One page of an office's reviews -> {results, pagination}. None (the
    office has no review of the type) is an empty page."""
    payload = as_dict(payload)
    rows = [parse_review(item, review_type) for item in as_list(payload.get("reviews")) if isinstance(item, dict)]
    total_pages = to_int(payload.get("totalPages")) or 0
    if total_count is None:
        total_count = len(rows) if total_pages <= 1 and page == 1 else None
    return {
        "results": rows,
        "pagination": {
            "page": page,
            "items_per_page": refs.REVIEWS_PAGE_SIZE,
            "total_pages": total_pages,
            "total_count": total_count,
        },
    }


# ---- neighbourhoods ------------------------------------------------------------------

def parse_neighbourhood(raw, key):
    raw = as_dict(raw)
    return {
        "id": key,
        "name": clean(raw.get("neighbourhood")),
        "city": clean(raw.get("city")),
        "inhabitants": to_int(raw.get("inhabitants")),
        "families_with_children_percent": number(raw.get("familiesWithChildren")),
        "average_asking_price_per_m2": _positive(raw.get("averageAskingPricePerM2")),
        "currency": CURRENCY,
    }
