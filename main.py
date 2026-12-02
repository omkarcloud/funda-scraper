"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from funda import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # One home in full: price, m², rooms, energy label, year built, photos, floor plans,
    # features, views and saves, and the agent's phone (Herengracht 529, Amsterdam).
    save("listings_details.json", run(schemas.ListingDetailsSchema, api.listing_details, listing='43319173'))

    # Homes for sale in Amsterdam, 15 a page: price, m², rooms, energy label, photos, address and agent.
    save("listings_search.json", run(schemas.ListingsSearchSchema, api.listings_search, location='amsterdam'))

    # New-build projects in Amsterdam, 15 a page: price range, floor areas, sale and handover dates.
    save("projects_search.json", run(schemas.ProjectsSearchSchema, api.projects_search, location='amsterdam'))
