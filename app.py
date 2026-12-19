import os
import re
import sqlite3
import secrets
import statistics
from functools import wraps
from datetime import datetime
 
from flask import (
    Flask, render_template, request, jsonify,
    redirect, url_for, session, flash, abort, Response
)
 
# =========================================================
# CONFIGURATION
# =========================================================
 
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "smartcart.db")
 
 
def load_env_file(path):
    """Tiny .env loader (no extra package needed). Existing env vars win."""
    if not os.path.exists(path):
        return
 
    with open(path, encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
 
            if not line or line.startswith("#") or "=" not in line:
                continue
 
            key, value = line.split("=", 1)
            os.environ.setdefault(
                key.strip(), value.strip().strip('"').strip("'")
            )
 
 
load_env_file(os.path.join(BASE_DIR, ".env"))
DATABASE = os.environ.get("SMARTCART_DB_PATH", DATABASE)
 
app = Flask(__name__)
app.secret_key = (
    os.environ.get("FLASK_SECRET_KEY")
    or os.environ.get("SMARTCART_SECRET_KEY")
    or "change-this-secret-before-production"
)
app.config["JSON_SORT_KEYS"] = False
if os.environ.get("SMARTCART_PUBLIC_DEMO") == "1":
    app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax")


@app.before_request
def disable_demo_auth_on_public_host():
    # The local OTP flow exposes codes to the client and is unsuitable for public login.
    if os.environ.get("SMARTCART_PUBLIC_DEMO") == "1" and request.endpoint in ("auth", "verify_otp"):
        return "Login is disabled in the public demo.", 503

 
PER_PAGE = 24
PLACEHOLDER = "/static/images/products/product-placeholder.svg"
 
# These hosts no longer serve images (loremflickr returns HTTP 401 and
# only gives random photos anyway), so we never send them to the browser.
BROKEN_IMAGE_HOSTS = ("loremflickr.com",)
 
# Local category pictures: static/images/products/<name>.svg
CATEGORY_IMAGES = [
    (("mobile", "phone", "smartphone"), "mobiles"),
    (("laptop", "computer"), "laptops"),
    (("audio", "headphone", "speaker", "earbud"), "audio"),
    (("camera",), "cameras"),
    (("gaming", "game", "console"), "gaming"),
    (("tv", "television", "home theatre"), "tv"),
    (("kitchen", "home", "appliance"), "home"),
    (("fashion", "cloth", "shirt", "shoe", "accessor", "wear"), "fashion"),
    (("skin", "beauty", "personal care", "daily"), "beauty"),
    (("book", "stationery"), "books"),
    (("electronic",), "electronics"),
]
 
try:
    from ml.predictor import forecast_monthly_prices
except Exception:
    forecast_monthly_prices = None

try:
    from ml.sentiment import analyze_product_value
except Exception:
    analyze_product_value = None

try:
    from ml.semantic_search import (
        extract_query_constraints,
        semantic_search_ids,
        semantic_substitutes,
    )
except Exception:
    extract_query_constraints = None
    semantic_search_ids = None
    semantic_substitutes = None

try:
    from ml.deal_detector import (
        analyze_deal_integrity,
        evaluate_forecast_accuracy,
    )
except Exception:
    analyze_deal_integrity = None
    evaluate_forecast_accuracy = None

try:
    from ml.copilot import build_copilot_bundle, parse_shopping_list
except Exception:
    build_copilot_bundle = None
    parse_shopping_list = None

try:
    from category_filters import (
        get_filters as dynamic_get_filters,
        get_category_data as dynamic_get_category_data,
    )
except Exception:
    dynamic_get_filters = None
    dynamic_get_category_data = None
 
 
# =========================================================
# DATABASE HELPERS
# =========================================================
 
def db():
    if not os.path.exists(DATABASE):
        raise FileNotFoundError(
            f"smartcart.db nahi mili: {DATABASE}"
        )
 
    conn = sqlite3.connect(DATABASE, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn
 
 
def table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)
    ).fetchone() is not None
 
 
def columns(conn, table):
    if not table_exists(conn, table):
        return set()
 
    return {
        row["name"]
        for row in conn.execute(f'PRAGMA table_info("{table}")')
    }
 
 
def ensure_feature_tables():
    """Missing helper tables banaye; existing products ko touch nahi karta."""
    conn = db()
 
    statements = [
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            price REAL NOT NULL,
            recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            source TEXT DEFAULT 'SmartCart'
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS stores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            website TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS store_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            store_id INTEGER,
            store_name TEXT,
            price REAL NOT NULL,
            product_url TEXT,
            checked_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS product_specs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            spec_name TEXT NOT NULL,
            spec_value TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS product_attributes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            attribute_name TEXT NOT NULL,
            attribute_value TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS product_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            image_url TEXT NOT NULL,
            image_order INTEGER DEFAULT 0,
            colour TEXT,
            color TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cart_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_key TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(owner_key, product_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS price_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_key TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            target_price REAL NOT NULL,
            contact TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ]
 
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()
 
 
def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default
 
 
def safe_float(value, default=0.0):
    try:
        number = float(value)
        if number != number or abs(number) == float("inf"):
            return default
        return number
    except (TypeError, ValueError, OverflowError):
        return default
 
 
def clean(value):
    return str(value or "").strip()
 
 
def money(value):
    return f"₹{safe_float(value):,.0f}"
 
 
# =========================================================
# CATEGORIES AND PRODUCT COUNT
# =========================================================
 
def get_categories():
    conn = db()
 
    try:
        if "category" not in columns(conn, "products"):
            return []
 
        return [
            row["category"]
            for row in conn.execute("""
                SELECT DISTINCT category
                FROM products
                WHERE TRIM(COALESCE(category, '')) <> ''
                ORDER BY category
            """).fetchall()
        ]
    finally:
        conn.close()
 
 
def get_product_count():
    conn = db()
 
    try:
        if not table_exists(conn, "products"):
            return 0
 
        return conn.execute(
            "SELECT COUNT(*) FROM products"
        ).fetchone()[0]
    finally:
        conn.close()
 
 
# =========================================================
# PRODUCT IMAGES
# =========================================================
 
def category_placeholder(category):
    """Local picture for a category (always works, no internet needed)."""
    text = clean(category).lower()
 
    for words, filename in CATEGORY_IMAGES:
        if any(word in text for word in words):
            return f"/img/category/{filename}.svg"
 
    return PLACEHOLDER
 
 
def is_usable_image(url):
    url = clean(url)
 
    if url.startswith(("/static/", "/img/")):
        return True
 
    return (
        url.startswith(("https://", "http://"))
        and not any(host in url for host in BROKEN_IMAGE_HOSTS)
    )
 
 
def product_image(row):
    keys = row.keys()
    image = clean(row["image"]) if "image" in keys else ""
 
    if is_usable_image(image):
        return image
 
    category = row["category"] if "category" in keys else ""
    return category_placeholder(category)
 
 
def get_product_images(conn, product_id):
    images = []
 
    if not table_exists(conn, "product_images"):
        return images
 
    cols = columns(conn, "product_images")
 
    if not {"image_url", "product_id"}.issubset(cols):
        return images
 
    order_col = "image_order" if "image_order" in cols else (
        "id" if "id" in cols else "product_id"
    )
    id_order = ", id" if "id" in cols else ""
 
    try:
        rows = conn.execute(
            f"""
            SELECT image_url
            FROM product_images
            WHERE product_id=?
            ORDER BY "{order_col}"{id_order}
            LIMIT 6
            """,
            (product_id,)
        ).fetchall()
 
        for row in rows:
            image = clean(row["image_url"])
 
            if is_usable_image(image) and image not in images:
                images.append(image)
 
    except sqlite3.Error:
        app.logger.exception("Product images read karne mein error")
 
    return images
 
 
# =========================================================
# PRODUCT SPECIFICATIONS
# =========================================================
 
def get_specs(conn, product_ids):
    result = {product_id: {} for product_id in product_ids}
 
    if not product_ids:
        return result
 
    marks = ",".join("?" for _ in product_ids)
 
    tables = [
        ("product_specs", "spec_name", "spec_value"),
        ("product_attributes", "attribute_name", "attribute_value"),
    ]
 
    for table, name_col, value_col in tables:
        if not table_exists(conn, table):
            continue
 
        cols = columns(conn, table)
 
        if not {
            "product_id", name_col, value_col
        }.issubset(cols):
            continue
 
        order_clause = " ORDER BY id" if "id" in cols else ""
 
        try:
            rows = conn.execute(
                f"""
                SELECT product_id,
                       "{name_col}" AS spec_name,
                       "{value_col}" AS spec_value
                FROM "{table}"
                WHERE product_id IN ({marks})
                {order_clause}
                """,
                product_ids
            ).fetchall()
 
            for row in rows:
                name = clean(row["spec_name"])
                value = clean(row["spec_value"])
 
                if name and value:
                    result.setdefault(
                        row["product_id"], {}
                    )[name] = value
 
        except sqlite3.Error:
            app.logger.exception(
                "Specifications read karne mein error: %s",
                table
            )
 
    return result
 
 
def get_product_images_batch(conn, product_ids):
    """Fetch up to 5 gallery image URLs per product in one query."""
    result = {pid: [] for pid in product_ids}
    if not product_ids or not table_exists(conn, "product_images"):
        return result

    cols = columns(conn, "product_images")
    if not {"image_url", "product_id"}.issubset(cols):
        return result

    order_col = "image_order" if "image_order" in cols else (
        "id" if "id" in cols else "product_id"
    )
    id_order = ", id" if "id" in cols else ""
    marks = ",".join("?" for _ in product_ids)
    try:
        rows = conn.execute(
            f"""
            SELECT product_id, image_url
            FROM product_images
            WHERE product_id IN ({marks})
            ORDER BY product_id, "{order_col}"{id_order}
            """,
            product_ids,
        ).fetchall()
        for row in rows:
            pid = row["product_id"]
            url = clean(row["image_url"])
            if is_usable_image(url) and url not in result[pid] and len(result[pid]) < 5:
                result[pid].append(url)
    except sqlite3.Error:
        app.logger.exception("Batch product images read error")
    return result


def prepare_products(conn, rows):
    products = [dict(row) for row in rows]
    ids = [product["id"] for product in products if "id" in product]
    specs = get_specs(conn, ids)
    images_map = get_product_images_batch(conn, ids)
 
    for product in products:
        product["price"] = safe_float(product.get("price"))
        product["mrp"] = safe_float(
            product.get("mrp"),
            product["price"]
        ) or product["price"]
 
        product["rating"] = safe_float(product.get("rating"))
        product["reviews"] = safe_int(product.get("reviews"))
        product["stock"] = safe_int(product.get("stock"), 1)
 
        mrp = product["mrp"]
        price = product["price"]
 
        product["discount"] = (
            round(max(0, (mrp - price) * 100 / mrp))
            if mrp > 0 else 0
        )
 
        product["image_url"] = product_image(product)
        # search/compare/deals/related templates read product.image
        product["image"] = product["image_url"]
        gallery = list(images_map.get(product.get("id"), []))
        if is_usable_image(product["image_url"]) and product["image_url"] not in gallery:
            gallery.insert(0, product["image_url"])
        product["images"] = gallery[:5] or [product["image_url"]]
        product["specs"] = specs.get(product.get("id"), {})
        product["specs_list"] = [
            {"name": key, "value": val}
            for key, val in product["specs"].items()
        ]
        product["attributes"] = product["specs"]
        product["savings_vs_mrp"] = round(max(0.0, mrp - price), 2)
        product["url"] = product.get("product_url") or "#"
        product["formatted_price"] = money(price)
 
    return products
# =========================================================
# SEARCH, FILTERING AND SORTING
# =========================================================
 
def fetch_products(
    query="",
    category="",
    brand="",
    min_price=None,
    max_price=None,
    min_rating=None,
    sort="relevance",
    page=1,
    limit=PER_PAGE,
    extra_filters=None,
    in_stock=False,
):
    conn = db()
 
    try:
        product_cols = columns(conn, "products")
 
        if not product_cols:
            return {
                "products": [],
                "total": 0,
                "page": 1,
                "per_page": limit,
                "pages": 1,
            }
 
        # Parse natural-language budget/rating hints like "phone under 20000".
        effective_query = query
        if query and extract_query_constraints:
            parsed_q, nl_max_price, nl_min_rating = extract_query_constraints(query)
            if parsed_q:
                effective_query = parsed_q
            if max_price is None and nl_max_price is not None:
                max_price = nl_max_price
            if min_rating is None and nl_min_rating is not None:
                min_rating = nl_min_rating

        where = []
        args = []

        # Search across available product text columns, with semantic fallback.
        semantic_ids = []
        if effective_query:
            searchable = [
                col for col in (
                    "name", "brand", "category", "description"
                )
                if col in product_cols
            ]

            like_where = []
            like_args = []
            for term in [
                term for term in re.split(r"\s+", effective_query) if term
            ]:
                if searchable:
                    conditions = [
                        f'COALESCE("{col}", \'\') LIKE ?'
                        for col in searchable
                    ]
                    like_where.append("(" + " OR ".join(conditions) + ")")
                    like_args.extend([f"%{term}%"] * len(searchable))

            if semantic_search_ids and sort == "relevance" and not extra_filters:
                semantic_ids = semantic_search_ids(
                    DATABASE,
                    effective_query,
                    limit=120,
                    max_price=max_price,
                    min_rating=min_rating,
                    category=category or None,
                )

            if like_where and semantic_ids:
                placeholders = ",".join("?" for _ in semantic_ids[:60])
                where.append(f"(({' AND '.join(like_where)}) OR id IN ({placeholders}))")
                args.extend(like_args)
                args.extend(semantic_ids[:60])
            elif like_where:
                where.extend(like_where)
                args.extend(like_args)
            elif semantic_ids:
                placeholders = ",".join("?" for _ in semantic_ids[:60])
                where.append(f"id IN ({placeholders})")
                args.extend(semantic_ids[:60])
 
        # Brand filter supports single string or list of selected brands.
        if isinstance(brand, (list, tuple)):
            brand_list = [clean(b) for b in brand if clean(b)]
            if brand_list and "brand" in product_cols:
                placeholders = ",".join("?" for _ in brand_list)
                where.append(f'"brand" IN ({placeholders})')
                args.extend(brand_list)
            brand_for_loop = ""
        else:
            brand_for_loop = brand

        # Standard filters.
        for field, value, operator in [
            ("category", category, "="),
            ("brand", brand_for_loop, "="),
            ("price", min_price, ">="),
            ("price", max_price, "<="),
            ("rating", min_rating, ">="),
        ]:
            if (
                value is not None
                and value != ""
                and field in product_cols
            ):
                where.append(f'"{field}" {operator} ?')
                args.append(value)

        if in_stock and "stock" in product_cols:
            where.append('COALESCE("stock", 0) > 0')
 
        # Dynamic category filters.
        reserved_fields = {
            "id", "name", "description", "image",
            "image_url", "product_url",
        }
 
        for key, values in (extra_filters or {}).items():
            if (
                key not in product_cols
                or key in reserved_fields
                or key in {
                    "category", "brand", "price", "rating"
                }
            ):
                continue
 
            if not isinstance(values, list):
                values = [values]
 
            values = [
                clean(value)
                for value in values
                if clean(value)
            ]
 
            if values:
                placeholders = ",".join("?" for _ in values)
                where.append(
                    f'CAST("{key}" AS TEXT) IN ({placeholders})'
                )
                args.extend(values)
 
        clause = (
            " WHERE " + " AND ".join(where)
            if where else ""
        )
 
        # Only fixed, trusted SQL order expressions are used.
        sort_options = {
            "price_asc": "price ASC",
            "price_low": "price ASC",
            "price_desc": "price DESC",
            "price_high": "price DESC",
            "rating": "rating DESC, reviews DESC",
            "discount": "(COALESCE(mrp, price)-price) DESC",
            "newest": "id DESC",
            "relevance": "rating DESC, reviews DESC",
        }
 
        if sort == "newest" and "updated_at" in product_cols:
            order = "updated_at DESC"
        else:
            order = sort_options.get(
                sort,
                "name COLLATE NOCASE ASC"
            )
 
        if (
            order.startswith("name")
            and "name" not in product_cols
        ):
            order = "id DESC" if "id" in product_cols else "rowid DESC"
 
        total = conn.execute(
            "SELECT COUNT(*) FROM products" + clause,
            args
        ).fetchone()[0]
 
        page = max(1, safe_int(page, 1))
        limit = min(100, max(1, safe_int(limit, PER_PAGE)))
 
        rows = conn.execute(
            "SELECT * FROM products"
            + clause
            + f" ORDER BY {order} LIMIT ? OFFSET ?",
            args + [limit, (page - 1) * limit]
        ).fetchall()
 
        return {
            "products": prepare_products(conn, rows),
            "total": total,
            "page": page,
            "per_page": limit,
            "pages": max(1, (total + limit - 1) // limit),
        }
 
    finally:
        conn.close()
 
 
def get_product(product_id):
    conn = db()
 
    try:
        row = conn.execute(
            "SELECT * FROM products WHERE id=?",
            (product_id,)
        ).fetchone()
 
        if not row:
            return None
 
        product = prepare_products(conn, [row])[0]
        images = get_product_images(conn, product_id)
 
        if (
            is_usable_image(product["image_url"])
            and not product["image_url"].endswith(".svg")
            and product["image_url"] not in images
        ):
            images.insert(0, product["image_url"])
 
        product["images"] = images or [product["image_url"]]
        return product
 
    finally:
        conn.close()
 
 
# =========================================================
# PRICE HISTORY AND STORE COMPARISON
# =========================================================
 
def get_price_history(product_id):
    conn = db()
 
    try:
        if not table_exists(conn, "price_history"):
            return []
 
        cols = columns(conn, "price_history")
 
        if not {"product_id", "price"}.issubset(cols):
            return []
 
        date_col = (
            "recorded_at"
            if "recorded_at" in cols
            else ("id" if "id" in cols else "product_id")
        )
 
        rows = conn.execute(
            f"""
            SELECT *
            FROM price_history
            WHERE product_id=?
            ORDER BY "{date_col}" ASC
            LIMIT 500
            """,
            (product_id,)
        ).fetchall()
 
        return [dict(row) for row in rows]
 
    finally:
        conn.close()
 
 
def get_store_prices(product_id):
    conn = db()

    try:
        if not table_exists(conn, "store_prices"):
            return []

        cols = columns(conn, "store_prices")

        if not {"product_id", "price"}.issubset(cols):
            return []

        has_stores = table_exists(conn, "stores")
        if has_stores and "store_id" in cols:
            store_name_expr = (
                "COALESCE(NULLIF(TRIM(sp.store_name), ''), s.name, 'SmartCart Store')"
                if "store_name" in cols
                else "COALESCE(s.name, 'SmartCart Store')"
            )
            rows = conn.execute(
                f"""
                SELECT sp.*,
                       {store_name_expr} AS store_name
                FROM store_prices sp
                LEFT JOIN stores s ON s.id = sp.store_id
                WHERE sp.product_id=?
                ORDER BY sp.price ASC
                """,
                (product_id,)
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT *
                FROM store_prices
                WHERE product_id=?
                ORDER BY price ASC
                """,
                (product_id,)
            ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()
 
 
def price_intelligence(product, history, target_months=None, store_prices=None):
    """Compute historical stats, ML monthly forecast, and best-time-to-buy signal."""
    if forecast_monthly_prices:
        prediction = forecast_monthly_prices(
            current_price=product["price"],
            history=history,
            category=product.get("category", ""),
            product_id=product.get("id", 0),
            mrp=product.get("mrp"),
            months_ahead=6,
            target_months=target_months,
            product_name=product.get("name", ""),
        )
        effective_history = prediction.get("effective_history") or history
    else:
        prediction = {
            "forecast": [],
            "best_month": None,
            "best_savings": 0.0,
            "best_savings_pct": 0.0,
            "signal": "COMPARE",
            "trend": "Not enough historical data",
            "suggestion": "Compare available store prices before buying.",
            "selected_prediction": None,
            "data_source": "none",
            "note": "Forecast model unavailable.",
        }
        effective_history = history

    prices = [
        safe_float(item.get("price"))
        for item in effective_history
        if safe_float(item.get("price")) > 0
    ]

    if prices:
        low = min(prices)
        high = max(prices)
        average = round(statistics.mean(prices), 2)
    else:
        low = high = average = product["price"]

    deal_integrity = (
        analyze_deal_integrity(product, history=effective_history, store_prices=store_prices)
        if analyze_deal_integrity
        else {"badge": "PRICE TRACKED", "status": "fair", "trust_score": 75, "reason": ""}
    )

    return {
        "history": effective_history,
        "chart_history": effective_history or [{
            "price": product["price"],
            "date": datetime.now().strftime("%Y-%m-%d"),
            "label": "Now · listed price",
            "is_current": True,
        }],
        "raw_history_count": len(history or []),
        "low": low,
        "high": high,
        "average": average,
        "trend": prediction["trend"],
        "signal": prediction["signal"],
        "suggestion": prediction["suggestion"],
        "forecast": prediction["forecast"],
        "best_month": prediction.get("best_month"),
        "best_savings": prediction.get("best_savings", 0.0),
        "best_savings_pct": prediction.get("best_savings_pct", 0.0),
        "selected_prediction": prediction.get("selected_prediction"),
        "data_source": prediction.get("data_source", "none"),
        "note": prediction.get("note", ""),
        "deal_integrity": deal_integrity,
    }


def get_cheaper_alternatives(product, limit=4):
    """Find semantically similar, higher-rated, cheaper products to help save money."""
    category = clean(product.get("category"))
    price = safe_float(product.get("price"))
    if not category or price <= 0:
        return []

    semantic_ids = []
    if semantic_substitutes:
        try:
            semantic_ids = semantic_substitutes(DATABASE, product, max_price=price * 0.96, limit=limit)
        except Exception:
            semantic_ids = []

    conn = db()
    try:
        rows = []
        if semantic_ids:
            marks = ",".join("?" for _ in semantic_ids)
            rows = conn.execute(
                f"SELECT * FROM products WHERE id IN ({marks}) AND price > 0 AND price < ?",
                semantic_ids + [price],
            ).fetchall()

        if len(rows) < limit:
            seen = {r["id"] for r in rows}
            fallback_rows = conn.execute(
                """
                SELECT *
                FROM products
                WHERE category = ?
                  AND id != ?
                  AND price > 0
                  AND price < ?
                ORDER BY rating DESC, price ASC
                LIMIT ?
                """,
                (category, product["id"], price, limit * 2),
            ).fetchall()
            for r in fallback_rows:
                if r["id"] not in seen:
                    rows.append(r)
                    seen.add(r["id"])
                if len(rows) >= limit:
                    break

        alternatives = prepare_products(conn, rows[:limit])
        for alt in alternatives:
            alt["extra_saving"] = round(max(0.0, price - alt["price"]), 2)
        return alternatives
    except sqlite3.Error:
        app.logger.exception("Cheaper alternatives lookup failed")
        return []
    finally:
        conn.close()


def get_similar_different_brand_products(product, limit=8):
    """Suggest similar products in the same category strictly from different competing brands."""
    pid = safe_int(product.get("id"))
    category = clean(product.get("category"))
    brand = clean(product.get("brand"))
    price = safe_float(product.get("price"))
    name = clean(product.get("name"))

    if not category:
        return []

    semantic_order = {}
    if semantic_search_ids and name:
        try:
            sem_ids = semantic_search_ids(
                DATABASE,
                query=f"{name} {category}",
                limit=80,
                category=category,
            )
            semantic_order = {sid: idx for idx, sid in enumerate(sem_ids)}
        except Exception:
            semantic_order = {}

    conn = db()
    try:
        rows = conn.execute(
            """
            SELECT *
            FROM products
            WHERE category = ?
              AND id != ?
              AND LOWER(TRIM(COALESCE(brand, ''))) != LOWER(?)
              AND TRIM(COALESCE(brand, '')) <> ''
            ORDER BY rating DESC, reviews DESC
            LIMIT 120
            """,
            (category, pid, brand),
        ).fetchall()

        if not rows:
            return []

        candidates = prepare_products(conn, rows)

        def score_candidate(item):
            sem_rank = semantic_order.get(item["id"], 999)
            sem_score = max(0.0, 1.0 - (sem_rank / 80.0)) if sem_rank < 999 else 0.0
            if price > 0 and item["price"] > 0:
                ratio = abs(item["price"] - price) / max(price, 1.0)
                price_score = max(0.0, 1.0 - min(ratio, 1.5) / 1.5)
            else:
                price_score = 0.3
            rating_score = min(1.0, item["rating"] / 5.0)
            return (sem_score * 0.45) + (price_score * 0.35) + (rating_score * 0.20)

        candidates.sort(key=score_candidate, reverse=True)

        # Pick 1 top product per distinct brand first for rich cross-brand variety
        picked = []
        seen_brands = set()
        seen_ids = set()
        for item in candidates:
            bkey = clean(item.get("brand")).lower()
            if bkey and bkey not in seen_brands:
                seen_brands.add(bkey)
                seen_ids.add(item["id"])
                picked.append(item)
                if len(picked) >= limit:
                    break

        if len(picked) < limit:
            for item in candidates:
                if item["id"] not in seen_ids:
                    seen_ids.add(item["id"])
                    picked.append(item)
                    if len(picked) >= limit:
                        break

        for item in picked:
            diff = round(item["price"] - price, 2) if price > 0 else 0.0
            item["price_diff"] = diff
            item["abs_price_diff"] = round(abs(diff), 2)
        return picked
    except sqlite3.Error:
        app.logger.exception("Different-brand similar products lookup failed")
        return []
    finally:
        conn.close()


def get_owner_key():
    """Return a stable owner key for cart & price alerts (logged-in user or session token)."""
    if session.get("user"):
        return f"user:{session['user']}"
    if "guest_token" not in session:
        session["guest_token"] = secrets.token_hex(12)
    return f"guest:{session['guest_token']}"


BANK_CARD_OFFERS = {
    "HDFC": ("HDFC Bank Card (10% off up to ₹1,500)", 0.10, 1500.0),
    "SBI": ("SBI Card (10% off up to ₹1,250)", 0.10, 1250.0),
    "ICICI": ("ICICI Bank Card (5% cashback up to ₹1,000)", 0.05, 1000.0),
    "AXIS": ("Axis Bank Card (5% cashback up to ₹1,000)", 0.05, 1000.0),
}


def get_cart_summary(owner_key=None, target_budget=None, card_code=None):
    """Build full Smart Cart breakdown with store split optimization, card discounts, and savings."""
    ensure_feature_tables()
    key = owner_key or get_owner_key()
    conn = db()
    try:
        rows = conn.execute(
            """
            SELECT ci.product_id, ci.quantity
            FROM cart_items ci
            WHERE ci.owner_key = ?
            ORDER BY ci.id DESC
            """,
            (key,),
        ).fetchall()
    finally:
        conn.close()

    items = []
    total_mrp = 0.0
    total_listed = 0.0
    total_best_store = 0.0
    total_best_future = 0.0
    single_store_totals = {}

    for row in rows:
        product = get_product(row["product_id"])
        if not product:
            continue
        qty = max(1, safe_int(row["quantity"], 1))
        stores = get_store_prices(product["id"])
        history = get_price_history(product["id"])
        intel = price_intelligence(product, history, target_months=3, store_prices=stores)

        cheapest_store = None
        best_unit_price = product["price"]
        item_store_map = {}
        if stores:
            valid = [s for s in stores if safe_float(s.get("price")) > 0]
            for s in valid:
                sname = s.get("store_name") or s.get("name") or "SmartCart Store"
                item_store_map[sname] = safe_float(s["price"])
            if valid:
                cheapest_entry = min(valid, key=lambda s: safe_float(s["price"]))
                cheapest_store = cheapest_entry.get("store_name") or cheapest_entry.get("name") or "Best Store"
                best_unit_price = min(product["price"], safe_float(cheapest_entry["price"]))

        for sname in ("Amazon India", "Flipkart", "Myntra", "Ajio", "Nykaa", "Meesho", "Croma"):
            unit_for_store = item_store_map.get(sname, product["price"])
            single_store_totals[sname] = round(
                single_store_totals.get(sname, 0.0) + (unit_for_store * qty),
                2,
            )

        best_month = intel.get("best_month") or {}
        future_unit_price = min(
            best_unit_price,
            safe_float(best_month.get("price"), best_unit_price),
        )

        line_mrp = product["mrp"] * qty
        line_listed = product["price"] * qty
        line_best_store = best_unit_price * qty
        line_best_future = future_unit_price * qty

        total_mrp += line_mrp
        total_listed += line_listed
        total_best_store += line_best_store
        total_best_future += line_best_future

        items.append({
            "product": product,
            "quantity": qty,
            "cheapest_store": cheapest_store,
            "best_store_unit": round(best_unit_price, 2),
            "store_saving": round(max(0.0, line_listed - line_best_store), 2),
            "line_total": round(line_listed, 2),
            "line_best_store": round(line_best_store, 2),
            "intelligence": intel,
            "alternatives": get_cheaper_alternatives(product, limit=2),
        })

    mrp_savings = round(max(0.0, total_mrp - total_listed), 2)
    store_extra_savings = round(max(0.0, total_listed - total_best_store), 2)
    timing_extra_savings = round(max(0.0, total_best_store - total_best_future), 2)

    card_key = clean(card_code).upper()
    card_discount = 0.0
    card_label = ""
    if card_key in BANK_CARD_OFFERS and total_best_store > 0:
        card_label, pct, cap = BANK_CARD_OFFERS[card_key]
        card_discount = round(min(cap, total_best_store * pct), 2)

    final_after_card = round(max(0.0, total_best_store - card_discount), 2)
    over_budget = (
        round(max(0.0, final_after_card - safe_float(target_budget)), 2)
        if target_budget and safe_float(target_budget) > 0
        else 0.0
    )

    best_single_store = (
        min(single_store_totals.items(), key=lambda kv: kv[1])
        if single_store_totals and items
        else None
    )

    return {
        "items": items,
        "item_count": sum(item["quantity"] for item in items),
        "total_mrp": round(total_mrp, 2),
        "total_listed": round(total_listed, 2),
        "total_best_store": round(total_best_store, 2),
        "total_best_future": round(total_best_future, 2),
        "mrp_savings": mrp_savings,
        "store_extra_savings": store_extra_savings,
        "timing_extra_savings": timing_extra_savings,
        "card_code": card_key,
        "card_label": card_label,
        "card_discount": card_discount,
        "final_after_card": final_after_card,
        "single_store_totals": single_store_totals,
        "best_single_store": best_single_store,
        "split_vs_single_saving": (
            round(max(0.0, best_single_store[1] - total_best_store), 2)
            if best_single_store
            else 0.0
        ),
        "total_possible_savings": round(
            mrp_savings + store_extra_savings + timing_extra_savings + card_discount, 2
        ),
        "target_budget": safe_float(target_budget) if target_budget else None,
        "over_budget": over_budget,
    }


def get_user_counts():
    """Return cart item count and active price alert count for the navbar."""
    if not os.path.exists(DATABASE):
        return 0, 0
    owner = (
        f"user:{session['user']}"
        if session.get("user")
        else (f"guest:{session['guest_token']}" if session.get("guest_token") else None)
    )
    if not owner:
        return 0, 0
    conn = db()
    try:
        cart_count = 0
        alert_count = 0
        if table_exists(conn, "cart_items"):
            cart_count = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) FROM cart_items WHERE owner_key = ?",
                (owner,),
            ).fetchone()[0]
        if table_exists(conn, "price_alerts"):
            alert_count = conn.execute(
                "SELECT COUNT(*) FROM price_alerts WHERE owner_key = ?",
                (owner,),
            ).fetchone()[0]
        return safe_int(cart_count), safe_int(alert_count)
    except sqlite3.Error:
        return 0, 0
    finally:
        conn.close()
 
 
# =========================================================
# DYNAMIC CATEGORY FILTERS
# =========================================================
 
def get_dynamic_filter_data(category="", subcategory=""):
    categories = get_categories()
 
    if dynamic_get_category_data and dynamic_get_filters:
        try:
            category_data = dynamic_get_category_data(
                main_category=category or None,
                subcategory=subcategory or None,
            )
 
            filters = dynamic_get_filters(
                main_category=category or None,
                subcategory=subcategory or None,
            )
 
            if filters:
                return category_data, filters
 
        except Exception:
            app.logger.exception("Dynamic filters fallback")
 
    conn = db()
 
    try:
        if "brand" not in columns(conn, "products"):
            brands = []
 
        elif category:
            rows = conn.execute(
                """
                SELECT DISTINCT brand
                FROM products
                WHERE category=?
                  AND COALESCE(brand, '') <> ''
                ORDER BY brand
                """,
                (category,)
            ).fetchall()
            brands = [row["brand"] for row in rows]
 
        else:
            rows = conn.execute("""
                SELECT DISTINCT brand
                FROM products
                WHERE COALESCE(brand, '') <> ''
                ORDER BY brand
            """).fetchall()
            brands = [row["brand"] for row in rows]
 
    finally:
        conn.close()
 
    category_data = {
        "categories": categories,
        "brands": brands,
        "subcategories": [],
    }
 
    filters = [{
        "key": "brand",
        "label": "Brand",
        "type": "checkbox",
        "options": brands,
    }]
 
    return category_data, filters
# =========================================================
# TEMPLATE GLOBALS AND AUTH DECORATOR
# =========================================================
 
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            flash("Is feature ke liye pehle login karein.", "info")
            return redirect(url_for("auth"))
        return view(*args, **kwargs)
    return wrapped
 
 
@app.context_processor
def inject_globals():
    count = 0

    if os.path.exists(DATABASE):
        try:
            count = get_product_count()
        except Exception:
            app.logger.exception("Product count unavailable")

    cart_count, alert_count = get_user_counts()

    return {
        "current_user": session.get("user"),
        "public_demo": os.environ.get("SMARTCART_PUBLIC_DEMO") == "1",
        "money": money,
        "product_count": count,
        "cart_count": cart_count,
        "alert_count": alert_count,
        "now": datetime.now(),
    }
 
 
# =========================================================
# HOME
# =========================================================
 
@app.route("/")
def index():
    popular = fetch_products(
        sort="rating", limit=8
    )["products"]
 
    newest = fetch_products(
        sort="newest", limit=12
    )["products"]
 
    all_deals = fetch_products(
        sort="discount", limit=40
    )["products"]
 
    deals = [
        product for product in all_deals
        if product["discount"] > 0
    ][:8]
 
    return render_template(
        "index.html",
        products=newest,
        featured_products=popular,
        deals=deals,
        categories=get_categories(),
        product_count=get_product_count(),
    )
 
 
# =========================================================
# SEARCH
# =========================================================
 
@app.route("/search")
def search():
    query = clean(request.args.get("q"))
    category = clean(request.args.get("category"))
    subcategory = clean(request.args.get("subcategory"))
    selected_brands = [
        clean(b) for b in request.args.getlist("brand") if clean(b)
    ]
    brand = selected_brands[0] if len(selected_brands) == 1 else ""
    sort = clean(request.args.get("sort", "relevance"))

    min_price = request.args.get("min_price", type=float)
    max_price = request.args.get("max_price", type=float)
    rating = (
        request.args.get("min_rating", type=float)
        or request.args.get("rating", type=float)
    )
    in_stock = bool(clean(request.args.get("stock")))
    page = request.args.get("page", 1, type=int)

    selected_filter_values = {
        key: request.args.getlist(key)
        for key in request.args.keys()
    }

    reserved = {
        "q", "category", "subcategory", "brand", "sort",
        "min_price", "max_price", "rating", "min_rating",
        "stock", "page", "id", "ids",
    }

    extra_filters = {
        key: request.args.getlist(key)
        for key in request.args.keys()
        if key not in reserved
    }

    result = fetch_products(
        query=query,
        category=category,
        brand=selected_brands if selected_brands else "",
        min_price=min_price,
        max_price=max_price,
        min_rating=rating,
        sort=sort,
        page=page,
        limit=PER_PAGE,
        extra_filters=extra_filters,
        in_stock=in_stock,
    )

    category_data, dynamic_filters = get_dynamic_filter_data(
        category,
        subcategory,
    )

    return render_template(
        "search.html",
        **result,
        total_results=result["total"],
        total_pages=result["pages"],
        query=query,
        q=query,
        category=category,
        subcategory=subcategory,
        selected_category=category,
        brand=brand,
        brands=category_data.get("brands", []),
        sort=sort,
        categories=get_categories(),
        category_data=category_data,
        dynamic_filters=dynamic_filters,
        filters=dynamic_filters,
        selected_filter_values=selected_filter_values,
        min_price=min_price,
        max_price=max_price,
        rating=rating,
    )


# =========================================================
# PRODUCT DETAIL
# =========================================================

@app.route("/product/<int:product_id>")
def product_detail(product_id):
    product = get_product(product_id)

    if not product:
        abort(404)

    target_months = request.args.get("months", default=3, type=int)
    target_months = max(0, min(12, target_months))

    different_brand_products = get_similar_different_brand_products(product, limit=8)
    if different_brand_products:
        related = different_brand_products
    else:
        related = fetch_products(
            category=product.get("category", ""),
            sort="rating",
            limit=8,
        )["products"]
        related = [
            item for item in related
            if item["id"] != product_id
        ][:6]

    history = get_price_history(product_id)
    store_prices = get_store_prices(product_id)
    intelligence = price_intelligence(
        product,
        history,
        target_months=target_months,
        store_prices=store_prices,
    )

    value_analysis = (
        analyze_product_value(product, store_prices=store_prices, intelligence=intelligence)
        if analyze_product_value
        else {}
    )
    alternatives = get_cheaper_alternatives(product, limit=4)

    return render_template(
        "product_detail.html",
        product=product,
        images=product.get("images", []),
        related_products=related,
        related=related,
        different_brand_products=different_brand_products,
        history=intelligence["history"],
        chart_history=intelligence["chart_history"],
        price_history=intelligence["history"],
        forecast=intelligence["forecast"],
        prediction_available=bool(intelligence["forecast"]),
        store_prices=store_prices,
        stores=store_prices,
        intelligence=intelligence,
        price_intelligence=intelligence,
        price_data=intelligence,
        value_analysis=value_analysis,
        alternatives=alternatives,
        target_months=target_months,
        specs=product.get("specs_list", []),
    )


# =========================================================
# COMPARE 2–4 PRODUCTS
# =========================================================

def requested_product_ids():
    raw_ids = (
        request.args.getlist("id")
        + clean(request.args.get("ids")).split(",")
    )

    ids = []

    for raw in raw_ids:
        product_id = safe_int(raw)

        if product_id > 0 and product_id not in ids:
            ids.append(product_id)

    if not ids and session.get("compare_ids"):
        for raw in session.get("compare_ids", []):
            product_id = safe_int(raw)
            if product_id > 0 and product_id not in ids:
                ids.append(product_id)

    return ids[:4]


@app.route("/compare")
def compare():
    ids = requested_product_ids()
    if ids:
        session["compare_ids"] = ids

    products = [
        product
        for product in (get_product(pid) for pid in ids)
        if product
    ]
    store_comparisons = [
        {"product_id": p["id"], "stores": get_store_prices(p["id"])}
        for p in products
    ]

    return render_template(
        "compare.html",
        products=products,
        store_comparisons=store_comparisons,
        categories=get_categories(),
    )


@app.route("/add-to-compare/<int:product_id>")
def add_to_compare(product_id):
    if not get_product(product_id):
        abort(404)

    ids = requested_product_ids()

    if product_id not in ids:
        ids.append(product_id)

    ids = ids[:4]
    session["compare_ids"] = ids

    return redirect(
        url_for("compare", ids=",".join(str(i) for i in ids))
    )


@app.route("/remove-from-compare/<int:product_id>")
def remove_from_compare(product_id):
    ids = [i for i in requested_product_ids() if i != product_id]
    session["compare_ids"] = ids
    return redirect(
        url_for("compare", ids=",".join(str(i) for i in ids)) if ids else url_for("compare")
    )
 
 
# =========================================================
# DEALS
# =========================================================
 
@app.route("/deals")
def deals():
    category = clean(request.args.get("category"))
    page = request.args.get("page", 1, type=int)
 
    result = fetch_products(
        category=category,
        sort="discount",
        page=page,
        limit=PER_PAGE,
    )
 
    products = [
        product for product in result["products"]
        if product["discount"] > 0
    ]
 
    return render_template(
        "deals.html",
        products=products,
        deals=products,
        categories=get_categories(),
        category=category,
        total=result["total"],
        page=result["page"],
        pages=result["pages"],
        per_page=result["per_page"],
    )
 
 
# =========================================================
# ABOUT
# =========================================================
 
@app.route("/about")
def about():
    count = get_product_count()
 
    conn = db()
    try:
        category_count = conn.execute(
            "SELECT COUNT(DISTINCT category) FROM products"
        ).fetchone()[0]
    finally:
        conn.close()
 
    return render_template(
        "about.html",
        product_count=count,
        category_count=category_count,
    )
 
 
# =========================================================
# DEMO OTP AUTHENTICATION
# OTP terminal par print hota hai; SMS/email send nahi hota.
# =========================================================
 
@app.route("/auth", methods=["GET", "POST"])
def auth():
    if request.method == "POST":
        phone = clean(request.form.get("phone"))
        email = clean(request.form.get("email"))
        identity = phone or email
 
        if not identity:
            flash("Phone ya email enter karein.", "warning")
            return render_template("auth.html")
 
        otp = f"{secrets.randbelow(1000000):06d}"
 
        session["otp"] = otp
        session["auth_phone"] = phone
        session["auth_email"] = email
 
        app.logger.warning(
            "SMARTCART DEMO OTP for %s: %s",
            identity,
            otp,
        )
 
        print(f"\nSMARTCART DEMO OTP for {identity}: {otp}\n")
 
        flash(
            "Demo OTP terminal mein print hua hai. SMS/email send nahi hua.",
            "info",
        )
 
        return render_template(
            "auth.html",
            otp_sent=True,
            phone=phone,
            email=email,
        )
 
    return render_template("auth.html")
 
 
@app.route("/verify-otp", methods=["POST"])
def verify_otp():
    entered = clean(request.form.get("otp"))
    saved = session.get("otp")
 
    if not saved or entered != saved:
        flash("OTP missing ya galat hai.", "danger")
        return redirect(url_for("auth"))
 
    session["user"] = (
        session.get("auth_phone")
        or session.get("auth_email")
        or "SmartCart User"
    )
 
    session.pop("otp", None)
 
    flash("Demo login successful.", "success")
    return redirect(url_for("index"))
 
 
@app.route("/logout")
def logout():
    for key in (
        "user", "otp", "auth_phone", "auth_email"
    ):
        session.pop(key, None)
 
    flash("Aap logout ho gaye hain.", "success")
    return redirect(url_for("index"))
# =========================================================
# JSON API: CATEGORIES
# =========================================================
 
@app.route("/api/categories")
def api_categories():
    return jsonify(
        success=True,
        categories=get_categories(),
    )
 
 
# =========================================================
# JSON API: FILTERS
# =========================================================
 
@app.route("/api/filters")
def api_filters():
    category = clean(request.args.get("category"))
    subcategory = clean(request.args.get("subcategory"))
 
    category_data, filters = get_dynamic_filter_data(
        category,
        subcategory,
    )
 
    return jsonify(
        success=True,
        category_data=category_data,
        filters=filters,
    )
 
 
# =========================================================
# JSON API: PRODUCTS
# =========================================================
 
@app.route("/api/products")
def api_products():
    limit = min(
        100,
        max(1, request.args.get("limit", 24, type=int)),
    )
 
    result = fetch_products(
        query=clean(request.args.get("q")),
        category=clean(request.args.get("category")),
        brand=clean(request.args.get("brand")),
        min_price=request.args.get("min_price", type=float),
        max_price=request.args.get("max_price", type=float),
        min_rating=request.args.get("rating", type=float),
        sort=clean(request.args.get("sort", "relevance")),
        page=request.args.get("page", 1, type=int),
        limit=limit,
    )
 
    return jsonify(success=True, **result)
 
 
# =========================================================
# JSON API: ONE PRODUCT
# =========================================================
 
@app.route("/api/product/<int:product_id>")
def api_product(product_id):
    product = get_product(product_id)
 
    if not product:
        return jsonify(
            success=False,
            message="Product not found",
        ), 404
 
    return jsonify(
        success=True,
        product=product,
    )
 
 
# =========================================================
# JSON API: PRODUCT IMAGES
# =========================================================
 
@app.route("/api/products/<int:product_id>/images")
def api_images(product_id):
    product = get_product(product_id)
 
    if not product:
        return jsonify(
            success=False,
            images=[],
        ), 404
 
    return jsonify(
        success=True,
        product_id=product_id,
        images=product["images"],
    )
 
 
# =========================================================
# JSON API: PRICE HISTORY
# =========================================================
 
@app.route("/api/products/<int:product_id>/history")
def api_history(product_id):
    product = get_product(product_id)
 
    if not product:
        return jsonify(
            success=False,
            message="Product not found",
        ), 404
 
    return jsonify(
        success=True,
        product_id=product_id,
        history=get_price_history(product_id),
    )
 
 
# =========================================================
# JSON API: STORE PRICES
# =========================================================
 
@app.route("/api/products/<int:product_id>/retailer-compare", methods=["POST"])
def retailer_compare(product_id):
    from services.retailer_compare import lookup
    if not request.is_json:
        return jsonify(status="invalid", offers=[]), 400
    product = get_product(product_id)
    if not product:
        return jsonify(status="missing", offers=[]), 404
    return jsonify(lookup(product["name"]))


@app.context_processor
def retailer_search_links():
    from services.retailer_compare import search_links
    return {"retailer_search_links": search_links}


@app.route("/api/products/<int:product_id>/stores")
def api_stores(product_id):
    product = get_product(product_id)
 
    if not product:
        return jsonify(
            success=False,
            stores=[],
        ), 404
 
    return jsonify(
        success=True,
        product_id=product_id,
        stores=get_store_prices(product_id),
    )
 
 
# =========================================================
# JSON API: PRICE INSIGHTS / FORECAST
# =========================================================
 
@app.route("/api/products/<int:product_id>/forecast")
def api_forecast(product_id):
    product = get_product(product_id)

    if not product:
        return jsonify(
            success=False,
            message="Product not found",
        ), 404

    target_months = request.args.get("months", default=3, type=int)
    target_months = max(0, min(12, target_months))

    history = get_price_history(product_id)
    store_prices = get_store_prices(product_id)
    insights = price_intelligence(
        product,
        history,
        target_months=target_months,
        store_prices=store_prices,
    )
    value_analysis = (
        analyze_product_value(product, store_prices=store_prices, intelligence=insights)
        if analyze_product_value
        else {}
    )

    return jsonify(
        success=True,
        product_id=product_id,
        current_price=product["price"],
        history=insights["history"],
        chart_history=insights["chart_history"],
        low=insights["low"],
        high=insights["high"],
        average=insights["average"],
        trend=insights["trend"],
        signal=insights["signal"],
        suggestion=insights["suggestion"],
        forecast=insights["forecast"],
        best_month=insights["best_month"],
        best_savings=insights["best_savings"],
        best_savings_pct=insights["best_savings_pct"],
        selected_prediction=insights["selected_prediction"],
        deal_integrity=insights.get("deal_integrity"),
        data_source=insights["data_source"],
        note=insights["note"],
        value_analysis=value_analysis,
    )


# =========================================================
# AI SHOPPING COPILOT, LIST-TO-CART & MODEL EVALUATION
# =========================================================

@app.route("/copilot")
def copilot_page():
    return render_template(
        "copilot.html",
        categories=get_categories(),
    )


@app.route("/api/copilot", methods=["POST"])
def api_copilot():
    if not build_copilot_bundle:
        return jsonify(success=False, message="Copilot unavailable"), 500
    data = request.get_json(silent=True) or request.form
    prompt = clean(data.get("prompt"))
    budget = safe_float(data.get("budget"), 0.0) or None
    result = build_copilot_bundle(
        DATABASE,
        fetch_product_fn=get_product,
        store_prices_fn=get_store_prices,
        forecast_fn=price_intelligence,
        prompt=prompt,
        budget=budget,
    )
    status = 200 if result.get("success") else 400
    return jsonify(result), status


@app.route("/api/list-to-cart", methods=["POST"])
def api_list_to_cart():
    if not parse_shopping_list:
        return jsonify(success=False, message="List parser unavailable"), 500
    data = request.get_json(silent=True) or request.form
    raw_text = clean(data.get("list_text"))
    auto_add = bool(data.get("auto_add", True))
    matches = parse_shopping_list(DATABASE, get_product, raw_text)
    if not matches:
        return jsonify(success=False, message="Could not match any products from your list."), 400

    if auto_add:
        ensure_feature_tables()
        owner = get_owner_key()
        conn = db()
        try:
            for item in matches:
                conn.execute(
                    """
                    INSERT INTO cart_items (owner_key, product_id, quantity)
                    VALUES (?, ?, ?)
                    ON CONFLICT(owner_key, product_id)
                    DO UPDATE SET quantity = MIN(99, cart_items.quantity + excluded.quantity)
                    """,
                    (owner, item["product"]["id"], item["quantity"]),
                )
            conn.commit()
        finally:
            conn.close()

    cart_count, _ = get_user_counts()
    return jsonify(
        success=True,
        matched_count=len(matches),
        items=matches,
        cart_count=cart_count,
    )


@app.route("/api/model-metrics")
def api_model_metrics():
    if not evaluate_forecast_accuracy:
        return jsonify(success=False, message="Evaluation module unavailable"), 500
    metrics = evaluate_forecast_accuracy(DATABASE, sample_limit=60)
    return jsonify(success=True, **metrics)


# =========================================================
# SMART CART & MONEY SAVER ROUTES
# =========================================================

@app.route("/cart")
def smart_cart():
    budget = request.args.get("budget", type=float)
    card = clean(request.args.get("card"))
    if budget is not None and budget > 0:
        session["target_budget"] = budget
    if "card" in request.args:
        session["card_code"] = card
    saved_budget = budget or session.get("target_budget")
    saved_card = card if "card" in request.args else session.get("card_code")
    summary = get_cart_summary(target_budget=saved_budget, card_code=saved_card)
    return render_template(
        "cart.html",
        cart=summary,
        card_offers=BANK_CARD_OFFERS,
        categories=get_categories(),
    )


@app.route("/cart/add/<int:product_id>", methods=["POST", "GET"])
def add_to_cart_route(product_id):
    if not get_product(product_id):
        abort(404)
    ensure_feature_tables()
    owner = get_owner_key()
    qty = max(1, min(99, safe_int(request.values.get("quantity"), 1)))
    conn = db()
    try:
        conn.execute(
            """
            INSERT INTO cart_items (owner_key, product_id, quantity)
            VALUES (?, ?, ?)
            ON CONFLICT(owner_key, product_id)
            DO UPDATE SET quantity = MIN(99, cart_items.quantity + excluded.quantity)
            """,
            (owner, product_id, qty),
        )
        conn.commit()
    finally:
        conn.close()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        cart_count, _ = get_user_counts()
        return jsonify(success=True, cart_count=cart_count)

    flash("Product added to Smart Cart!", "success")
    return redirect(request.referrer or url_for("smart_cart"))


@app.route("/api/cart", methods=["GET"])
def api_cart():
    summary = get_cart_summary(target_budget=session.get("target_budget"))
    return jsonify(success=True, **summary)


@app.route("/api/cart/add", methods=["POST"])
def api_cart_add():
    data = request.get_json(silent=True) or request.form
    product_id = safe_int(data.get("product_id"))
    qty = max(1, min(99, safe_int(data.get("quantity"), 1)))
    if not product_id or not get_product(product_id):
        return jsonify(success=False, message="Product not found"), 404

    ensure_feature_tables()
    owner = get_owner_key()
    conn = db()
    try:
        conn.execute(
            """
            INSERT INTO cart_items (owner_key, product_id, quantity)
            VALUES (?, ?, ?)
            ON CONFLICT(owner_key, product_id)
            DO UPDATE SET quantity = MIN(99, cart_items.quantity + excluded.quantity)
            """,
            (owner, product_id, qty),
        )
        conn.commit()
    finally:
        conn.close()

    cart_count, _ = get_user_counts()
    return jsonify(success=True, cart_count=cart_count, message="Added to Smart Cart")


@app.route("/api/cart/update", methods=["POST"])
def api_cart_update():
    data = request.get_json(silent=True) or request.form
    product_id = safe_int(data.get("product_id"))
    qty = safe_int(data.get("quantity"), 1)
    ensure_feature_tables()
    owner = get_owner_key()
    conn = db()
    try:
        if qty <= 0:
            conn.execute(
                "DELETE FROM cart_items WHERE owner_key = ? AND product_id = ?",
                (owner, product_id),
            )
        else:
            conn.execute(
                "UPDATE cart_items SET quantity = ? WHERE owner_key = ? AND product_id = ?",
                (min(99, qty), owner, product_id),
            )
        conn.commit()
    finally:
        conn.close()

    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        cart_count, _ = get_user_counts()
        return jsonify(success=True, cart_count=cart_count)
    return redirect(url_for("smart_cart"))


@app.route("/api/cart/remove", methods=["POST"])
def api_cart_remove():
    data = request.get_json(silent=True) or request.form
    product_id = safe_int(data.get("product_id"))
    ensure_feature_tables()
    owner = get_owner_key()
    conn = db()
    try:
        conn.execute(
            "DELETE FROM cart_items WHERE owner_key = ? AND product_id = ?",
            (owner, product_id),
        )
        conn.commit()
    finally:
        conn.close()

    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        cart_count, _ = get_user_counts()
        return jsonify(success=True, cart_count=cart_count)
    flash("Removed item from Smart Cart.", "info")
    return redirect(url_for("smart_cart"))


# =========================================================
# PRICE DROP ALERTS
# =========================================================

@app.route("/alerts")
def price_alerts_page():
    ensure_feature_tables()
    owner = get_owner_key()
    conn = db()
    try:
        rows = conn.execute(
            """
            SELECT id, product_id, target_price, contact, created_at
            FROM price_alerts
            WHERE owner_key = ?
            ORDER BY id DESC
            """,
            (owner,),
        ).fetchall()
    finally:
        conn.close()

    alerts = []
    for row in rows:
        product = get_product(row["product_id"])
        if not product:
            continue
        stores = get_store_prices(product["id"])
        best_now = min(
            [product["price"]] + [safe_float(s.get("price")) for s in stores if safe_float(s.get("price")) > 0]
        )
        target = safe_float(row["target_price"])
        alerts.append({
            "id": row["id"],
            "product": product,
            "target_price": target,
            "best_now": round(best_now, 2),
            "triggered": best_now <= target,
            "contact": row["contact"],
            "created_at": row["created_at"],
        })

    return render_template(
        "alerts.html",
        alerts=alerts,
        categories=get_categories(),
    )


@app.route("/api/alerts", methods=["POST"])
def api_create_alert():
    data = request.get_json(silent=True) or request.form
    product_id = safe_int(data.get("product_id"))
    target_price = safe_float(data.get("target_price"))
    contact = clean(data.get("contact")) or clean(session.get("user"))

    product = get_product(product_id)
    if not product:
        return jsonify(success=False, message="Product not found"), 404
    if target_price <= 0:
        return jsonify(success=False, message="Enter a valid target price"), 400

    ensure_feature_tables()
    owner = get_owner_key()
    conn = db()
    try:
        conn.execute(
            """
            INSERT INTO price_alerts (owner_key, product_id, target_price, contact)
            VALUES (?, ?, ?, ?)
            """,
            (owner, product_id, target_price, contact),
        )
        conn.commit()
    finally:
        conn.close()

    _, alert_count = get_user_counts()
    triggered = product["price"] <= target_price
    msg = (
        f"Good news! Price is already ₹{product['price']:,.0f} (at/below your target ₹{target_price:,.0f})."
        if triggered
        else f"Price alert set for ₹{target_price:,.0f}!"
    )
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify(success=True, message=msg, triggered=triggered, alert_count=alert_count)
    flash(msg, "success")
    return redirect(request.referrer or url_for("price_alerts_page"))


@app.route("/api/alerts/<int:alert_id>/delete", methods=["POST"])
def api_delete_alert(alert_id):
    ensure_feature_tables()
    owner = get_owner_key()
    conn = db()
    try:
        conn.execute(
            "DELETE FROM price_alerts WHERE id = ? AND owner_key = ?",
            (alert_id, owner),
        )
        conn.commit()
    finally:
        conn.close()
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify(success=True)
    flash("Price alert removed.", "info")
    return redirect(url_for("price_alerts_page"))
 
 
# =========================================================
# JSON API: PRODUCT COMPARISON
# =========================================================
 
@app.route("/api/compare")
def api_compare():
    ids = requested_product_ids()
 
    products = [
        product
        for product in (get_product(pid) for pid in ids)
        if product
    ]
 
    return jsonify(
        success=True,
        products=products,
    )
 
 
# =========================================================
# HEALTH CHECK
# =========================================================
 
@app.route("/health")
def health():
    conn = None
 
    try:
        conn = db()
 
        count = conn.execute(
            "SELECT COUNT(*) FROM products"
        ).fetchone()[0]
 
        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]
 
        return jsonify(
            status="ok" if integrity == "ok" else "warning",
            database_exists=True,
            products=count,
            integrity=integrity,
        )
 
    except Exception as exc:
        app.logger.exception("Health check failed")
 
        return jsonify(
            status="error",
            error=str(exc),
        ), 500
 
    finally:
        if conn is not None:
            conn.close()
 
 
# =========================================================
# ERROR HANDLERS
# =========================================================
 
@app.errorhandler(404)
def not_found(error):
    try:
        return render_template("404.html"), 404
    except Exception:
        return "Page not found", 404
 
 
@app.errorhandler(500)
def server_error(error):
    app.logger.exception("Unhandled server error")
 
    try:
        return render_template("500.html"), 500
    except Exception:
        return (
            "Internal server error. VS Code terminal check karein.",
            500,
        )
 
 
# =========================================================
# START APP
# =========================================================
 
# =====================================================================
# BUILT-IN PICTURES (category pictures + ad banners)
# Created by the app itself, so no image files need to be copied.
# =====================================================================
 
CATEGORY_ART = {
    "mobiles": ("#e0e7ff", "#c7d2fe", "#4f46e5", "Mobiles",
        '<rect x="165" y="55" width="70" height="130" rx="12" fill="#fff" stroke="{a}" stroke-width="6"/><circle cx="200" cy="168" r="6" fill="{a}"/><rect x="185" y="66" width="30" height="5" rx="2.5" fill="{a}"/>'),
    "laptops": ("#dbeafe", "#bfdbfe", "#2563eb", "Laptops",
        '<rect x="140" y="70" width="120" height="78" rx="8" fill="#fff" stroke="{a}" stroke-width="6"/><path d="M120 160h160l-12 18H132z" fill="{a}"/>'),
    "audio": ("#fce7f3", "#fbcfe8", "#db2777", "Audio",
        '<path d="M150 150v-20a50 50 0 0 1 100 0v20" fill="none" stroke="{a}" stroke-width="10" stroke-linecap="round"/><rect x="138" y="136" width="26" height="48" rx="10" fill="{a}"/><rect x="236" y="136" width="26" height="48" rx="10" fill="{a}"/>'),
    "cameras": ("#ede9fe", "#ddd6fe", "#7c3aed", "Cameras",
        '<rect x="130" y="85" width="140" height="90" rx="14" fill="#fff" stroke="{a}" stroke-width="6"/><rect x="170" y="72" width="40" height="18" rx="5" fill="{a}"/><circle cx="200" cy="130" r="26" fill="none" stroke="{a}" stroke-width="7"/><circle cx="200" cy="130" r="9" fill="{a}"/>'),
    "gaming": ("#dcfce7", "#bbf7d0", "#16a34a", "Gaming",
        '<rect x="125" y="95" width="150" height="80" rx="38" fill="#fff" stroke="{a}" stroke-width="6"/><path d="M160 120v30M145 135h30" stroke="{a}" stroke-width="7" stroke-linecap="round"/><circle cx="238" cy="126" r="7" fill="{a}"/><circle cx="256" cy="144" r="7" fill="{a}"/>'),
    "tv": ("#cffafe", "#a5f3fc", "#0891b2", "TV &amp; Home",
        '<rect x="120" y="78" width="160" height="96" rx="10" fill="#fff" stroke="{a}" stroke-width="6"/><path d="M170 190h60" stroke="{a}" stroke-width="8" stroke-linecap="round"/>'),
    "home": ("#ffedd5", "#fed7aa", "#ea580c", "Home &amp; Kitchen",
        '<path d="M135 110h130v50a22 22 0 0 1-22 22H157a22 22 0 0 1-22-22z" fill="#fff" stroke="{a}" stroke-width="6"/><path d="M265 125h14a14 14 0 0 1 0 28h-14" fill="none" stroke="{a}" stroke-width="6"/>'),
    "fashion": ("#fef3c7", "#fde68a", "#d97706", "Fashion",
        '<path d="M165 70l-45 25 18 32 22-10v68h80v-68l22 10 18-32-45-25q-15 18-35 0-20 18-35 0z" fill="#fff" stroke="{a}" stroke-width="6" stroke-linejoin="round"/>'),
    "beauty": ("#ffe4e6", "#fecdd3", "#e11d48", "Personal Care",
        '<rect x="178" y="62" width="44" height="26" rx="6" fill="{a}"/><rect x="165" y="88" width="70" height="100" rx="16" fill="#fff" stroke="{a}" stroke-width="6"/><circle cx="200" cy="138" r="16" fill="none" stroke="{a}" stroke-width="5"/>'),
    "books": ("#f1f5f9", "#e2e8f0", "#475569", "Books",
        '<path d="M130 80h62v110h-62zM208 80h62v110h-62z" fill="#fff" stroke="{a}" stroke-width="6" stroke-linejoin="round"/><path d="M145 105h32M145 125h32M223 105h32M223 125h32" stroke="{a}" stroke-width="5" stroke-linecap="round"/>'),
    "electronics": ("#e0f2fe", "#bae6fd", "#0284c7", "Electronics",
        '<rect x="150" y="75" width="100" height="100" rx="14" fill="#fff" stroke="{a}" stroke-width="6"/><rect x="178" y="103" width="44" height="44" rx="6" fill="{a}"/>'),
}
 
BANNER_ART = {
    "mobiles": ("#312e81", "#6366f1", "#fde68a", "MEGA MOBILE FEST",
        "Up to 40% OFF on top smartphones", "Shop Mobiles",
        '<rect x="880" y="50" width="120" height="240" rx="22" fill="#fff" opacity=".95"/><rect x="892" y="66" width="96" height="190" rx="10" fill="#c7d2fe"/><circle cx="940" cy="274" r="7" fill="#6366f1"/><rect x="1010" y="90" width="110" height="200" rx="20" fill="#fff" opacity=".6"/>'),
    "laptops": ("#0f172a", "#2563eb", "#7dd3fc", "LAPTOP &amp; GAMING DEALS",
        "Work hard, play harder - best prices today", "Shop Laptops",
        '<rect x="840" y="80" width="260" height="160" rx="12" fill="#fff" opacity=".95"/><rect x="856" y="96" width="228" height="128" rx="6" fill="#bfdbfe"/><path d="M810 248h320l-24 30H834z" fill="#e2e8f0"/>'),
    "fashion": ("#9f1239", "#f43f5e", "#fef3c7", "FASHION SALE",
        "Minimum 50% OFF on styles you love", "Shop Fashion",
        '<path d="M930 60l-80 45 32 58 40-18v125h140V145l40 18 32-58-80-45q-28 32-62 0-34 32-62 0z" transform="translate(-20 0) scale(.95)" fill="#fff" opacity=".95"/>'),
    "home": ("#7c2d12", "#f97316", "#ffedd5", "HOME &amp; KITCHEN",
        "Smart appliances for a smarter home", "Shop Deals",
        '<path d="M860 130h240v80a40 40 0 0 1-40 40H900a40 40 0 0 1-40-40z" fill="#fff" opacity=".95"/><path d="M1100 150h26a26 26 0 0 1 0 52h-26" fill="none" stroke="#fff" stroke-width="12" opacity=".95"/><path d="M910 105c-10-18 10-26 0-44M980 105c-10-18 10-26 0-44M1050 105c-10-18 10-26 0-44" fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" opacity=".8"/>'),
}
 
 
def svg_response(svg):
    return Response(
        svg,
        mimetype="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"}
    )
 
 
@app.route("/img/category/<name>.svg")
def category_image(name):
    data = CATEGORY_ART.get(name) or CATEGORY_ART["electronics"]
    b1, b2, a, label, icon = data
 
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" width="400" height="300" role="img" aria-label="{label}">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{b1}"/><stop offset="1" stop-color="{b2}"/></linearGradient></defs>
  <rect width="400" height="300" rx="20" fill="url(#g)"/>
  {icon.format(a=a)}
  <text x="200" y="246" text-anchor="middle" font-family="Arial,sans-serif" font-size="20" font-weight="700" fill="{a}">{label}</text>
  <text x="200" y="268" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" fill="#64748b">SmartCart AI</text>
</svg>"""
 
    return svg_response(svg)
 
 
@app.route("/img/banner/<name>.svg")
def banner_image(name):
    data = BANNER_ART.get(name)
 
    if not data:
        abort(404)
 
    c1, c2, hl, title, sub, btn, art = data
 
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 340" width="1200" height="340" role="img" aria-label="{title}">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient></defs>
  <rect width="1200" height="340" fill="url(#g)"/>
  <circle cx="1080" cy="40" r="170" fill="#fff" opacity=".07"/><circle cx="780" cy="330" r="130" fill="#fff" opacity=".06"/>
  {art}
  <text x="70" y="130" font-family="Arial,Helvetica,sans-serif" font-size="54" font-weight="800" fill="#fff">{title}</text>
  <text x="70" y="180" font-family="Arial,Helvetica,sans-serif" font-size="26" fill="{hl}">{sub}</text>
  <rect x="70" y="212" width="190" height="52" rx="26" fill="{hl}"/>
  <text x="165" y="246" text-anchor="middle" font-family="Arial,Helvetica,sans-serif" font-size="20" font-weight="700" fill="{c1}">{btn}</text>
</svg>"""
 
    return svg_response(svg)
 
 
if __name__ == "__main__":
    if not os.path.exists(DATABASE):
        raise SystemExit(
            f"ERROR: smartcart.db nahi mili: {DATABASE}"
        )
 
    ensure_feature_tables()
 
    conn = db()
 
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM products"
        ).fetchone()[0]
 
        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]
    finally:
        conn.close()
 
    print("\n" + "=" * 52)
    print(" SMARTCART AI")
    print("=" * 52)
    print(f"Database: {DATABASE}")
    print(f"Products: {count}")
    print(f"Integrity: {integrity}")
    print("Open: http://127.0.0.1:5000")
    print("=" * 52 + "\n")
 
    app.run(
        debug=True,
        use_reloader=False,
        host="127.0.0.1",
        port=5000,
    )
