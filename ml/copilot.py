"""SmartCart AI shopping copilot and shopping-list-to-cart builder."""

import re
from ml.semantic_search import extract_query_constraints, semantic_search_ids


def _split_multi_items(prompt):
    """Split a natural-language bundle prompt into individual item queries."""
    cleaned = re.sub(
        r"^(?:build|create|make|suggest|find|give\s+me|i\s+want|looking\s+for)\s+(?:a|an|me)?\s*",
        "",
        prompt.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"^(?:college|office|wfh|home|gaming|shopping)\s+(?:setup|kit|bundle|cart)\s*(?:with|:|-)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    parts = re.split(r"\s*(?:,|\band\b|\+|&|\n)\s*", cleaned, flags=re.IGNORECASE)
    items = [p.strip(" .:-") for p in parts if len(p.strip(" .:-")) >= 2]
    return items[:6] if items else [prompt.strip()]


def build_copilot_bundle(db_path, fetch_product_fn, store_prices_fn, forecast_fn, prompt, budget=None):
    """
    Assemble an optimal product bundle or recommendation from natural language.
    Uses semantic search + budget allocation + cheapest store + timing advice.
    """
    raw_prompt = str(prompt or "").strip()
    if not raw_prompt:
        return {"success": False, "message": "Enter what you want to shop for."}

    cleaned_text, extracted_budget, min_rating = extract_query_constraints(raw_prompt)
    total_budget = float(budget) if (budget and float(budget) > 0) else extracted_budget

    item_queries = _split_multi_items(cleaned_text or raw_prompt)
    per_item_cap = (total_budget / len(item_queries)) * 1.15 if total_budget else None

    picks = []
    used_ids = set()

    for item_q in item_queries:
        cand_ids = semantic_search_ids(
            db_path,
            query=item_q,
            limit=12,
            max_price=per_item_cap,
            min_rating=min_rating,
        )
        # Fallback without strict per-item cap if nothing matched under cap.
        if not cand_ids and per_item_cap:
            cand_ids = semantic_search_ids(db_path, query=item_q, limit=12, max_price=total_budget)

        chosen = None
        for pid in cand_ids:
            if pid in used_ids:
                continue
            prod = fetch_product_fn(pid)
            if prod and float(prod.get("price") or 0) > 0:
                chosen = prod
                used_ids.add(pid)
                break

        if chosen:
            stores = store_prices_fn(chosen["id"])
            best_store = None
            best_price = chosen["price"]
            if stores:
                valid = [s for s in stores if float(s.get("price") or 0) > 0]
                if valid:
                    top_s = min(valid, key=lambda s: float(s["price"]))
                    best_store = top_s.get("store_name") or top_s.get("name")
                    best_price = min(chosen["price"], float(top_s["price"]))

            intel = forecast_fn(chosen, [], target_months=3, store_prices=stores)
            picks.append({
                "query": item_q,
                "product": chosen,
                "best_store": best_store or chosen.get("platform") or "SmartCart",
                "best_price": round(best_price, 2),
                "mrp_saving": round(max(0.0, chosen["mrp"] - best_price), 2),
                "signal": intel.get("signal", "BUY NOW"),
                "suggestion": intel.get("suggestion", ""),
            })

    # Trim or swap summary if budget is exceeded.
    total_cost = round(sum(p["best_price"] for p in picks), 2)
    total_savings = round(sum(p["mrp_saving"] for p in picks), 2)
    within_budget = True if not total_budget else (total_cost <= total_budget)

    return {
        "success": True,
        "prompt": raw_prompt,
        "budget": total_budget,
        "within_budget": within_budget,
        "total_cost": total_cost,
        "total_savings": total_savings,
        "items": picks,
        "summary": (
            f"Found {len(picks)} best-value match(es) totaling ₹{total_cost:,.0f}"
            + (f" (within your ₹{total_budget:,.0f} budget)" if total_budget and within_budget else "")
            + (f" — ₹{total_cost - total_budget:,.0f} over your ₹{total_budget:,.0f} budget" if total_budget and not within_budget else "")
            + f", saving ₹{total_savings:,.0f} vs MRP."
        ),
    }


def parse_shopping_list(db_path, fetch_product_fn, raw_text):
    """Parse multi-line or comma-separated shopping list text into matched products."""
    lines = [
        line.strip()
        for line in re.split(r"[\n,;]+", str(raw_text or ""))
        if line.strip()
    ]
    matched = []
    for line in lines[:15]:
        qty = 1
        qty_match = re.match(r"^(\d+)\s*(?:x|×|\*)?\s+(.+)$", line, flags=re.IGNORECASE)
        item_name = line
        if qty_match:
            qty = max(1, min(20, int(qty_match.group(1))))
            item_name = qty_match.group(2).strip()

        ids = semantic_search_ids(db_path, query=item_name, limit=3)
        product = fetch_product_fn(ids[0]) if ids else None
        if product:
            matched.append({
                "requested": line,
                "quantity": qty,
                "product": product,
            })
    return matched
