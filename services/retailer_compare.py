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
    return len(set(a) & set(b)) / len(set(a)) >= 0.85 and (
        SequenceMatcher(None, " ".join(a), " ".join(b)).ratio() >= 0.65
    )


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


def _search(query, key):
    params = urllib.parse.urlencode({
        "engine": "google_shopping", "q": query, "gl": "in",
        "google_domain": "google.co.in", "hl": "en", "api_key": key,
    })
    try:
        with urllib.request.urlopen("https://serpapi.com/search.json?" + params, timeout=12) as response:
            return json.load(response).get("shopping_results", [])
    except (OSError, ValueError, TypeError):
        return []


def lookup(name):
    from concurrent.futures import ThreadPoolExecutor
    key = os.environ.get("SERPAPI_KEY", "").strip()
    if not key:
        return {"status": "unconfigured", "offers": []}
    global _day, _calls
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    # One broad India search plus searches for major retailers.
    queries = [name] + [name + " " + store for store in
                       ("Croma", "Reliance Digital", "Amazon India", "Flipkart")]
    with _lock:
        if day != _day:
            _day, _calls = day, 0
        cached = _cache.get(name)
        if cached and now - cached[0] < 3600:
            return cached[1]
        try:
            limit = max(1, int(os.environ.get("SERPAPI_DAILY_SEARCH_LIMIT", "25")))
        except ValueError:
            limit = 25
        remaining = limit - _calls
        if remaining <= 0:
            return {"status": "limit", "offers": []}
        queries = queries[:remaining]
        _calls += len(queries)
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(lambda query: _search(query, key), queries))
    by_store = {}
    for batch in batches:
        for item in batch:
            store = indian_store(item.get("source"))
            title = str(item.get("title") or "")
            url = str(item.get("product_link") or item.get("link") or "")
            price = item.get("extracted_price")
            display_price = str(item.get("price") or "")
            if not store or not _matches(name, title):
                continue
            if not isinstance(price, (int, float)) or price <= 0 or not any(
                symbol in display_price for symbol in ("₹", "INR", "Rs")
            ) or not url.startswith("https://"):
                continue
            offer = {"store": store, "title": title, "price": price, "url": url,
                     "image": item.get("thumbnail") or "",
                     "rating": item.get("rating"),
                     "reviews": item.get("reviews"),
                     "delivery": str(item.get("delivery") or "")[:150],
                     "snippet": str(item.get("snippet") or "")[:200]}
            if store not in by_store or price < by_store[store]["price"]:
                by_store[store] = offer
    result = {"status": "ok" if any(batches) else "unavailable",
              "offers": sorted(by_store.values(), key=lambda offer: offer["price"]),
              "checked_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    if any(batches):
        with _lock:
            if len(_cache) >= 100:
                _cache.pop(next(iter(_cache)))
            _cache[name] = (time.time(), result)
    return result
