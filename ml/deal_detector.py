"""SmartCart AI deal integrity detector and forecast backtesting metrics."""

import statistics
import sqlite3
from ml.predictor import forecast_monthly_prices


def analyze_deal_integrity(product, history=None, store_prices=None):
    """
    Detect whether a listed discount is a Genuine Deal or an Inflated MRP trap
    by comparing current price against historical prices, store spread, and MRP.
    """
    price = float(product.get("price") or 0)
    mrp = float(product.get("mrp") or price)
    if price <= 0:
        return {
            "badge": "PRICE UNAVAILABLE",
            "status": "neutral",
            "trust_score": 50,
            "reason": "Price data is unavailable for verification.",
        }

    hist_prices = [
        float(h.get("price"))
        for h in (history or [])
        if h.get("price") and float(h.get("price")) > 0 and not h.get("estimated")
    ]
    store_vals = [
        float(s.get("price"))
        for s in (store_prices or [])
        if s.get("price") and float(s.get("price")) > 0
    ]

    discount_pct = ((mrp - price) / mrp * 100.0) if mrp > price else 0.0
    mrp_ratio = (mrp / price) if price > 0 else 1.0

    # Compare with real recorded history if available.
    if len(hist_prices) >= 2:
        hist_median = statistics.median(hist_prices)
        hist_low = min(hist_prices)
        diff_pct = ((price - hist_median) / hist_median) * 100.0 if hist_median else 0.0

        if price <= hist_low * 1.02:
            return {
                "badge": "GENUINE DEAL · NEAR LOW",
                "status": "genuine",
                "trust_score": 92,
                "reason": f"Current price ₹{price:,.0f} is at/near its recorded low (median ₹{hist_median:,.0f}).",
            }
        if diff_pct <= -4.0 and mrp_ratio <= 2.3:
            return {
                "badge": "GENUINE DEAL",
                "status": "genuine",
                "trust_score": 86,
                "reason": f"{abs(diff_pct):.1f}% below historical median price (₹{hist_median:,.0f}).",
            }
        if mrp_ratio > 2.4 or (discount_pct >= 40 and diff_pct > 5.0):
            return {
                "badge": "WATCH OUT · INFLATED MRP",
                "status": "warning",
                "trust_score": 42,
                "reason": (
                    f"Listed as {discount_pct:.0f}% OFF, but price is {diff_pct:.1f}% above "
                    f"historical median (₹{hist_median:,.0f})."
                ),
            }
        return {
            "badge": "FAIR MARKET PRICE",
            "status": "fair",
            "trust_score": 74,
            "reason": f"Close to historical median (₹{hist_median:,.0f}). Compare stores for extra savings.",
        }

    # Fallback check using MRP ratio & store prices when history is sparse.
    if store_vals:
        store_med = statistics.median(store_vals)
        if price <= min(store_vals) * 1.01 and discount_pct >= 12 and mrp_ratio <= 2.2:
            return {
                "badge": "VERIFIED VALUE DEAL",
                "status": "genuine",
                "trust_score": 84,
                "reason": f"Matches lowest store listing (store median ₹{store_med:,.0f}) with real {discount_pct:.0f}% savings.",
            }

    if mrp_ratio > 2.6:
        return {
            "badge": "CHECK MRP · HIGH MARKUP",
            "status": "warning",
            "trust_score": 48,
            "reason": f"MRP (₹{mrp:,.0f}) is unusually high vs selling price; compare alternatives before buying.",
        }

    if discount_pct >= 18:
        return {
            "badge": "GOOD DISCOUNT",
            "status": "genuine",
            "trust_score": 80,
            "reason": f"{discount_pct:.0f}% below listed MRP without abnormal markup.",
        }

    return {
        "badge": "STANDARD PRICING",
        "status": "fair",
        "trust_score": 72,
        "reason": "Normal catalog pricing; set a price alert or check monthly forecast for sale dips.",
    }


def evaluate_forecast_accuracy(db_path, sample_limit=60):
    """
    Backtest forecast_monthly_prices() on products with >= 3 historical price points
    by holding out the latest recorded point and measuring MAE & MAPE.
    """
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT p.id, p.category, p.mrp
            FROM products p
            JOIN price_history ph ON ph.product_id = p.id
            GROUP BY p.id
            HAVING COUNT(ph.id) >= 3
            LIMIT ?
            """,
            (sample_limit,),
        ).fetchall()

        errors = []
        pct_errors = []

        for r in rows:
            hist = conn.execute(
                """
                SELECT price, recorded_at
                FROM price_history
                WHERE product_id = ?
                ORDER BY recorded_at ASC, id ASC
                """,
                (r["id"],),
            ).fetchall()
            if len(hist) < 3:
                continue

            train_hist = [{"price": float(h["price"]), "recorded_at": h["recorded_at"]} for h in hist[:-1]]
            actual_last = float(hist[-1]["price"])
            if actual_last <= 0:
                continue

            anchor_price = train_hist[-1]["price"]
            pred_res = forecast_monthly_prices(
                current_price=anchor_price,
                history=train_hist,
                category=r["category"] or "",
                product_id=r["id"],
                mrp=r["mrp"],
                months_ahead=1,
            )
            if not pred_res["forecast"]:
                continue
            pred_price = float(pred_res["forecast"][0]["price"])
            err = abs(actual_last - pred_price)
            errors.append(err)
            pct_errors.append((err / actual_last) * 100.0)
    finally:
        conn.close()

    if not errors:
        return {
            "evaluated_products": 0,
            "mae": 0.0,
            "mape_percent": 0.0,
            "note": "No products with >=3 historical points available for backtest.",
        }

    return {
        "evaluated_products": len(errors),
        "mae": round(statistics.mean(errors), 2),
        "mape_percent": round(statistics.mean(pct_errors), 2),
        "note": "Walk-forward holdout evaluation on recorded price_history.",
    }
