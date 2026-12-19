"""Indian retailer lookup through Google Shopping results via SerpApi."""
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from difflib import SequenceMatcher

STORES = {
    "Croma": "croma.com",
    "Reliance Digital": "reliancedigital.in",
    "Amazon India": "amazon.in",
    "Flipkart": "flipkart.com",
    "Vijay Sales": "vijaysales.com",
    "Tata CLiQ": "tatacliq.com",
    "Myntra": "myntra.com",
    "Nykaa": "nykaa.com",
    "JioMart": "jiomart.com",
    "Snapdeal": "snapdeal.com",
    "Meesho": "meesho.com",
    "Poorvika": "poorvikamobile.com",
    "Sangeetha": "sangeethamobiles.com",
}
_lock = threading.Lock()
_cache = {}
_day = ""
_calls = 0


def search_links(name):
    return [{"name": store, "url": "https://www.google.com/search?" +
             urllib.parse.urlencode({"q": f"site:{domain} {name}"})}
            for store, domain in STORES.items()]


def _tokens(text):
    return re.findall(r"[a-z0-9]+", text.casefold())


def _matches(name, title):
    a, b = _tokens(name), _tokens(title)
    if not a or not b:
        return False
    models = {t for t in a if any(c.isdigit() for c in t)}
    if not models.issubset(set(b)):
        return False
    stop = {"the", "with", "and", "for", "new", "in", "inch", "inches", "smart", "tv"}
    meaningful = set(a) - stop
    return bool(meaningful) and len(meaningful & set(b)) / len(meaningful) >= 0.75


def indian_store(source):
    text = re.sub(r"[^a-z0-9]", "", str(source or "").casefold())
    aliases = {
        "Croma": ("croma", "cromacom"),
        "Reliance Digital": ("reliancedigital", "reliancedigitalin"),
        "Amazon India": ("amazon", "amazonin", "amazonindia"),
        "Flipkart": ("flipkart", "flipkartcom"),
        "Vijay Sales": ("vijaysales", "vijaysalescom"),
        "Tata CLiQ": ("tatacliq", "tatacliqcom"),
        "Myntra": ("myntra", "myntracom"),
        "Nykaa": ("nykaa", "nykaacom"),
        "JioMart": ("jiomart", "jiomartcom"),
        "Snapdeal": ("snapdeal", "snapdealcom"),
        "Meesho": ("meesho", "meeshocom"),
        "Poorvika": ("poorvika", "poorvikamobilecom"),
        "Sangeetha": ("sangeetha", "sangeethamobilescom"),
    }
    return next((store for store, names in aliases.items() if text in names), None)


def _request(params, key):
    params = urllib.parse.urlencode({**params, "api_key": key})
    try:
        with urllib.request.urlopen("https://serpapi.com/search.json?" + params, timeout=20) as response:
            data = json.load(response)
        if data.get("error"):
            return {}, "provider_error"
        return data, "ok"
    except (OSError, ValueError, TypeError):
        return {}, "provider_error"


def _retailer_from_offer(item):
    host = (urllib.parse.urlparse(str(item.get("link") or item.get("product_link") or "")).hostname or "").lower()
    for store, domain in STORES.items():
        if host == domain or host.endswith("." + domain):
            return store
    return indian_store(item.get("name") or item.get("source"))


def _offer(item, name, image=""):
    store = _retailer_from_offer(item)
    title = str(item.get("title") or "")
    url = str(item.get("link") or item.get("product_link") or "")
    price = item.get("extracted_price")
    display = str(item.get("price") or "")
    if not store or not _matches(name, title) or not url.startswith("https://"):
        return None
    if item.get("monthly_payment_duration") or not isinstance(price, (int, float)) or price <= 0:
        return None
    if not re.search(r"₹|\bINR\b|\bRs\.?\s*|₹", display, re.IGNORECASE):
        return None
    details = item.get("details_and_offers") or []
    return {"store": store, "title": title, "price": price, "url": url,
            "image": item.get("thumbnail") or image,
            "rating": item.get("rating"), "reviews": item.get("reviews"),
            "delivery": " · ".join(str(x) for x in details[:3]) if isinstance(details, list) else "",
            "snippet": str(item.get("snippet") or "")[:200]}


def lookup(name):
    key = os.environ.get("SERPAPI_KEY", "").strip()
    if not key:
        return {"status": "unconfigured", "offers": []}
    global _day, _calls
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    try:
        limit = max(1, int(os.environ.get("SERPAPI_DAILY_SEARCH_LIMIT", "25")))
    except ValueError:
        limit = 25

    def reserve():
        global _day, _calls
        with _lock:
            if day != _day:
                _day, _calls = day, 0
            if _calls >= limit:
                return False
            _calls += 1
            return True

    with _lock:
        cached = _cache.get(name)
        if cached and now - cached[0] < (3600 if cached[1]["offers"] else 300):
            return cached[1]
    if not reserve():
        return {"status": "limit", "offers": []}
    region = {"gl": "in", "google_domain": "google.co.in", "hl": "en"}
    data, status = _request({"engine": "google_shopping", "q": name, **region}, key)
    if status != "ok":
        return {"status": status, "offers": []}
    results = data.get("shopping_results") or []
    candidates = [r for r in results if _matches(name, str(r.get("title") or ""))]
    by_store = {}

    def add(item, image=""):
        offer = _offer(item, name, image)
        if offer and (offer["store"] not in by_store or offer["price"] < by_store[offer["store"]]["price"]):
            by_store[offer["store"]] = offer

    # Fetch seller offers for the closest matching product, including sellers
    # hidden behind the Shopping result's multiple-sources indicator.
    for candidate in candidates[:2]:
        token = candidate.get("immersive_product_page_token")
        if not token or not reserve():
            continue
        details, status = _request({"engine": "google_immersive_product",
            "page_token": token, "more_stores": "true", **region}, key)
        if status == "ok":
            for item in (details.get("product_results") or {}).get("stores") or []:
                add(item, candidate.get("thumbnail") or "")
        if len(by_store) >= 2:
            break
    for candidate in candidates:
        add(candidate)
    # Search major retailers separately when the product panel omits them.
    from concurrent.futures import ThreadPoolExecutor
    missing = [store for store in ("Amazon India", "Flipkart", "Croma", "Reliance Digital")
               if store not in by_store]
    searches = [(store, f"{name} site:{STORES[store]}") for store in missing if reserve()]
    def search_store(entry):
        store, query = entry
        response, state = _request({"engine": "google_shopping", "q": query, **region}, key)
        return store, response.get("shopping_results") or [] if state == "ok" else []
    if searches:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for store, items in pool.map(search_store, searches):
                for item in items:
                    offer = _offer(item, name)
                    if offer and offer["store"] == store:
                        add(item)
    comparison_name = name
    related = False
    if not by_store and reserve():
        # Catalog titles sometimes omit the model and include bundle marketing.
        # Find a specific model and compare that model as a separate alternative.
        broad = re.sub(r"\b(?:premium|warranty|bundle|20\d{2})\b", " ", name, flags=re.I)
        broad = " ".join(re.sub(r"[^\w ]", " ", broad).split())
        alternate, state = _request({"engine": "google_shopping", "q": broad, **region}, key)
        brand = _tokens(name)[0] if _tokens(name) else ""
        options = alternate.get("shopping_results") or [] if state == "ok" else []
        model = ""
        for item in options:
            title = str(item.get("title") or "")
            tokens = _tokens(title)
            if brand not in tokens:
                continue
            codes = [t for t in tokens if len(t) >= 5 and any(c.isalpha() for c in t)
                     and any(c.isdigit() for c in t)]
            if codes:
                model = codes[0]
                comparison_name = brand + " " + model
                break
        if model:
            related = True
            original_name = name
            name = comparison_name
            for item in options:
                add(item)
            extra = [(store, f"{comparison_name} site:{STORES[store]}")
                     for store in ("Amazon India", "Flipkart", "Croma", "Reliance Digital") if reserve()]
            if extra:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for store, items in pool.map(search_store, extra):
                        for item in items:
                            offer = _offer(item, name)
                            if offer and offer["store"] == store:
                                add(item)
            name = original_name
    result = {"status": "ok", "offers": sorted(by_store.values(), key=lambda x: x["price"]),
              "related": related, "comparison_name": comparison_name,
              "checked_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    with _lock:
        if len(_cache) >= 100:
            _cache.pop(next(iter(_cache)))
        _cache[name] = (time.time(), result)
    return result
