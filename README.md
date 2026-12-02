# 🚀 Funda Scraper

Funda Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Funda data for free.

## ✨ What Can I Get?

- 🏠 **100,000+ homes for sale & 4,600+ for rent** — price, price per m², rooms, bedrooms, energy label, year built, photos, floor plans & the agent's phone
- 📈 **230,000+ sold & rented homes** — sale date, time on the market, last asking price, views and saves
- 🏗️ **1,700+ new-build projects** — price ranges, units left, sale & handover dates, house types and every home in them
- 🧑‍💼 **3,900+ estate agents** — rating out of 10, reviews with 4 sub-scores, phone, email, website, WhatsApp, staff & every listing

## 🏠 Example: A Full Funda Listing

```json
{
  "id": 7964710,
  "link": "https://www.funda.nl/en/detail/koop/amsterdam/huis-herengracht-529/43319173/",
  "title": "Herengracht 529",
  "status": "available",
  "property_type": "house",
  "published_date": "2026-04-15",
  "pricing": { "currency": "EUR", "sale_price": 9750000, "sale_price_condition": "kosten_koper", "price_per_m2": 15879 },
  "living_area_m2": 614,
  "plot_area_m2": 321,
  "rooms": 11,
  "bedrooms": 4,
  "year_built": 1688,
  "highlights": [
    { "category": "outdoor_space_and_views", "title": "City garden with pond", "description": "Beautifully landscaped garden with terrace and swimming pond." }
  ],
  "characteristics": { "has_garden": true, "is_monument": true, "is_national_monument": true },
  "views": 45456,
  "saves": 347,
  "address": { "postal_code": "1017BV", "city": "Amsterdam", "neighbourhood": "Rembrandtplein e.o.", "latitude": 52.36529, "longitude": 4.893645 },
  "media": { "photos": ["https://cloud.funda.nl/valentina_media/227/341/385.jpg"], "floor_plans": [{ "name": "Kelder", "link": "https://www.funda.nl/detail/43319173/floorplan/1/" }] },
  "agents": [
    { "id": 24860, "name": "Sotheby's Realty Makelaars Amsterdam", "phone": "+31202080020", "contact_person": { "name": "Marianne Joanknecht" } }
  ]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Funda Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/funda-scraper
cd funda-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

No browser and no proxy needed: Funda Scraper reads funda's own data services over plain HTTP, and funda answers your own connection. Want a proxy anyway? Set `FUNDA_PROXY=http://user:pass@host:port`.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/listings/details?listing=43319173"
```

```json
{
  "id": 7964710,
  "link": "https://www.funda.nl/en/detail/koop/amsterdam/huis-herengracht-529/43319173/",
  "title": "Herengracht 529",
  "status": "available",
  "property_type": "house",
  "offering_type": "buy",
  "published_date": "2026-04-15",
  "pricing": { "currency": "EUR", "sale_price": 9750000, "sale_price_text": "€ 9,750,000 k.k.", "price_per_m2": 15879 },
  "living_area_m2": 614,
  "rooms": 11,
  "bedrooms": 4,
  "year_built": 1688,
  "views": 45478,
  "saves": 347,
  "address": { "street_address": "Herengracht 529", "postal_code": "1017BV", "city": "Amsterdam" },
  "agents": [
    { "id": 24860, "name": "Sotheby's Realty Makelaars Amsterdam", "phone": "+31202080020" }
  ]
}
```

All 10 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

10 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Listing Details | `/listings/details` | One home in full: price, m², photos, floor plans, features, agent |
| Search Listings | `/listings/search` | Homes for sale or rent with 40+ filters, 15 per page |
| Search Projects / Project Details | `/projects/search`, `/projects/details` | New-build projects: units left, house types, every home (website contacts: hosted only) |
| Search Agents | `/agents/search` | Estate agents in any city or province, by rating or sales |
| Agent Details | `/agents/details` | Phone, email, website, WhatsApp, staff, hours (website contacts: hosted only) |
| Agent Listings / Reviews | `/agents/listings`, `/agents/reviews` | An agent's homes for sale, sold and rented, and every review |
| Neighbourhood Details | `/neighbourhoods/details` | Inhabitants, families and average asking price per m² |
| Search Locations | `/locations/search` | Funda's key for any city, district, street or postcode |

## 🔍 Exploring Parameters

The same API is published on RapidAPI, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Subscribe to the free plan](https://rapidapi.com/OmkarCloud/api/best-funda-scraper-free-1000-calls/pricing) — 1,000 calls/month, no credit card.
2. [Try the endpoints in the playground](https://rapidapi.com/OmkarCloud/api/best-funda-scraper-free-1000-calls/playground) — every param is pre-filled, so you see real data in one click.
3. Copy the generated code and replace `https://best-funda-scraper-free-1000-calls.p.rapidapi.com` with `http://localhost:8000`. It will now run against your local API.

```python
import requests

# generated by the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/listings/details",
    params={"listing": "43319173"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Funda Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/funda-scraper-github-whatsapp)

[![Ask Us by Email about Funda Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Funda%20Scraper%20API&body=I%20need%20help%20using%20the%20Funda%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/funda-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/funda-scraper)
