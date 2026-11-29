# PriceWatch — Layer 1 (data collection) · v0.2.1

Collects **price, MRP, discount, price per 100 g, stock, search rank, sponsored flag, ratings,
net quantity, ingredients, nutrition and review text** for any product, per city, on a schedule,
into a database with full history. 100% free: Python, Playwright, SQLite/PostgreSQL, Streamlit,
Open Food Facts. No paid APIs, no proxies.

Generic engine: Cadbury is just the first config file (`config/clients/cadbury.yaml`).
Another client or category (e.g. Apple, electronics) = another config file, no code changes.

## Sources

| Source | What we get | How often |
|---|---|---|
| Blinkit, Zepto, Swiggy Instamart, BigBasket | price, MRP, stock, delivery time, search rank, sponsored, per city | twice a day |
| Amazon.in, Flipkart | price, MRP, rating, review count, sponsored, stock | twice a day |
| Amazon product pages | **net quantity (exact grams)**, ingredients, manufacturer, review text | weekly |
| Open Food Facts (open data, ODbL) | ingredients, nutrition per 100 g, barcode, Nutri-Score | weekly |

Cadbury setup (decided): 4 cities (Delhi, Mumbai, Bangalore, Hyderabad), tracked products
Dairy Milk / Fruit & Nut / Silk / 5 Star, competitors Amul, Nestlé, Ferrero, Mars, Hershey's, Lindt + D2C brands.

## Setup (once)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
python -m pricewatch init-db
pytest                                                  # 70 unit tests, coverage report (must stay >= 90%)
```

## First run: test each platform with the browser visible

```bash
python -m pricewatch run --client cadbury --platform blinkit --location delhi --keyword "dairy milk" --visible --show
```

Repeat for `zepto`, `instamart`, `bigbasket`, `amazon`, `flipkart`. `--visible` shows the browser so you can see
where it stops (usually the location popup); `--show` prints what was saved.

## Commands

```bash
python -m pricewatch search "dairy milk fruit and nut" --client cadbury   # any product, grouped:
                                                                         #   EXACT / VARIANT / OWN / COMPETITOR / OTHER
python -m pricewatch run --client cadbury          # all keywords x platforms x cities, now
python -m pricewatch details --client cadbury      # product pages: net quantity, ingredients, reviews
python -m pricewatch enrich --client cadbury       # Open Food Facts: ingredients, nutrition, barcode
python -m pricewatch quality --client cadbury      # suspicious numbers (e.g. "₹4 for Dairy Milk")
python -m pricewatch review --client cadbury       # product matches a human should check
python -m pricewatch export --client cadbury --out cadbury.csv
python -m pricewatch schedule                      # daily collection + weekly details, keep running
streamlit run dashboard/app.py                     # dashboard
```

Dashboard tabs: **Search results** (exact / variant / competitor groups), Latest prices, Price history
(now / lowest / highest), Search share (top-10 slots by brand), Product facts (ingredients, nutrition,
reviews), Data quality + scrape health. Sidebar: "Tracked products only".

## How it works

```
config (client, profile, tracked products, keywords, platforms, cities)
   -> scheduler (APScheduler, IST): daily search collection, weekly details
   -> adapter per platform (Playwright, GPS + location buttons / pincode per city)
        1. JSON sniffing: products from the site's own API responses
        2. fallback: visible product cards
   -> raw snapshot saved (data/raw/..., gzip) so history can be re-parsed later
   -> normalise: pack size ("4 x 50 g" -> 200 g), price per 100 g, discount %
   -> category profile: grocery (grams, paise check) or electronics (model/chip/RAM/storage)
   -> brand detection with aliases ("Dairy Milk" -> cadbury)
   -> matching: same product across platforms; unsure -> human review
   -> labels: tracked product, relevance (exact / variant / own / competitor / other)
   -> quality flags: no price, price above MRP, >80% discount, no pack size, outlier vs history
   -> database: clients / products / listings / observations / reviews / scrape_runs
```

## Accuracy: what to expect

* **Price + MRP:** exactly as the platform shows them, for that city, at that time. Not included:
  membership prices (Zepto Pass, Swiggy One, Prime), bank offers/coupons, delivery/handling fees.
* **Grams:** quick commerce shows pack size separately (reliable). Amazon/Flipkart titles are parsed;
  the weekly `details` job reads the page's **Net Quantity** to make it exact. A title/page mismatch
  is recorded as `pack_conflict`. Unknown grams are left blank and flagged, never guessed.
* **Suspicious numbers** are flagged, never silently fixed — see `quality`.
* Hand-check ~20 products against the apps in week 1 and keep the result: Cadbury will ask.

## Tests

Every functionality has unit tests (70 tests, **97% line coverage**, enforced at >= 90%):

| Area | What is tested |
|---|---|
| Normalising | pack sizes (g / kg / ml / l, `4 x 50 g`, `pack of 6`), price per 100 g, discount, money parsing |
| Brands & matching | aliases (`Dairy Milk` -> cadbury), fuzzy matching, variants kept apart, electronics model/chip/RAM/storage |
| Labels | exact / variant / own / competitor / other, tracked products |
| Quality | no price, zero price, price above MRP, >80% discount, no pack size, outliers vs history |
| Extraction | JSON sniffing (nested, paise, duplicates), card text, Amazon + Flipkart search pages, Amazon product page + reviews |
| Browser flow | every adapter's search with fake Playwright pages: location buttons, pincode fallback, JSON vs DOM path, bot walls |
| Pipeline | end-to-end storage, retries, errors, blocked runs, skipped locations |
| Weekly jobs | product-page selection, net quantity, pack conflicts, reviews (no duplicates), Open Food Facts |
| CLI, scheduler, dashboard | every command; job registration; dashboard renders empty and with data |

Tests use saved sample pages and fake browsers, so they run offline in seconds.
GitHub Actions (`.github/workflows/tests.yml`) runs them on every push (Python 3.11 and 3.12).

**What the tests cannot prove:** that the live sites still look like the samples. The live sites were not
reachable from the build environment, so the first real run is yours. Expect small fixes, mainly in the
**location step** of the quick-commerce adapters (button texts at the top of `pricewatch/adapters/blinkit.py`,
`zepto.py`, `instamart.py`, `bigbasket.py`). If a run saves 0 items, open the raw snapshot in `data/raw/...`.

## Staying unblocked (free setup)

* Volume with this config: 6 keywords x (4 quick-commerce sites x 4 cities + 2) = 108 searches per run,
  2 runs/day, ~25-35 min per run with polite delays. If you see `blocked`, cut keywords or cities first.
* Only public pages; nothing behind a login; no reviewer names stored (DPDP).
  Check each platform's terms before commercial use.
* Set `PRICEWATCH_CONTACT=you@company.com` so Open Food Facts can identify your requests.

## Adding things

* **New client / category:** copy `config/clients/cadbury.yaml` (see `apple.yaml.example`, `profile: electronics`).
* **New platform:** add `pricewatch/adapters/<name>.py` (quick commerce: subclass `QuickCommerceAdapter`,
  set URLs + button texts), register it in `pricewatch/adapters/__init__.py`.
* **Postgres:** `docker compose up -d`, `pip install "psycopg[binary]"`,
  `export DATABASE_URL=postgresql+psycopg://pricewatch:pricewatch@localhost:5432/pricewatch`.
* Upgrading from v0.1: delete `data/pricewatch.db` (new columns/tables) or use Postgres from the start.
