"""
import_real_products.py  -  SmartCart AI  (SerpApi / Google Shopping version)

Loads REAL Indian shopping listings (real names, INR prices, ratings, store
names such as Amazon.in / Flipkart / Croma, and product photos) from the
SerpApi "google_shopping" engine into smartcart.db.

SerpApi FREE plan = 250 searches per month (50 per hour). One query = 1 search.
This script protects that quota:
  * default cap is 45 searches per run  (--max-searches)
  * every response is cached in ./serpapi_cache, so re-running costs 0 searches
  * images are downloaded to static/images/products/real/ (downloads are free)

Setup (PowerShell, inside the SmartCart AI folder, .venv active):
    $env:SERPAPI_KEY = "paste-your-key-here"
    python import_real_products.py --list              # preview queries, uses 0 searches
    python import_real_products.py --replace-demo      # run it

Nothing extra to pip install (standard library only).
Never paste your API key into code you share or upload.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "smartcart.db")
CACHE_DIR = os.path.join(BASE_DIR, "serpapi_cache")
IMAGE_DIR = os.path.join(BASE_DIR, "static", "images", "products", "real")
IMAGE_URL_PREFIX = "/static/images/products/real/"

SERPAPI_URL = "https://serpapi.com/search.json"
SOURCE_SPEC = "Data Source"

# (SmartCart category, subcategory, Google Shopping search text)
# Edit freely. Each line costs 1 search the first time it runs.
QUERIES = [
    ("Mobiles", "Smartphones", "iphone 16"),
    ("Mobiles", "Smartphones", "samsung galaxy s25"),
    ("Mobiles", "Smartphones", "oneplus 13"),
    ("Mobiles", "Smartphones", "redmi note 14"),
    ("Mobiles", "Smartphones", "realme 5g phone"),
    ("Laptops", "Laptops", "hp laptop"),
    ("Laptops", "Laptops", "dell laptop"),
    ("Laptops", "Laptops", "lenovo laptop"),
    ("Laptops", "Laptops", "macbook air"),
    ("Laptops", "Gaming Laptops", "asus gaming laptop"),
    ("Tablets & Mobile Accessories", "Tablets", "samsung galaxy tab"),
    ("Tablets & Mobile Accessories", "Tablets", "ipad"),
    ("Tablets & Mobile Accessories", "Mobile Accessories", "mobile charger fast charging"),
    ("Audio", "Earbuds", "boat earbuds"),
    ("Audio", "Headphones", "sony headphones"),
    ("Audio", "Speakers", "jbl bluetooth speaker"),
    ("Audio", "Soundbars", "soundbar"),
    ("Cameras", "Cameras", "canon camera"),
    ("Cameras", "Action Cameras", "gopro"),
    ("Gaming", "Consoles", "playstation 5"),
    ("Gaming", "Accessories", "gaming keyboard"),
    ("Gaming", "Accessories", "gaming mouse"),
    ("TV & Home", "Televisions", "samsung 55 inch 4k smart tv"),
    ("TV & Home", "Televisions", "lg oled tv"),
    ("Home & Kitchen", "Appliances", "air fryer"),
    ("Home & Kitchen", "Appliances", "mixer grinder"),
    ("Home & Kitchen", "Appliances", "microwave oven"),
    ("Home & Kitchen", "Appliances", "washing machine"),
    ("Home & Kitchen", "Appliances", "refrigerator"),
    ("Home & Kitchen", "Cookware", "non stick cookware set"),
    ("Fashion", "Men's Clothing", "men tshirt"),
    ("Fashion", "Men's Clothing", "men jeans"),
    ("Fashion", "Women's Clothing", "women kurti"),
    ("Fashion", "Women's Clothing", "women dress"),
    ("Footwear", "Shoes", "nike running shoes"),
    ("Footwear", "Shoes", "adidas sneakers"),
    ("Watches & Jewellery", "Watches", "titan watch"),
    ("Watches & Jewellery", "Smartwatches", "smartwatch"),
    ("Bags & Luggage", "Backpacks", "laptop backpack"),
    ("Skincare & Personal Care", "Skincare", "face moisturizer"),
    ("Skincare & Personal Care", "Skincare", "sunscreen spf 50"),
    ("Beauty & Makeup", "Makeup", "lipstick"),
    ("Sports & Fitness", "Fitness", "yoga mat"),
    ("Sports & Fitness", "Fitness", "dumbbell set"),
    ("Books & Stationery", "Books", "bestseller books"),
    ("Baby & Kids", "Toys", "lego set"),
]

# More specific searches improve catalog coverage without pretending one broad
# query can enumerate an entire market. SerpApi's Google Shopping engine returns
# one result page per query, so each line below is a separate quota-consuming
# search on its first run. Keep the per-run cap below the free hourly limit.
QUERIES += [
    ("Mobiles", "Smartphones", q) for q in [
        "iphone 17 256gb", "iphone 17 512gb", "iphone 17 pro 256gb",
        "iphone 17 pro max 256gb", "iphone 17 air", "iphone 16 256gb",
        "samsung galaxy s25 ultra", "samsung galaxy s25 plus",
        "samsung galaxy s25 256gb", "samsung galaxy z fold 7",
        "samsung galaxy z flip 7", "samsung galaxy a56 5g",
        "samsung galaxy a36 5g", "google pixel 10", "google pixel 10 pro",
        "google pixel 9a", "oneplus 13 5g", "oneplus 13r 5g",
        "oneplus nord 5", "xiaomi 15 ultra", "xiaomi 15 5g",
        "redmi note 14 pro plus 5g", "redmi note 14 pro 5g",
        "realme gt 7 pro", "realme 14 pro plus 5g", "vivo x200 pro",
        "vivo v50 5g", "oppo find x8 pro", "oppo reno 13 pro",
        "motorola edge 60 pro", "motorola razr 60 ultra", "nothing phone 3",
        "nothing phone 3a pro", "poco x7 pro 5g", "poco f7 ultra",
    ]
] + [
    ("Laptops", "Laptops", q) for q in [
        "macbook air m4", "macbook pro m4", "macbook air m3 15 inch",
        "hp pavilion laptop core i5", "hp victus gaming laptop",
        "hp omen gaming laptop", "dell inspiron 14 laptop",
        "dell xps 13 laptop", "dell g15 gaming laptop",
        "lenovo ideapad slim 5", "lenovo yoga 7 laptop",
        "lenovo legion 5 gaming laptop", "lenovo loq gaming laptop",
        "asus vivobook s 14 oled", "asus zenbook 14 oled",
        "asus tuf gaming laptop rtx 4060", "acer swift go 14",
        "acer aspire 7 gaming laptop", "acer predator helios neo 16",
        "msi thin gaming laptop", "microsoft surface laptop",
        "samsung galaxy book 5 pro", "infinix zerobook laptop",
        "laptop 16gb ram 512gb ssd",
    ]
] + [
    ("Tablets & Mobile Accessories", "Tablets", q) for q in [
        "ipad air m3", "ipad pro m4", "ipad 11th generation",
        "samsung galaxy tab s10 ultra", "samsung galaxy tab s10 fe",
        "oneplus pad 2", "xiaomi pad 7 pro", "lenovo tab p12",
        "redmi pad pro 5g", "realme pad 2",
    ]
] + [
    ("Audio", "Headphones", q) for q in [
        "sony wh-1000xm6 headphones", "sony wh-1000xm5 headphones",
        "bose quietcomfort ultra headphones", "apple airpods max usb c",
        "sennheiser momentum 4 headphones", "jbl tune 770nc headphones",
        "boat nirvana headphones", "soundcore q20i headphones",
    ]
] + [
    ("Audio", "Earbuds", q) for q in [
        "apple airpods pro 2 usb c", "samsung galaxy buds3 pro",
        "sony wf-1000xm5 earbuds", "oneplus buds 3", "realme buds air 6 pro",
        "boat airdopes 311 pro", "nothing ear 2024", "jbl live beam 3",
        "oppo enco air 4 pro",
    ]
] + [
    ("Watches & Jewellery", "Smartwatches", q) for q in [
        "apple watch series 11", "apple watch ultra 3", "apple watch se 3",
        "samsung galaxy watch 8", "samsung galaxy watch ultra",
        "google pixel watch 4", "garmin venu 3 smartwatch",
        "amazfit balance 2 smartwatch", "oneplus watch 3",
        "noise smartwatch amoled gps", "fire boltt smartwatch gps",
    ]
] + [
    ("Cameras", "Cameras", q) for q in [
        "canon eos r50 mirrorless camera", "canon eos r10 camera",
        "sony alpha a6700 camera", "sony alpha a7 iv camera",
        "nikon z50 ii camera", "nikon z6 iii camera",
        "fujifilm x100vi camera", "fujifilm x-s20 camera",
        "gopro hero 13 black", "dji osmo pocket 3 camera",
    ]
] + [
    ("TV & Home", "Televisions", q) for q in [
        "sony bravia 3 55 inch tv", "sony bravia 8 oled 55 inch tv",
        "samsung qled 55 inch 4k tv", "samsung neo qled 65 inch tv",
        "lg c4 oled 55 inch tv", "lg qned 55 inch tv",
        "tcl c755 55 inch mini led tv", "xiaomi x pro 55 inch tv",
        "hisense u7n 55 inch tv",
    ]
] + [
    ("Home & Kitchen", "Appliances", q) for q in [
        "lg 655 litre refrigerator", "samsung 653 litre refrigerator",
        "whirlpool 300 litre refrigerator", "bosch front load washing machine 8kg",
        "lg front load washing machine 9kg", "samsung front load washing machine 8kg",
        "daikin 1.5 ton 5 star inverter ac", "lg 1.5 ton 5 star dual inverter ac",
        "voltas 1.5 ton 5 star inverter ac", "dyson v15 vacuum cleaner",
        "philips air purifier series 3000i", "coway air purifier airmega",
        "philips air fryer 6.2 litre", "instant vortex air fryer",
        "prestige induction cooktop", "bosch dishwasher 13 place setting",
        "kent ro water purifier", "aquaguard ro water purifier",
    ]
] + [
    ("Footwear", "Shoes", q) for q in [
        "nike air max shoes men", "nike pegasus running shoes men",
        "adidas ultraboost running shoes", "adidas samba og shoes",
        "puma running shoes men", "asics gel kayano 31 shoes",
        "asics gel nimbus 26 running shoes", "new balance 574 shoes",
        "skechers walking shoes men", "crocs classic clog",
        "nike running shoes women", "adidas running shoes women",
    ]
] + [
    ("Fashion", "Clothing", q) for q in [
        "levis 511 slim fit jeans men", "levis 501 original jeans",
        "nike dri fit t shirt men", "adidas essentials hoodie men",
        "peter england formal shirt men", "manyavar kurta men",
        "biba kurta women", "w for woman kurta set",
        "zara women dress", "h and m women jeans",
        "under armour sports bra women", "puma women leggings",
    ]
] + [
    ("Skincare & Personal Care", "Skincare", q) for q in [
        "cerave moisturizing cream", "cetaphil gentle skin cleanser",
        "la roche posay sunscreen spf 50", "neutrogena ultra sheer sunscreen",
        "the ordinary niacinamide serum", "minimalist vitamin c serum",
        "dot and key cica sunscreen", "bioderma sensibio micellar water",
        "olaplex no 3 hair perfector", "dyson airwrap multi styler",
    ]
] + [
    ("Sports & Fitness", "Fitness", q) for q in [
        "decathlon adjustable dumbbells", "fitbit charge 6 fitness tracker",
        "cultsport smart treadmill", "decathlon exercise bike",
        "yonex badminton racket astrox", "cosco basketball size 7",
    ]
] + [
    ("Home & Kitchen", "Furniture", q) for q in [
        "ikea malm bed frame", "wakefit orthopaedic mattress queen",
        "urban ladder sofa 3 seater", "ikea office chair ergonomic",
        "godrej interio wardrobe", "ikea besta tv unit",
    ]
] + [
    ("Gaming", "Consoles", q) for q in [
        "playstation 5 slim disc edition", "xbox series x console",
        "nintendo switch oled console", "steam deck oled",
        "playstation portal remote player",
    ]
] + [
    ("Books & Stationery", "Books", q) for q in [
        "atomic habits paperback book", "ikigai paperback book",
        "harry potter paperback book box set", "classmate notebooks pack",
    ]
] + [
    ("Baby & Kids", "Toys", q) for q in [
        "lego technic car set", "hot wheels track set", "barbie dreamhouse",
        "nerf elite blaster", "fisher price infant toy",
    ]
]

# Fix store names so they match the stores your app already knows.
STORE_ALIASES = [
    ("amazon", "Amazon India"),
    ("flipkart", "Flipkart"),
    ("croma", "Croma"),
    ("reliance", "Reliance Digital"),
    ("vijay", "Vijay Sales"),
    ("myntra", "Myntra"),
    ("ajio", "Ajio"),
    ("nykaa", "Nykaa"),
    ("tata", "Tata CLiQ"),
    ("jiomart", "JioMart"),
    ("meesho", "Meesho"),
    ("firstcry", "FirstCry"),
    ("decathlon", "Decathlon"),
]


# --------------------------------------------------------------------------
# SerpApi + images
# --------------------------------------------------------------------------
class QuotaOrAuthError(Exception):
    pass


def serpapi_search(query, api_key, force_refresh=False):
    """One SerpApi search (costs 1 credit). Cached on disk."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_file = os.path.join(
        CACHE_DIR, hashlib.sha1(query.lower().encode()).hexdigest()[:16] + ".json"
    )
    if os.path.exists(cache_file) and not force_refresh:
        with open(cache_file, encoding="utf-8") as f:
            return json.load(f), False

    params = {
        "engine": "google_shopping",
        "q": query,
        "google_domain": "google.co.in",
        "gl": "in",
        "hl": "en",
        "api_key": api_key,
    }
    if force_refresh:
        params["no_cache"] = "true"
    url = SERPAPI_URL + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise QuotaOrAuthError("SerpApi rejected the API key (HTTP %d)." % exc.code)
        if exc.code == 429:
            raise QuotaOrAuthError("SerpApi limit reached (HTTP 429): hourly or monthly quota used up.")
        raise

    err = str(data.get("error", ""))
    if err and "hasn't returned any results" not in err:
        raise QuotaOrAuthError("SerpApi error: " + err)

    with open(cache_file, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data, True


def download_image(url, dest_dir=None):
    """Save a thumbnail locally and return its /static/... path (or None)."""
    dest_dir = dest_dir or IMAGE_DIR
    os.makedirs(dest_dir, exist_ok=True)
    name = hashlib.sha1(url.encode()).hexdigest()[:20]
    try:
        if url.startswith("data:image"):
            header, b64 = url.split(",", 1)
            ext = "png" if "png" in header else "webp" if "webp" in header else "jpg"
            blob = base64.b64decode(b64)
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 SmartCartAI"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                ctype = resp.headers.get("Content-Type", "")
                if not ctype.startswith("image"):
                    return None
                blob = resp.read()
            ext = "png" if "png" in ctype else "webp" if "webp" in ctype else "jpg"
        if len(blob) < 300:
            return None
        fname = f"{name}.{ext}"
        path = os.path.join(dest_dir, fname)
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(blob)
        return IMAGE_URL_PREFIX + fname
    except Exception:
        return None


# --------------------------------------------------------------------------
# normalising
# --------------------------------------------------------------------------
def normalise_store(source):
    s = (source or "").strip()
    low = s.lower()
    for key, proper in STORE_ALIASES:
        if key in low:
            return proper
    return s or "Online Store"


def guess_brand(title):
    first = re.split(r"[\s,\-|]+", (title or "").strip())[0]
    return first.strip() or "Generic"


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def normalise_result(item, category, subcategory):
    title = (item.get("title") or "").strip()
    price = to_float(item.get("extracted_price"))
    if not title or price <= 0:
        return None
    image = item.get("thumbnail") or item.get("serpapi_thumbnail")
    if not image:
        return None

    old = to_float(item.get("extracted_old_price"))
    mrp = old if old > price else price
    store = normalise_store(item.get("source"))
    pid = str(item.get("product_id") or hashlib.sha1(title.lower().encode()).hexdigest()[:12])

    specs = {
        "Brand": guess_brand(title),
        "Category": category,
        "Primary Marketplace": store,
        "Delivery": item.get("delivery"),
        "Tag": item.get("tag"),
    }
    return {
        "ext_id": f"serpapi-{pid}-{store}",
        "name": title,
        "category": category,
        "subcategory": subcategory,
        "brand": guess_brand(title),
        "platform": store,
        "price": price,
        "mrp": mrp,
        "rating": round(to_float(item.get("rating")), 1),
        "reviews": int(to_float(item.get("reviews"))),
        "product_url": item.get("product_link") or item.get("link") or "#",
        "description": title,
        "image_remote": image,
        "specs": {k: v for k, v in specs.items() if v},
    }


# --------------------------------------------------------------------------
# database
# --------------------------------------------------------------------------
def ensure_store(conn, name):
    row = conn.execute("SELECT id FROM stores WHERE name = ?", (name,)).fetchone()
    if row:
        return row[0]
    return conn.execute("INSERT INTO stores (name, website) VALUES (?, '')", (name,)).lastrowid


def already_imported(conn):
    return {
        r["spec_value"]: r["product_id"]
        for r in conn.execute(
            "SELECT product_id, spec_value FROM product_specs WHERE spec_name = 'External ID'"
        )
    }


def delete_demo_products(conn):
    """Remove every product that did not come from an importer."""
    keep = {
        r[0]
        for r in conn.execute(
            "SELECT product_id FROM product_specs WHERE spec_name = ?", (SOURCE_SPEC,)
        )
    }
    drop = [r[0] for r in conn.execute("SELECT id FROM products") if r[0] not in keep]
    related = [
        "product_images", "price_history", "store_prices", "product_specs",
        "product_categories", "product_attributes", "product_variants",
        "product_colors", "cart_items", "price_alerts",
    ]
    for i in range(0, len(drop), 500):
        chunk = drop[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for table in related:
            try:
                conn.execute(f"DELETE FROM {table} WHERE product_id IN ({marks})", chunk)
            except sqlite3.OperationalError:
                pass
        conn.execute(f"DELETE FROM products WHERE id IN ({marks})", chunk)
    return len(drop)


def insert_product(conn, p, image_path):
    now = datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    store_id = ensure_store(conn, p["platform"])
    pid = conn.execute(
        """
        INSERT INTO products
        (name, category, brand, platform, price, mrp, rating, reviews,
         review_text, product_url, description, image, stock, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 10, ?)
        """,
        (
            p["name"], p["category"], p["brand"], p["platform"], p["price"], p["mrp"],
            p["rating"], p["reviews"], p["product_url"], p["description"],
            image_path, now_str,
        ),
    ).lastrowid

    conn.execute(
        "INSERT OR IGNORE INTO product_images (product_id, image_url, image_order) VALUES (?, ?, 1)",
        (pid, image_path),
    )
    conn.execute(
        "INSERT OR IGNORE INTO product_categories (product_id, main_category, subcategory, segment) VALUES (?, ?, ?, ?)",
        (pid, p["category"], p["subcategory"], p["subcategory"]),
    )
    specs = dict(p["specs"])
    specs[SOURCE_SPEC] = "SerpApi Google Shopping"
    specs["External ID"] = p["ext_id"]
    for k, v in specs.items():
        conn.execute(
            "INSERT OR IGNORE INTO product_specs (product_id, spec_name, spec_value) VALUES (?, ?, ?)",
            (pid, str(k), str(v)),
        )
    conn.execute(
        """
        INSERT OR REPLACE INTO store_prices
        (product_id, store_id, store_name, price, product_url, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (pid, store_id, p["platform"], p["price"], p["product_url"], now_str),
    )
    # One real observation only - history is NOT invented.
    conn.execute(
        "INSERT INTO price_history (product_id, price, recorded_at) VALUES (?, ?, ?)",
        (pid, p["price"], now.strftime("%Y-%m-%d")),
    )
    return pid


def refresh_product(conn, product_id, p):
    """Save one fresh provider observation and update the product's current offer."""
    now = datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    store_id = ensure_store(conn, p["platform"])
    conn.execute(
        """
        UPDATE products
        SET name=?, brand=?, platform=?, price=?, mrp=?, rating=?, reviews=?,
            product_url=?, description=?, updated_at=?
        WHERE id=?
        """,
        (p["name"], p["brand"], p["platform"], p["price"], p["mrp"],
         p["rating"], p["reviews"], p["product_url"], p["description"],
         now_str, product_id),
    )
    existing_offer = conn.execute(
        "SELECT id FROM store_prices WHERE product_id=? AND store_name=? ORDER BY id DESC LIMIT 1",
        (product_id, p["platform"]),
    ).fetchone()
    offer_columns = {row[1] for row in conn.execute("PRAGMA table_info(store_prices)")}
    checked_column = "checked_at" if "checked_at" in offer_columns else (
        "recorded_at" if "recorded_at" in offer_columns else None
    )
    if existing_offer:
        assignments = "store_id=?, price=?, product_url=?"
        values = [store_id, p["price"], p["product_url"]]
        if checked_column:
            assignments += f', "{checked_column}"=?'
            values.append(now_str)
        values.append(existing_offer[0])
        conn.execute(f"UPDATE store_prices SET {assignments} WHERE id=?", values)
    else:
        insert_columns = ["product_id", "store_id", "store_name", "price", "product_url"]
        insert_values = [product_id, store_id, p["platform"], p["price"], p["product_url"]]
        if checked_column:
            insert_columns.append(checked_column)
            insert_values.append(now_str)
        names = ", ".join(f'"{column}"' for column in insert_columns)
        marks = ", ".join("?" for _ in insert_values)
        conn.execute(f"INSERT INTO store_prices ({names}) VALUES ({marks})", insert_values)

    observation_day = now.strftime("%Y-%m-%d")
    latest = conn.execute(
        "SELECT recorded_at FROM price_history WHERE product_id=? ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (product_id,),
    ).fetchone()
    if not latest or str(latest[0] or "")[:10] != observation_day:
        conn.execute(
            "INSERT INTO price_history (product_id, price, recorded_at, source) VALUES (?, ?, ?, ?)",
            (product_id, p["price"], now_str, "SerpApi Google Shopping"),
        )


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Import real products via SerpApi Google Shopping")
    ap.add_argument("--api-key", default=os.environ.get("SERPAPI_KEY"),
                    help="SerpApi key (or set env var SERPAPI_KEY)")
    ap.add_argument("--max-searches", type=int, default=45,
                    help="max NEW SerpApi searches this run (free plan = 250/month)")
    ap.add_argument("--replace-demo", action="store_true",
                    help="delete all fake/demo products first")
    ap.add_argument("--refresh-prices", action="store_true",
                    help="force live searches and record one price observation per product per day")
    ap.add_argument("--query", action="append", default=[],
                    help="run only matching query text (repeatable; useful for daily targeted refreshes)")
    ap.add_argument("--list", action="store_true", help="show queries and exit (0 searches)")
    ap.add_argument("--db", default=DATABASE)
    args = ap.parse_args()

    if args.list:
        for i, (cat, sub, q) in enumerate(QUERIES, 1):
            print(f"{i:2d}. [{cat} / {sub}]  {q}")
        print(f"\n{len(QUERIES)} queries = {len(QUERIES)} searches the first time.")
        return

    if not args.api_key:
        sys.exit('No API key. In PowerShell run:\n  $env:SERPAPI_KEY = "your-key"\nthen run this script again.')
    if not os.path.exists(args.db):
        sys.exit(f"Database not found: {args.db}")

    selected_queries = QUERIES
    if args.query:
        needles = [term.strip().casefold() for term in args.query if term.strip()]
        selected_queries = [entry for entry in QUERIES if any(n in entry[2].casefold() for n in needles)]
        if not selected_queries:
            sys.exit("No catalog queries matched --query. Use --list to see available query text.")

    backup = args.db.replace(".db", f"_backup_{datetime.now():%Y%m%d_%H%M%S}.db")
    shutil.copy2(args.db, backup)
    print(f"Backup saved: {backup}")

    conn = sqlite3.connect(args.db)
    used = added = skipped = no_image = refreshed = 0
    try:
        if args.replace_demo:
            print(f"Removed {delete_demo_products(conn)} old demo products")
        existing_ids = already_imported(conn)
        seen = set(existing_ids)

        for cat, sub, query in selected_queries:
            try:
                data, was_live = serpapi_search(
                    query, args.api_key, force_refresh=args.refresh_prices
                ) if used < args.max_searches \
                    else _cached_only(query)
            except QuotaOrAuthError as exc:
                print(f"\nStopped: {exc}")
                break
            if data is None:
                continue
            if was_live:
                used += 1

            results = data.get("shopping_results") or []
            n_new = 0
            for item in results:
                p = normalise_result(item, cat, sub)
                if not p:
                    continue
                if p["ext_id"] in seen:
                    if args.refresh_prices and was_live:
                        refresh_product(conn, existing_ids[p["ext_id"]], p)
                        refreshed += 1
                    skipped += 1
                    continue
                img = download_image(p["image_remote"])
                if not img:
                    no_image += 1
                    continue
                new_product_id = insert_product(conn, p, img)
                seen.add(p["ext_id"])
                existing_ids[p["ext_id"]] = new_product_id
                added += 1
                n_new += 1
            conn.commit()
            tag = "live" if was_live else "cache"
            print(f"[{tag}] {query:<35} +{n_new} products")
    finally:
        conn.commit()
        conn.close()

    print(f"\nDone. Added {added} products, skipped {skipped} duplicates, "
          f"{no_image} had no usable image, refreshed {refreshed} existing offers.")
    print(f"SerpApi searches used this run: {used}  (free plan: 250/month)")
    print("Now run:  python app.py")


def _cached_only(query):
    """Search budget used up: only read from cache, never call the API."""
    cache_file = os.path.join(
        CACHE_DIR, hashlib.sha1(query.lower().encode()).hexdigest()[:16] + ".json"
    )
    if os.path.exists(cache_file):
        with open(cache_file, encoding="utf-8") as f:
            return json.load(f), False
    return None, False


if __name__ == "__main__":
    main()
