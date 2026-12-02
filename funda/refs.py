"""Reference resolvers, link builders and the choice tables for /funda/*.

ONE param per input: `listing` and `project` accept an id OR a funda.nl
link, `agent` an office number OR an office link. Resolvers raise
ValueError with a user-facing message (RefField turns it into a 400).

Identifier shapes (www.funda.nl, 2026-12-02):
  * listing   three numbers name one home. The id (8238995, 7 digits
              today) is what every data call carries: a search row, the
              contact block, an office's listings, a review. The page link
              carries another one (/detail/koop/lienden/huis-het-binnen-3/
              44683358/, 8 digits), and the home's own short link a third
              (/detail/17310621). The detail call answers all three: the
              link numbers on its tinyId path, the id on its plain path; the
              wrong path answers 404, so the other one is tried.
  * project   a new-build project has the same pair: id 8141789, link
              number 44596142 (/detail/nieuwbouw/amsterdam/project-.../
              44596142/). The listing call answers 204 for a project.
  * agent     the office number (24654), the leading digits of the last
              slug of an office link (/makelaar/24654-scholten-makelaars/,
              /makelaars/amsterdam/24654-scholten-makelaars/beoordelingen/).
              The listing search filters on the office's other key, a
              UUID the office record carries.
  * location  the site's own area key, always lower case: a city
              (amsterdam, den-haag), gemeente-<name>, provincie-<name>,
              regio-<name>, a 4-digit or full postcode (1011, 1011ab), a
              district (amsterdam/wijk-jordaan), a neighbourhood
              (amsterdam/elzenhagen-zuid), a street
              (amsterdam/straat-prinsengracht) and nl for the country.
              /locations/search finds them by name.
"""
import re
from urllib.parse import unquote, urlparse

SITE = "https://www.funda.nl"
HOSTS = ("funda.nl",)
MEDIA = "https://cloud.funda.nl"

ID_RE = re.compile(r"^[0-9]{4,10}$")
GLOBAL_ID_MAX_DIGITS = 7        # ids are 7 digits (8,249,633 on 2026-12-02); link numbers have 8
AGENT_ID_RE = re.compile(r"^[0-9]{1,8}$")
LOCATION_RE = re.compile(r"^[a-z0-9][a-z0-9'().-]*(/[a-z0-9][a-z0-9'().-]*)?$")
POSTCODE_RE = re.compile(r"^[0-9]{4}([a-z]{2})?$")
NEIGHBOURHOOD_RE = re.compile(r"^[a-z0-9][a-z0-9'().-]*/[a-z0-9][a-z0-9'().-]*$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

MAX_LOCATIONS = 10
MAX_SEARCH_PAGE = 666           # the site's own cap: from + 15 <= 10,000 (page 667 answers "Result window is too large")
SEARCH_PAGE_SIZE = 15           # fixed by the site; a `size` in the request is ignored
AGENTS_PAGE_SIZE = 10           # fixed by the site
REVIEWS_PAGE_SIZE = 100
AGENT_LISTINGS_PAGE_SIZE = 100  # the site answers every listing of an office at once (934 for the largest seen): paged here

_LISTING_HELP = ("Must be a funda listing id (8238995), the number of a listing link (44683358) or a funda.nl "
                 "listing link (https://www.funda.nl/detail/koop/lienden/huis-het-binnen-3/44683358/).")
_PROJECT_HELP = ("Must be a funda project id (8141789), the number of a project link (44596142) or a funda.nl "
                 "project link (https://www.funda.nl/detail/nieuwbouw/amsterdam/project-name/44596142/).")
_AGENT_HELP = ("Must be a funda office number (24654) or a funda.nl office link "
               "(https://www.funda.nl/makelaar/24654-scholten-makelaars/).")
_LOCATION_HELP = ("Must be a funda area key: a city (amsterdam), a postcode (1011 or 1011ab), a province "
                  "(provincie-noord-holland), a municipality (gemeente-amsterdam), a district "
                  "(amsterdam/wijk-jordaan), a neighbourhood (amsterdam/elzenhagen-zuid) or a street "
                  "(amsterdam/straat-prinsengracht). /locations/search finds the key by name.")
_NEIGHBOURHOOD_HELP = ("Must be a funda neighbourhood key, city/neighbourhood (amsterdam/elzenhagen-zuid): the "
                       "`neighbourhood_id` of a listing, or a neighbourhood from /locations/search.")


# ---- links ---------------------------------------------------------------------------

def _site_path(value):
    """The path of a funda.nl link or of a bare site path (None when the
    value is neither); a link to another host raises ValueError."""
    if value.startswith("/") and not value.startswith("//"):
        return unquote(value.split("?", 1)[0].split("#", 1)[0])
    if not value.startswith(("http://", "https://", "//", "www.funda.nl/", "funda.nl/")):
        return None
    url = value
    if url.startswith("//"):
        url = "https:" + url
    elif not url.startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        raise ValueError("not a funda.nl link")
    return unquote(parsed.path)


def absolute(path):
    """A site path ('/detail/…', '~/makelaar/…') or link -> a full funda.nl link; None for None / ''."""
    if not path or not isinstance(path, str):
        return None
    path = path.strip()
    if path.startswith("~/"):
        path = path[1:]
    if path.startswith("http"):
        return path
    return SITE + (path if path.startswith("/") else "/" + path)


def listing_link(link_id):
    """The site's own short link of a listing, by the number its links carry."""
    return f"{SITE}/detail/{link_id}/" if link_id else None


def agent_link(office_number):
    return f"{SITE}/makelaar/{office_number}/" if office_number else None


def photo_link(photo_id):
    """A photo id -> its link. Two forms: '238/241/580' (a .jpg under
    valentina_media) and 'tiara-media/<uuid>/<uuid>' (the path itself)."""
    if not photo_id or not isinstance(photo_id, str):
        return None
    if photo_id.startswith("http"):
        return photo_id
    if re.match(r"^[0-9]+(/[0-9]+)+$", photo_id):
        return f"{MEDIA}/valentina_media/{photo_id}.jpg"
    return f"{MEDIA}/{photo_id.lstrip('/')}"


# ---- resolvers -----------------------------------------------------------------------

def _detail_number(value, help_text, project=None):
    value = (value or "").strip()
    if ID_RE.match(value):
        return value
    try:
        path = _site_path(value)
    except ValueError:
        raise ValueError(help_text)
    if path is None:
        raise ValueError(help_text)
    segments = [s for s in path.split("/") if s]
    if project is True and "nieuwbouw" not in segments and not any(s.startswith("project-") for s in segments):
        raise ValueError(help_text)
    for segment in reversed(segments):
        if ID_RE.match(segment):
            return segment
        # the older link form: /koop/lienden/huis-44683358-het-binnen-3/
        match = re.match(r"^[a-z]+-([0-9]{6,10})-", segment)
        if match:
            return match.group(1)
    raise ValueError(help_text)


def resolve_listing(value):
    """A listing id, a link number or a listing link -> the number, as text."""
    return _detail_number(value, _LISTING_HELP)


def resolve_project(value):
    """A project id, a link number or a project link -> the number, as text."""
    return _detail_number(value, _PROJECT_HELP)


def id_paths(number):
    """The order to try the detail call's two paths for a bare number: the
    id path first for a number as short as an id, else the link-number path."""
    return ("global", "tiny") if len(str(number)) <= GLOBAL_ID_MAX_DIGITS else ("tiny", "global")


def resolve_agent(value):
    """An office number or an office link -> the office number, as text."""
    value = (value or "").strip()
    if AGENT_ID_RE.match(value):
        return str(int(value))
    try:
        path = _site_path(value)
    except ValueError:
        raise ValueError(_AGENT_HELP)
    if path is None:
        raise ValueError(_AGENT_HELP)
    segments = [s for s in path.split("/") if s]
    if not segments or segments[0] not in ("makelaar", "makelaars", "en"):
        raise ValueError(_AGENT_HELP)
    if "makelaar" not in segments and "makelaars" not in segments:
        raise ValueError(_AGENT_HELP)
    for segment in segments:
        match = re.match(r"^([0-9]{1,8})(-|$)", segment)
        if match:
            return str(int(match.group(1)))
    raise ValueError(_AGENT_HELP)


def normalize_location(value):
    """'Den Haag' / ' Amsterdam/Wijk-Jordaan ' / '1011 AB' -> the site's lower-case area key."""
    value = (value or "").strip().lower()
    if re.match(r"^[0-9]{4}\s+[a-z]{2}$", value):
        value = value.replace(" ", "")
    value = re.sub(r"\s*/\s*", "/", value)
    value = re.sub(r"\s+", "-", value)
    if not value or len(value) > 120 or not LOCATION_RE.match(value):
        raise ValueError(_LOCATION_HELP)
    return value


def resolve_locations(value):
    """'amsterdam, rotterdam' -> ['amsterdam', 'rotterdam'] (repeats dropped)."""
    out = []
    for part in str(value or "").split(","):
        if not part.strip():
            continue
        key = normalize_location(part)
        if key not in out:
            out.append(key)
    if not out:
        raise ValueError(_LOCATION_HELP)
    if len(out) > MAX_LOCATIONS:
        raise ValueError(f"At most {MAX_LOCATIONS} locations.")
    return out


def resolve_location(value):
    """One area key (the agents search takes a single place)."""
    if "," in str(value or ""):
        raise ValueError("One location only. " + _LOCATION_HELP)
    return normalize_location(value)


def resolve_neighbourhood(value):
    """'Amsterdam/Elzenhagen-Zuid' -> 'amsterdam/elzenhagen-zuid'."""
    try:
        key = normalize_location(value)
    except ValueError:
        raise ValueError(_NEIGHBOURHOOD_HELP)
    if not NEIGHBOURHOOD_RE.match(key) or key.split("/", 1)[1].startswith(("wijk-", "straat-")):
        raise ValueError(_NEIGHBOURHOOD_HELP)
    return key


def area_type(key):
    """The kind of area a key names, by its form (what the site's location
    index calls it)."""
    if key == "nl":
        return "country"
    if POSTCODE_RE.match(key):
        return "postal_code"
    if key.startswith("gemeente-"):
        return "municipality"
    if key.startswith("provincie-"):
        return "province"
    if key.startswith("regio-"):
        return "region"
    if "/" in key:
        tail = key.split("/", 1)[1]
        if tail.startswith("wijk-"):
            return "wijk"
        if tail.startswith("straat-"):
            return "street"
        return "neighborhood"
    return "city"


def area_words(key):
    """The words to look an area key up by in the location index:
    'amsterdam/straat-prinsengracht' -> 'prinsengracht amsterdam'."""
    kind = area_type(key)
    if kind in ("country", "postal_code"):
        return key
    head, _, tail = key.partition("/")
    for prefix in ("gemeente-", "provincie-", "regio-"):
        if head.startswith(prefix):
            head = head[len(prefix):]
    for prefix in ("wijk-", "straat-"):
        if tail.startswith(prefix):
            tail = tail[len(prefix):]
    words = f"{tail} {head}" if tail else head
    return words.replace("-", " ").strip()


# ---- choice tables (public value -> the site's token) --------------------------------
# Every value is one the site's own search page offers (its filter script and
# the facets of a result, 2026-12-02).

OFFERING_TYPES = ["buy", "rent"]
LANGUAGES = ["en", "nl"]

# public sort -> (field, order) of the site's own sort list
SORTS = {
    "relevance": (None, None),
    "newest": ("publish_date_sort_order", "desc"),
    "oldest": ("publish_date_sort_order", "asc"),
    "price_asc": ("price.{price}", "asc"),
    "price_desc": ("price.{price}", "desc"),
    "floor_area_desc": ("floor_area", "desc"),
    "plot_area_desc": ("plot_area", "desc"),
    "city_asc": ("address.city", "asc"),
    "postal_code_asc": ("address.postal_code", "asc"),
}
PROJECT_SORTS = {name: SORTS[name] for name in ("relevance", "newest", "oldest")}

RADIUS_KM = ["1", "2", "5", "10", "15", "30", "50"]
LISTED_WITHIN_DAYS = ["1", "3", "5", "10", "30"]

PROPERTY_TYPES = ["house", "apartment", "parking", "land", "storage_space", "storage", "berth", "substructure",
                  "pitch"]
HOUSE_TYPES = ["single_family", "villa", "town_house", "former_farm", "bungalow", "country_house", "canal_side",
               "country_estate", "house_boat", "caravan", "mobile_home"]
HOUSE_ORIENTATIONS = ["terraced", "detached", "double", "link_double", "corner", "link_detached", "semi_detached",
                      "end_of_terrace", "staggered"]
APARTMENT_TYPES = ["upper_floor", "ground_floor", "flat_with_porch", "maisonnette", "duplex",
                   "with_external_access", "house_with_porch", "double_ground_floor", "penthouse", "mezzanine",
                   "student_room"]
APARTMENT_ORIENTATIONS = ["duplex", "corridor_flat", "service_flat", "piano_nobile", "basement", "sheltered"]
PARKING_TYPES = ["parking_space", "garage", "underground_car_park", "integrated"]
CONSTRUCTION_TYPES = ["newly_built", "resale"]
AVAILABILITY = ["available", "negotiations", "unavailable"]
DEFAULT_AVAILABILITY = ["available", "negotiations"]     # what the site's own search starts with
ENERGY_LABELS = ["A+++++", "A++++", "A+++", "A++", "A+", "A", "B", "C", "D", "E", "F", "G"]
EXTERIOR_SPACES = ["balcony", "terrace", "garden"]
GARDEN_ORIENTATIONS = ["north", "east", "south", "west"]
ZONINGS = ["residential", "recreational"]
CONSTRUCTION_PERIODS = ["unknown", "before_1906", "from_1906_to_1930", "from_1931_to_1944", "from_1945_to_1959",
                        "from_1960_to_1970", "from_1971_to_1980", "from_1981_to_1990", "from_1991_to_2000",
                        "from_2001_to_2010", "from_2011_to_2020", "after_2020"]
SURROUNDINGS = ["at_edge_of_woods", "on_busy_road", "overlooking_park", "in_residential_district", "on_quiet_road",
                "on_navigable_waterway", "by_water", "sheltered_position", "outside_built_up_area", "in_green_area",
                "in_center", "rural", "open_position", "unobstructed_view", "in_recreation_park", "sea_view",
                "in_business_park"]
PARKING_FACILITIES = ["on_private_property", "on_enclosed_property", "public_parking", "paid_parking",
                      "parking_garage", "parking_permits"]
GARAGE_TYPES = ["lean_to", "lock_up", "garage_and_carport", "built_in", "underground", "basement", "detached",
                "garage_possible", "carport", "parking_space", "all_garages"]
ACCESSIBILITY = ["lift", "single_storey", "accessible_for_the_disabled", "accessible_for_the_elderly",
                 "adapted_home", "ground_floor"]
AMENITIES = ["renewable_energy", "central_heating_boiler", "swimming_pool", "bathtub", "fireplace", "fixer_upper",
             "double_occupancy"]
OPEN_HOUSE = ["all", "coming_weekend", "today"]
RENTAL_AGREEMENTS = ["indefinite_duration", "temporary_rent"]
RENTING_CONDITIONS = ["furnished", "partially_furnished", "service_cost_included", "service_cost_excluded"]
PROJECT_PHASES = ["in_preparation", "pre_registration_started", "sale_started", "construction_started",
                  "delivery_started"]

# /funda/agents/*
AGENT_SERVICES = {"sell": "verkoop", "buy": "aankoop", "rent_out": "verhuur"}
AGENT_SORTS = ["relevance", "reviews", "transactions"]
AGENT_AREA_TYPES = ("city", "municipality", "province")     # the only areas the office search places
REVIEW_TYPES = {"sale": "Sale", "buy": "Buy", "rent_out": "RentOut"}
REVIEW_TYPE_NAMES = {1: "sale", 2: "buy", 3: "rent", 4: "rent_out",
                     "Sale": "sale", "Buy": "buy", "Rent": "rent", "RentOut": "rent_out"}
LISTING_STATUSES = {"for_sale": "ForSale", "for_rent": "ForRent", "sold": "Sold", "rented_out": "RentedOut",
                    "purchased": "Purchased"}
LISTING_STATUS_NAMES = {token: name for name, token in LISTING_STATUSES.items()}
