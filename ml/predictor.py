"""SmartCart AI price forecasting and best-time-to-buy engine."""

from datetime import datetime
import math
import re

_NP = None
_RIDGE = None

# Heuristic promotion windows used only when a product lacks monthly history.
# Values are assumed discounts, not observed prices or confirmed sale dates.
SALE_WINDOWS = {
    1: "New-year / Republic Day", 2: "Winter clearance / gifting",
    3: "Spring clearance", 4: "Quarter-end offers", 5: "Summer offers",
    6: "Mid-year / academic offers", 8: "Independence Day offers",
    9: "Festive offers", 10: "Festive offers", 11: "Festive / year-end offers",
    12: "Year-end clearance",
}

PROMOTION_PROFILES = {
    "mobiles": {1: .05, 8: .035, 9: .06, 10: .05, 11: .04},
    "laptops": {1: .035, 6: .055, 8: .04, 9: .05, 10: .045},
    "accessories": {1: .045, 3: .025, 8: .04, 11: .055},
    "audio": {1: .04, 6: .03, 9: .045, 11: .06},
    "tv": {1: .045, 8: .035, 9: .06, 10: .055, 11: .045},
    "gaming": {1: .04, 6: .035, 8: .045, 11: .06},
    "cameras": {1: .035, 3: .04, 8: .035, 10: .055},
    "kitchen": {1: .035, 4: .045, 9: .05, 11: .04},
    "cooling": {3: .035, 4: .045, 5: .05, 10: .04},
    "heating": {2: .055, 3: .04, 12: .035},
    "fashion": {1: .045, 3: .025, 6: .05, 10: .04, 11: .05},
    "winterwear": {1: .045, 2: .055, 3: .035, 11: .035},
    "footwear": {1: .045, 6: .04, 10: .035, 11: .055},
    "bags": {1: .035, 6: .045, 8: .03, 11: .05},
    "beauty": {2: .025, 3: .04, 10: .045, 11: .055},
    "books": {1: .025, 6: .05, 7: .035, 11: .04},
    "sports": {1: .045, 3: .035, 6: .03, 11: .05},
    "watches": {2: .04, 6: .025, 10: .045, 11: .055},
    "kids": {1: .03, 6: .04, 10: .045, 11: .05},
    "general": {1: .03, 3: .025, 6: .025, 10: .04, 11: .035},
}

# Narrower product types can follow different promotional windows within a
# category. The patterns are illustrative assumptions for sparse histories.
SUBTYPE_PROFILES = {
    "headphones": {1: .04, 6: .05, 11: .055},
    "speakers": {1: .035, 9: .05, 11: .06},
    "refurbished_phone": {1: .035, 3: .055, 10: .05},
    "gaming_laptop": {1: .045, 3: .04, 9: .055, 11: .05},
    "student_laptop": {1: .03, 6: .06, 8: .045, 9: .04},
    "business_laptop": {1: .045, 3: .05, 9: .04},
    "phone_accessory": {1: .05, 3: .03, 8: .04, 11: .045},
    "gaming_peripheral": {1: .04, 3: .045, 8: .04, 11: .055},
    "game_software": {1: .035, 6: .05, 11: .06},
    "running_shoes": {1: .04, 3: .05, 6: .04, 11: .05},
    "sandals": {1: .035, 4: .05, 6: .045, 11: .045},
    "travel_bags": {1: .035, 4: .05, 6: .045, 11: .05},
    "cooling": {3: .045, 4: .05, 5: .055, 10: .04},
    "heating": {1: .04, 2: .055, 3: .045, 12: .035},
    "kitchen_tools": {1: .045, 4: .04, 10: .055, 11: .045},
    "cleaning": {1: .04, 3: .05, 9: .045, 11: .04},
    "furnishing": {4: .035, 6: .04, 10: .055, 11: .04},
    "winterwear": {1: .05, 2: .06, 3: .04, 12: .035},
    "summerwear": {3: .035, 6: .055, 10: .035},
    "skincare": {2: .03, 3: .05, 10: .04, 11: .045},
    "makeup": {2: .045, 3: .035, 10: .05, 11: .055},
    "action_camera": {1: .045, 3: .04, 8: .035, 10: .05},
    "fitness_equipment": {1: .055, 3: .035, 6: .03, 11: .045},
}

# Match only within the catalog family so that a laptop bag cannot be
# classified as a laptop. More specific expressions take precedence.
SUBTYPE_RULES = {
    "mobiles": ((r"\b(refurbished|renewed|pre owned)\b", "refurbished_phone"),),
    "audio": ((r"\b(headphones?|earbuds?|earphones?|headsets?|airdopes)\b", "headphones"),
              (r"\b(speakers?|soundbars?)\b", "speakers")),
    "laptops": ((r"\b(gaming|rog|legion|predator)\b", "gaming_laptop"),
                (r"\b(business|thinkpad|latitude|elitebook)\b", "business_laptop"),
                (r"\b(student|chromebook|education)\b", "student_laptop")),
    "accessories": ((r"\b(charger|cable|case|cover|screen protector)\b", "phone_accessory"),),
    "gaming": ((r"\b(mouse|keyboard|controller|headset)\b", "gaming_peripheral"),
               (r"\b(video game|game disc|game cartridge)\b", "game_software")),
    "footwear": ((r"\b(running|jogging|training)\b", "running_shoes"),
                 (r"\b(sandals?|slippers?|slides)\b", "sandals")),
    "bags": ((r"\b(suitcase|luggage|trolley|travel bag)\b", "travel_bags"),),
    "kitchen": ((r"\b(air conditioner|air cooler|split ac|window ac|ceiling fan)\b", "cooling"),
                (r"\b(room heater|electric heater|radiator)\b", "heating"),
                (r"\b(vacuum|vacuum cleaner|mop)\b", "cleaning"),
                (r"\b(sofa|curtain|furniture|mattress|wardrobe)\b", "furnishing"),
                (r"\b(cookware|mixer|grinder|kettle|pan|pots|utensils)\b", "kitchen_tools")),
    "fashion": ((r"\b(winter jacket|winter coat|sweater|thermal wear)\b", "winterwear"),
                (r"\b(summer dress|summer wear|linen dress)\b", "summerwear")),
    "beauty": ((r"\b(sunscreen|moisturizer|serum|cleanser|skin care|skincare)\b", "skincare"),
               (r"\b(lipstick|mascara|eyeliner|foundation|makeup)\b", "makeup")),
    "cameras": ((r"\b(gopro|action camera|insta360)\b", "action_camera"),),
    "sports": ((r"\b(dumbbells?|barbells?|treadmill|gym weights)\b", "fitness_equipment"),),
}

# Match catalog categories before checking product names. A laptop backpack
# belongs to bags, and a phone charger belongs to accessories.
CATEGORY_PROFILES = {
    "mobiles": "mobiles", "laptops": "laptops", "tablets & mobile accessories": "accessories",
    "audio": "audio", "tv & home": "tv", "gaming": "gaming", "cameras": "cameras",
    "home & kitchen": "kitchen", "fashion": "fashion", "footwear": "footwear",
    "bags & luggage": "bags", "beauty & makeup": "beauty", "skincare & personal care": "beauty",
    "books & stationery": "books", "sports & fitness": "sports",
    "watches & jewellery": "watches", "baby & kids": "kids",
}


def _get_ml_deps():
    global _NP, _RIDGE
    if _NP is None:
        import numpy as np
        from sklearn.linear_model import Ridge
        _NP = np
        _RIDGE = Ridge
    return _NP, _RIDGE


def _add_months(year, month, offset):
    """Return (year, month) offset months ahead."""
    total = (year * 12 + (month - 1)) + offset
    return total // 12, (total % 12) + 1


def _month_label(year, month):
    return datetime(year, month, 1).strftime("%b %Y")


def _promotion_profile(category, product_name=""):
    category = " ".join(str(category or "").casefold().split())
    name = str(product_name or "").casefold()
    family = CATEGORY_PROFILES.get(category, "general")
    for pattern, subtype in SUBTYPE_RULES.get(family, ()):
        if re.search(pattern, name):
            return SUBTYPE_PROFILES[subtype]
    return PROMOTION_PROFILES[family]


def _recent_daily_trend(history, now):
    """Estimate a cautious monthly change from distinct observed dates."""
    daily = {}
    for item in history:
        try:
            day = datetime.fromisoformat(str(item.get("recorded_at") or item.get("date") or "")[:10]).date()
            value = float(item["price"])
            if day <= now.date() and (now.date() - day).days <= 180 and value > 0:
                daily[day] = value
        except (ValueError, TypeError, KeyError):
            continue
    if len(daily) < 2:
        return 0.0
    days = sorted(daily)
    span = (days[-1] - days[0]).days
    monthly_rate = math.log(daily[days[-1]] / daily[days[0]]) * 30 / span
    return max(-0.012, min(0.012, monthly_rate * span / (span + 60)))


def _best_projected_month(forecast, current_price):
    """Prefer the earliest near-tie and avoid recommending negligible drops."""
    if not forecast:
        return None
    lowest = min(item["price"] for item in forecast)
    if lowest > current_price * 0.99:
        return None
    tolerance = current_price * 0.003
    return next(item for item in forecast
                if item["price"] <= lowest + tolerance and item["price"] <= current_price * 0.99)


def _fit_trend_model(prices, month_offsets):
    """Fit a regularized price trend using this product's observed points."""
    np, Ridge = _get_ml_deps()
    features = np.array(month_offsets, dtype=float).reshape(-1, 1)
    model = Ridge(alpha=1.5)
    model.fit(features, np.array(prices, dtype=float))
    return model


def forecast_monthly_prices(
    current_price,
    history=None,
    category="",
    product_id=0,
    mrp=None,
    months_ahead=6,
    target_months=None,
    product_name="",
):
    """
    Predict monthly future prices and recommend the best time to buy.

    Use recorded monthly prices when available. With sparse history, return
    clearly labelled estimates using product type and observed price changes.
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

    observed_history = [
        item for item in (history or [])
        if not item.get("estimated")
        and item.get("price") is not None
        and float(item.get("price") or 0) > 0
    ]
    now = datetime.now()
    now_month_index = now.year * 12 + now.month - 1
    month_samples = {}
    for item in observed_history:
        raw_date = str(item.get("recorded_at") or item.get("date") or "")[:10]
        try:
            recorded = datetime.fromisoformat(raw_date)
        except ValueError:
            continue
        month_index = recorded.year * 12 + recorded.month - 1
        month_samples.setdefault(month_index, []).append(float(item["price"]))
    monthly_history = []
    for month_index, values in sorted(month_samples.items()):
        values.sort()
        middle = len(values) // 2
        median = values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2
        monthly_history.append((month_index, median))

    if len(monthly_history) < 3:
        profile = _promotion_profile(category, product_name)
        recent_monthly_slope = _recent_daily_trend(observed_history, now)
        try:
            reference_price = float(mrp or 0)
        except (TypeError, ValueError):
            reference_price = 0.0
        discount_depth = max(0.0, min(1.0, 1 - price / reference_price)) if reference_price > price else 0.0
        promotion_scale = 1 - 0.45 * min(discount_depth / 0.35, 1.0)
        current_window = profile.get(now.month, 0.0) * promotion_scale
        forecast = []
        for step in range(1, months_ahead + 1):
            yr, mo = _add_months(now.year, now.month, step)
            window = profile.get(mo, 0.0) * promotion_scale
            seasonal_ratio = (1 - window) / (1 - current_window)
            trend_ratio = math.exp(recent_monthly_slope * min(step, 3))
            ceiling = min(reference_price * 1.02, price * 1.12) if reference_price > price else price * 1.12
            predicted = round(max(price * 0.72, min(ceiling, price * seasonal_ratio * trend_ratio)), 2)
            event_name = (SALE_WINDOWS[mo] + " estimate") if mo in profile else "Baseline estimate"
            spread = min(0.24, 0.10 + 0.015 * step)
            forecast.append({
                "months_ahead": step,
                "month": _month_label(yr, mo),
                "date": f"{yr:04d}-{mo:02d}",
                "price": predicted,
                "predicted_price": predicted,
                "low_est": round(max(price * 0.65, predicted * (1 - spread)), 2),
                "high_est": round(min(price * 1.20, predicted * (1 + spread)), 2),
                "savings": round(price - predicted, 2),
                "change_percent": round((predicted - price) / price * 100, 2),
                "sale_note": event_name,
            })
        best_entry = _best_projected_month(forecast, price)
        best_savings = round(price - best_entry["price"], 2) if best_entry else 0.0
        selected = None
        if target_months is not None:
            if target_months == 0:
                selected = {
                    "months_ahead": 0,
                    "month": _month_label(now.year, now.month) + " (Now)",
                    "price": round(price, 2),
                    "savings": 0.0,
                    "change_percent": 0.0,
                    "sale_note": "Current listed price",
                    "verdict": "Current listed price; later values are approximate.",
                }
            else:
                selected = next((item for item in forecast if item["months_ahead"] == target_months), forecast[-1])
                selected = {**selected, "verdict": "Approximate category and recent-trend estimate; not trained on enough product history."}
        return {
            "current": round(price, 2),
            "forecast": forecast,
            "best_month": best_entry,
            "best_savings": best_savings,
            "best_savings_pct": round(best_savings / price * 100, 1) if best_savings else 0.0,
            "signal": "TRACK PRICE",
            "trend": "Approximate estimate · limited product history",
            "suggestion": "Future prices are approximate, based on the listed price, recent change, and broad product-category sale timing. Real monthly history is needed for a product-specific forecast.",
            "selected_prediction": selected,
            "data_source": "category_estimate",
            "effective_history": observed_history,
            "note": f"Approximate estimate only · {len(monthly_history)} of 3 required recorded months. Product-specific trends replace this estimate when enough history is available.",
        }

    data_source = "historical_model"
    effective_history = observed_history
    series_for_fit = [sample[1] for sample in monthly_history] + [price]
    month_offsets = [sample[0] - now_month_index for sample in monthly_history] + [0]
    model = _fit_trend_model(series_for_fit, month_offsets)
    np, _ = _get_ml_deps()

    # Bound forecasts to realistic retail ranges.
    floor_price = price * 0.72
    if mrp and float(mrp) > price:
        ceiling_price = min(float(mrp) * 1.02, price * 1.18)
    else:
        ceiling_price = price * 1.15

    forecast = []
    for step in range(1, months_ahead + 1):
        yr, mo = _add_months(now.year, now.month, step)
        feat = np.array([[step]])
        raw_pred = float(model.predict(feat)[0])

        sale_note = "Trend from this product's monthly price history"
        predicted = max(floor_price, min(ceiling_price, raw_pred))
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

    best_entry = _best_projected_month(forecast, price)
    best_savings = round(price - best_entry["price"], 2) if best_entry else 0.0
    best_savings_pct = round((best_savings / price) * 100, 1) if price else 0.0

    discount_pct = 0.0
    if mrp and float(mrp) > price:
        discount_pct = ((float(mrp) - price) / float(mrp)) * 100

    # Clear customer-facing signal.
    if best_entry is None:
        signal = "TRACK PRICE"
        trend = "No clear product-specific best month"
        suggestion = "This product's recorded prices are too stable to pick one future month. Keep tracking and compare store prices."
    elif best_savings_pct >= 4.0 and best_savings >= 100:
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
            else "Forecast unavailable: insufficient recorded price history."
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
