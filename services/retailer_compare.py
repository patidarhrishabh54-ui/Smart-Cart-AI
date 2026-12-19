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


def lookup(name):
    key = os.environ.get("SERPAPI_KEY", "").strip()
    if not key:
        return {"status": "unconfigured", "offers": []}
    global _day, _calls
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    with _lock:
        if day != _day:
            _day, _calls = day, 0
        cached = _cache.get(name)
        if cached and now - cached[0] < 3600:
            return cached[1]
        if _calls >= 5:
            return {"status": "limit", "offers": []}
        _calls += 1
    params = urllib.parse.urlencode({
        "engine": "google_shopping", "q": name, "gl": "in",
        "hl": "en", "api_key": key,
    })
    try:
        with urllib.request.urlopen("https://serpapi.com/search.json?" + params, timeout=15) as response:
            data = json.load(response)
        if data.get("error"):
            return {"status": "unavailable", "offers": []}
        offers = []
        seen = set()
        for item in data.get("shopping_results", []):
            title = str(item.get("title") or "")
            store = str(item.get("source") or "").strip()
            url = str(item.get("product_link") or item.get("link") or "")
            price = item.get("extracted_price")
            if not store or store.casefold() in seen or not _matches(name, title):
                continue
            if not isinstance(price, (int, float)) or price <= 0 or not url.startswith("https://"):
                continue
            seen.add(store.casefold())
            offers.append({"store": store, "title": title, "price": price, "url": url})
        result = {"status": "ok", "offers": sorted(offers, key=lambda o: o["price"]),
                  "checked_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
        with _lock:
            if len(_cache) >= 100:
                _cache.pop(next(iter(_cache)))
            _cache[name] = (time.time(), result)
        return result
    except (OSError, ValueError, TypeError):
        return {"status": "unavailable", "offers": []}
