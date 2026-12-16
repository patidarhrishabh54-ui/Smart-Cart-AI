"""SmartCart AI price forecasting and best-time-to-buy engine."""

from datetime import datetime
import hashlib
import math
import random

_NP = None
_RIDGE = None


def _get_ml_deps():
    global _NP, _RIDGE
    if _NP is None:
        import numpy as np
        from sklearn.linear_model import Ridge
        _NP = np
        _RIDGE = Ridge
    return _NP, _RIDGE


# Typical Indian e-commerce sale months (1=Jan ... 12=Dec) with expected dip factor.
SALE_EVENTS = {
    1: ("Republic Day Sale", -0.055),
    3: ("Spring / Holi Deals", -0.025),
    5: ("Summer Mega Sale", -0.045),
    7: ("Monsoon / Prime Days", -0.060),
    8: ("Independence Day Sale", -0.055),
    10: ("Festive / Big Billion Sale", -0.090),
    11: ("Diwali / Black Friday Sale", -0.075),
    12: ("Year-End Clearance", -0.040),
}

CATEGORY_VOLATILITY = {
    "mobiles": 1.15,
    "laptops": 1.05,
    "electronics": 1.10,
    "audio": 1.25,
    "tv": 1.15,
    "gaming": 1.00,
    "cameras": 0.90,
    "fashion": 1.35,
    "home": 1.05,
    "beauty": 0.85,
    "books": 0.65,
}


def _add_months(year, month, offset):
    """Return (year, month) offset months ahead."""
    total = (year * 12 + (month - 1)) + offset
    return total // 12, (total % 12) + 1


def _month_label(year, month):
    return datetime(year, month, 1).strftime("%b %Y")


def _category_factor(category):
    text = (category or "").lower()
    for key, factor in CATEGORY_VOLATILITY.items():
        if key in text:
            return factor
    return 1.0


def _product_seed(product_id, current_price):
    raw = f"{product_id}:{round(float(current_price or 0), 2)}".encode("utf-8")
    digest = hashlib.md5(raw).hexdigest()
    return int(digest[:8], 16)


def _seasonal_adjustment(month_num, category_factor):
    """Return seasonal multiplier delta and optional sale event label."""
    event = SALE_EVENTS.get(month_num)
    if event:
        name, base_dip = event
        return base_dip * category_factor, name

    # Mild off-season drift in non-sale months.
    wave = 0.015 * math.sin((month_num / 12.0) * 2 * math.pi)
    return wave * category_factor, "Regular pricing"


def _fit_trend_model(prices):
    """Fit a regularized linear + seasonal regression on observed price points."""
    np, Ridge = _get_ml_deps()
    n = len(prices)
    x_vals = np.arange(n, dtype=float)
    features = np.column_stack([
        x_vals,
        np.sin(2 * np.pi * x_vals / 6.0),
        np.cos(2 * np.pi * x_vals / 6.0),
    ])
    model = Ridge(alpha=1.5)
    model.fit(features, np.array(prices, dtype=float))
    return model, n


def build_synthetic_history(current_price, category="", product_id=0, months=6):
    """Create a deterministic 6-month reference series when DB history is sparse."""
    price = float(current_price or 0)
    if price <= 0:
        return []

    now = datetime.now()
    cat_factor = _category_factor(category)
    seed = _product_seed(product_id, price)
    rng = random.Random(seed)

    points = []
    for back in range(months, 0, -1):
        yr, mo = _add_months(now.year, now.month, -back)
        adj, _ = _seasonal_adjustment(mo, cat_factor)
        jitter = rng.uniform(-0.025, 0.035)
        # Older months tend to be slightly higher for tech/consumer goods.
        age_premium = 0.012 * back * min(cat_factor, 1.2)
        hist_price = round(price * (1.0 + age_premium + adj * 0.5 + jitter), 2)
        hist_price = max(hist_price, round(price * 0.78, 2))
        points.append({
            "recorded_at": f"{yr:04d}-{mo:02d}-15",
            "month": _month_label(yr, mo),
            "price": hist_price,
            "source": "Market Reference",
            "estimated": True,
        })

    points.append({
        "recorded_at": now.strftime("%Y-%m-%d"),
        "month": _month_label(now.year, now.month),
        "price": round(price, 2),
        "source": "Current Price",
        "estimated": False,
    })
    return points


def forecast_monthly_prices(
    current_price,
    history=None,
    category="",
    product_id=0,
    mrp=None,
    months_ahead=6,
    target_months=None,
):
    """
    Predict monthly future prices and recommend the best time to buy.

    Uses real price_history when >= 3 points exist; otherwise blends Ridge
    regression over a category-aware historical baseline with Indian sale-cycle
    seasonality. Always returns a clear customer-oriented recommendation.
    """
    price = float(current_price or 0)
    if price <= 0:
        return {
            "current": 0.0,
            "forecast": [],
            "best_month": None,
            "signal": "COMPARE",
            "trend": "Price unavailable",
            "suggestion": "Check store prices before purchasing.",
            "selected_prediction": None,
            "data_source": "none",
            "effective_history": [],
        }

    months_ahead = max(1, min(12, int(months_ahead or 6)))
    if target_months is not None:
        target_months = max(0, min(12, int(target_months)))
        months_ahead = max(months_ahead, target_months)

    observed_prices = [
        float(item["price"])
        for item in (history or [])
        if item.get("price") is not None and float(item.get("price") or 0) > 0
    ]

    if len(observed_prices) >= 3:
        data_source = "historical_model"
        effective_history = list(history)
        series_for_fit = observed_prices + [price]
    else:
        data_source = "category_seasonal_estimate"
        effective_history = build_synthetic_history(
            price, category=category, product_id=product_id, months=6
        )
        series_for_fit = [pt["price"] for pt in effective_history]

    model, n_obs = _fit_trend_model(series_for_fit)
    np, _ = _get_ml_deps()
    cat_factor = _category_factor(category)
    now = datetime.now()

    # Bound forecasts to realistic retail ranges.
    floor_price = price * 0.72
    if mrp and float(mrp) > price:
        ceiling_price = min(float(mrp) * 1.02, price * 1.18)
    else:
        ceiling_price = price * 1.15

    forecast = []
    for step in range(1, months_ahead + 1):
        yr, mo = _add_months(now.year, now.month, step)
        idx = n_obs - 1 + step
        feat = np.array([[
            idx,
            math.sin(2 * np.pi * idx / 6.0),
            math.cos(2 * np.pi * idx / 6.0),
        ]])
        raw_pred = float(model.predict(feat)[0])

        # Blend model trajectory with seasonal retail sale adjustments.
        seasonal_delta, sale_note = _seasonal_adjustment(mo, cat_factor)
        blended = (0.55 * raw_pred) + (0.45 * price * (1.0 + seasonal_delta))
        predicted = max(floor_price, min(ceiling_price, blended))
        predicted = round(predicted, 2)

        spread = max(0.025, 0.018 * step)
        low_est = round(max(floor_price * 0.96, predicted * (1.0 - spread)), 2)
        high_est = round(min(ceiling_price * 1.03, predicted * (1.0 + spread)), 2)

        savings = round(price - predicted, 2)
        change_pct = round(((predicted - price) / price) * 100, 2)

        forecast.append({
            "months_ahead": step,
            "month": _month_label(yr, mo),
            "date": f"{yr:04d}-{mo:02d}",
            "price": predicted,
            "predicted_price": predicted,
            "low_est": low_est,
            "high_est": high_est,
            "savings": savings,
            "change_percent": change_pct,
            "sale_note": sale_note,
        })

    best_entry = min(forecast, key=lambda item: item["price"])
    best_savings = round(price - best_entry["price"], 2)
    best_savings_pct = round((best_savings / price) * 100, 1) if price else 0.0

    discount_pct = 0.0
    if mrp and float(mrp) > price:
        discount_pct = ((float(mrp) - price) / float(mrp)) * 100

    # Clear customer-facing signal.
    if best_savings_pct >= 4.0 and best_savings >= 100:
        signal = f"WAIT UNTIL {best_entry['month'].upper()}"
        trend = f"Expected drop of {best_savings_pct:.1f}% by {best_entry['month']}"
        suggestion = (
            f"Best time to buy: {best_entry['month']} ({best_entry['sale_note']}). "
            f"Waiting {best_entry['months_ahead']} month(s) could save around ₹{best_savings:,.0f}."
        )
    elif best_savings <= 0 or discount_pct >= 25:
        signal = "BUY NOW"
        trend = "At or near predicted low"
        suggestion = (
            f"Good time to buy now at ₹{price:,.0f}. "
            f"Prices are expected to stay flat or rise over the next {months_ahead} months."
        )
    else:
        signal = "BUY OR TRACK"
        trend = "Mild seasonal fluctuation"
        suggestion = (
            f"Price is fairly stable. Minor dip (~₹{max(0, best_savings):,.0f}) possible in "
            f"{best_entry['month']}; compare stores or set a target price alert."
        )

    selected_prediction = None
    if target_months is not None:
        if target_months == 0:
            selected_prediction = {
                "months_ahead": 0,
                "month": _month_label(now.year, now.month) + " (Now)",
                "price": round(price, 2),
                "savings": 0.0,
                "change_percent": 0.0,
                "sale_note": "Current listed price",
                "verdict": "Buying immediately at current price.",
            }
        else:
            match = next(
                (item for item in forecast if item["months_ahead"] == target_months),
                forecast[-1],
            )
            verdict = (
                f"Save ~₹{match['savings']:,.0f} vs today!"
                if match["savings"] > 50
                else (
                    f"Likely ~₹{abs(match['savings']):,.0f} costlier than today — buying earlier is better."
                    if match["savings"] < -50
                    else "Almost same as today's price."
                )
            )
            selected_prediction = {**match, "verdict": verdict}

    return {
        "current": round(price, 2),
        "forecast": forecast,
        "best_month": best_entry,
        "best_savings": best_savings,
        "best_savings_pct": best_savings_pct,
        "signal": signal,
        "trend": trend,
        "suggestion": suggestion,
        "selected_prediction": selected_prediction,
        "data_source": data_source,
        "effective_history": effective_history,
        "note": (
            "Model trained on recorded product history."
            if data_source == "historical_model"
            else "Estimated using Ridge regression + category seasonal retail cycles."
        ),
    }


def predict_price(current_price, history=None, category="", months_ahead=1):
    """Backwards-compatible helper returning short-horizon prediction summary."""
    result = forecast_monthly_prices(
        current_price=current_price,
        history=history,
        category=category,
        months_ahead=max(1, months_ahead),
    )
    first = result["forecast"][0] if result["forecast"] else {}
    return {
        "current": result["current"],
        "predicted_14_days": first.get("price", result["current"]),
        "change_percent": first.get("change_percent", 0.0),
        "best_month": result["best_month"],
        "signal": result["signal"],
        "note": result["note"],
    }
