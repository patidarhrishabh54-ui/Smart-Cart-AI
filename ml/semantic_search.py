"""SmartCart AI hybrid semantic search and smart substitute engine."""

import re
import sqlite3
import threading
import os
import logging

_NP = None
_TFIDF = None
_HF_MODEL = None
_HF_MODEL_NAME = None
_LOGGER = logging.getLogger(__name__)


def _get_search_deps():
    global _NP, _TFIDF
    if _NP is None:
        import numpy as np
        from sklearn.feature_extraction.text import TfidfVectorizer
        _NP = np
        _TFIDF = TfidfVectorizer
    return _NP, _TFIDF


_LOCK = threading.Lock()
_INDEX = {
    "count": -1,
    "ids": [],
    "categories": [],
    "prices": [],
    "ratings": [],
    "vectorizer": None,
    "matrix": None,
    "hf_model": None,
    "hf_embeddings": None,
}


def extract_query_constraints(raw_query):
    """
    Parse natural-language price & rating hints from a user search string.
    Example: '5g phone under 20000 above 4 star' -> ('5g phone', 20000.0, 4.0)
    """
    text = str(raw_query or "").strip()
    if not text:
        return "", None, None

    max_price = None
    min_rating = None

    price_match = re.search(
        r"\b(?:under|below|less\s+than|within|budget|upto|up\s+to)\s*[₹rs.\s]*(\d[\d,]*)\b",
        text,
        flags=re.IGNORECASE,
    )
    if price_match:
        try:
            max_price = float(price_match.group(1).replace(",", ""))
        except ValueError:
            max_price = None
        text = text[:price_match.start()] + " " + text[price_match.end():]

    rating_match = re.search(
        r"\b(?:above|over|min|rating)\s*(\d(?:\.\d)?)\s*(?:star|stars|\+)?\b",
        text,
        flags=re.IGNORECASE,
    )
    if rating_match:
        try:
            val = float(rating_match.group(1))
            if 1.0 <= val <= 5.0:
                min_rating = val
        except ValueError:
            min_rating = None
        text = text[:rating_match.start()] + " " + text[rating_match.end():]

    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned, max_price, min_rating


def _ensure_index(db_path):
    """Build or refresh the TF-IDF semantic product index when catalog size changes."""
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if _INDEX["matrix"] is not None and _INDEX["count"] == count:
            return _INDEX

        rows = conn.execute(
            """
            SELECT id,
                   COALESCE(name, '') AS name,
                   COALESCE(brand, '') AS brand,
                   COALESCE(category, '') AS category,
                   COALESCE(description, '') AS description,
                   COALESCE(price, 0) AS price,
                   COALESCE(rating, 0) AS rating
            FROM products
            ORDER BY id
            """
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return _INDEX

    np, TfidfVectorizer = _get_search_deps()
    docs = [
        f"{r['name']} {r['name']} {r['brand']} {r['category']} {r['description']}"
        for r in rows
    ]
    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        sublinear_tf=True,
        max_features=30000,
        stop_words="english",
    )
    matrix = vectorizer.fit_transform(docs)

    # Optional free local Hugging Face embeddings. The model downloads once
    # from the Hub, then runs on this machine; no hosted inference API is used.
    hf_model = None
    hf_embeddings = None
    if os.environ.get("SMARTCART_USE_HF_LOCAL", "").strip().lower() in {"1", "true", "yes", "on"}:
        global _HF_MODEL, _HF_MODEL_NAME
        model_name = os.environ.get(
            "HF_LOCAL_EMBEDDING_MODEL",
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        ).strip()
        try:
            from sentence_transformers import SentenceTransformer
            if _HF_MODEL is None or _HF_MODEL_NAME != model_name:
                _HF_MODEL = SentenceTransformer(model_name)
                _HF_MODEL_NAME = model_name
            hf_model = _HF_MODEL
            hf_embeddings = hf_model.encode(
                docs,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:
            _LOGGER.warning("Local Hugging Face embeddings unavailable; using TF-IDF: %s", exc)

    _INDEX["count"] = count
    _INDEX["ids"] = [int(r["id"]) for r in rows]
    _INDEX["categories"] = [str(r["category"]) for r in rows]
    _INDEX["prices"] = np.array([float(r["price"] or 0) for r in rows], dtype=float)
    _INDEX["ratings"] = np.array([float(r["rating"] or 0) for r in rows], dtype=float)
    _INDEX["vectorizer"] = vectorizer
    _INDEX["matrix"] = matrix
    _INDEX["hf_model"] = hf_model
    _INDEX["hf_embeddings"] = hf_embeddings
    return _INDEX


def semantic_search_ids(db_path, query, limit=120, max_price=None, min_rating=None, category=None):
    """Return product IDs ranked by TF-IDF cosine similarity + quality boost."""
    cleaned_q = str(query or "").strip()
    if not cleaned_q:
        return []

    with _LOCK:
        idx = _ensure_index(db_path)

    if idx["matrix"] is None or idx["vectorizer"] is None:
        return []

    np, _ = _get_search_deps()
    if idx.get("hf_model") is not None and idx.get("hf_embeddings") is not None:
        query_embedding = idx["hf_model"].encode(
            [cleaned_q], normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=False,
        )[0]
        scores = idx["hf_embeddings"] @ query_embedding
    else:
        q_vec = idx["vectorizer"].transform([cleaned_q])
        scores = (idx["matrix"] @ q_vec.T).toarray().ravel()

    # Apply optional hard filters vectorized.
    mask = scores > 0.03
    if max_price is not None and max_price > 0:
        mask &= (idx["prices"] > 0) & (idx["prices"] <= float(max_price))
    if min_rating is not None and min_rating > 0:
        mask &= idx["ratings"] >= float(min_rating)
    if category:
        cat_lower = category.strip().lower()
        cat_mask = np.array([c.lower() == cat_lower for c in idx["categories"]], dtype=bool)
        mask &= cat_mask

    candidate_indices = np.where(mask)[0]
    if candidate_indices.size == 0:
        return []

    # Slight quality tie-breaker so top-rated relevant products rank first.
    combined = scores[candidate_indices] + 0.02 * (idx["ratings"][candidate_indices] / 5.0)
    order = np.argsort(-combined)[:limit]
    return [idx["ids"][int(candidate_indices[i])] for i in order]


def semantic_substitutes(db_path, product, max_price=None, limit=4):
    """Find semantically similar cheaper alternatives for a product."""
    name = product.get("name") or ""
    category = product.get("category") or ""
    price = float(product.get("price") or 0)
    cap = float(max_price) if max_price else (price * 0.96 if price > 0 else None)
    query = f"{name} {category}"

    ids = semantic_search_ids(
        db_path,
        query=query,
        limit=limit + 8,
        max_price=cap,
        min_rating=3.5,
        category=category or None,
    )
    return [pid for pid in ids if pid != product.get("id")][:limit]
