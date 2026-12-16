"""SmartCart AI sentiment and customer value-for-money analysis."""

_TEXTBLOB_CLS = None


def _get_textblob():
    global _TEXTBLOB_CLS
    if _TEXTBLOB_CLS is None:
        from textblob import TextBlob
        _TEXTBLOB_CLS = TextBlob
    return _TEXTBLOB_CLS


def analyze_sentiment(text):
    """Analyze sentiment polarity of product text or customer review."""
    if not text:
        return {"label": "Not available", "polarity": 0.0}

    TextBlob = _get_textblob()
    polarity = TextBlob(str(text)).sentiment.polarity
    if polarity > 0.1:
        label = "Positive"
    elif polarity < -0.1:
        label = "Negative"
    else:
        label = "Neutral"
    return {"label": label, "polarity": round(polarity, 3)}


def analyze_product_value(product, store_prices=None, intelligence=None):
    """
    Combine TextBlob sentiment, ratings, discount, and store spread into a
    customer-friendly Value-for-Money score (0-100) and money-saving tips.
    """
    description = product.get("description") or product.get("name") or ""
    sentiment = analyze_sentiment(description)

    rating = float(product.get("rating") or 0)
    reviews = int(product.get("reviews") or 0)
    discount = float(product.get("discount") or 0)
    price = float(product.get("price") or 0)

    # Weighted 0-100 customer value score.
    rating_pts = min(40.0, (rating / 5.0) * 40.0) if rating > 0 else 20.0
    discount_pts = min(25.0, discount * 0.65)
    sentiment_pts = 15.0 + (sentiment["polarity"] * 10.0)
    review_pts = min(10.0, (reviews / 50.0) * 10.0) if reviews > 0 else 4.0

    tips = []
    store_savings = 0.0
    cheapest_store = None

    valid_stores = [
        s for s in (store_prices or [])
        if float(s.get("price") or 0) > 0
    ]
    if valid_stores:
        cheapest = min(valid_stores, key=lambda s: float(s["price"]))
        priciest = max(valid_stores, key=lambda s: float(s["price"]))
        cheapest_store = cheapest.get("store_name") or cheapest.get("name") or "Cheapest Store"
        cheapest_price = float(cheapest["price"])
        store_savings = round(max(0.0, max(price, float(priciest["price"])) - cheapest_price), 2)
        if store_savings >= 50:
            tips.append(
                f"Buy from {cheapest_store} (₹{cheapest_price:,.0f}) to save ₹{store_savings:,.0f} vs higher listings."
            )

    if discount >= 15:
        mrp_save = max(0.0, float(product.get("mrp") or price) - price)
        tips.append(f"Currently {int(round(discount))}% off MRP (saving ₹{mrp_save:,.0f}).")

    if intelligence and intelligence.get("best_savings", 0) >= 100:
        best_m = intelligence.get("best_month") or {}
        tips.append(
            f"Forecast indicates ~₹{intelligence['best_savings']:,.0f} extra savings if bought in {best_m.get('month', 'upcoming sale')}."
        )

    if not tips:
        tips.append("Set a Target Price Alert below to get notified on the next price drop.")

    score = int(round(max(20.0, min(98.0, rating_pts + discount_pts + sentiment_pts + review_pts))))
    if score >= 80:
        verdict = "Excellent Value"
    elif score >= 65:
        verdict = "Good Value"
    else:
        verdict = "Fair — Compare Alternatives"

    return {
        "sentiment_label": sentiment["label"],
        "polarity": sentiment["polarity"],
        "value_score": score,
        "verdict": verdict,
        "cheapest_store": cheapest_store,
        "store_savings": store_savings,
        "money_saving_tips": tips,
    }
