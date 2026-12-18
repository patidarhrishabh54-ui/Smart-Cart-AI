# SmartCart AI

A college minor-project prototype for multi-category e-commerce comparison and predictive analytics.

## Features
- Multi-category product search and filters
- Demo listings representing Amazon, Flipkart, Myntra and Meesho
- Discount and lowest listed price comparison
- Ratings and review counts
- Basic TextBlob review sentiment analysis
- Scikit-learn Linear Regression price trend demonstration
- SQLite database and Chart.js comparison chart

## Setup (Windows / VS Code)

1. Install Python 3.11 or 3.12 and VS Code.
2. Open this folder in VS Code.
3. Open Terminal > New Terminal.
4. Create a virtual environment:

   `python -m venv .venv`

5. Activate it in PowerShell:

   `.venv\\Scripts\\Activate.ps1`

   If PowerShell blocks activation, use Command Prompt terminal and run:

   `.venv\\Scripts\\activate.bat`
   6. Install packages:

   `python -m pip install -r requirements.txt`

7. Run:

   `python app.py`

8. Open http://127.0.0.1:5000 in your browser.

The SQLite database is created automatically on first run.

## Important academic note
The bundled marketplace listings are sample data and are not live or verified offers. The SerpApi importer can add results from searches using your own key. Forecasts use recorded monthly prices when available and otherwise show clearly labeled approximate estimates based on product type, current price, and recent observed changes. Estimates are not guaranteed market prices.


## Included product categories
Electronics, Clothing & Fashion, Skincare & Personal Care, Daily-Use Essentials, Home & Kitchen, Books & Stationery, Baby & Kids, and Sports & Fitness. Grocery & Food is excluded. All marketplace prices in the starter catalog are illustrative demo data.

## SerpApi product import

`import_real_products.py` includes a larger India-focused query catalog. Each uncached query uses one SerpApi search, and each query returns only the Shopping results exposed by Google for that search. The script caps each run at 45 new searches by default to stay below the free plan's published hourly limit. Run it again to continue through uncached queries; successful results are cached, so previous queries do not use quota again. SerpApi's free plan has a monthly quota, so the importer cannot provide a complete or exhaustive market catalog. Products without a usable title, price, or image are skipped.

Preview the expanded query list with `python import_real_products.py --list`. To replace demo listings with the imported catalog, use `python import_real_products.py --replace-demo`; the script creates a timestamped database backup before modifying products. For incremental imports that retain existing catalog data, omit `--replace-demo`.

### Build real price history

New products start with one observed price. The app shows an approximate forecast until it has records from at least three distinct months. Re-importing cached results does not count as a fresh observation. To refresh selected products with new provider data, run `python import_real_products.py --refresh-prices --max-searches 5 --query "iphone 17"`. The script records at most one price observation per product per day. Use targeted queries and stay within your plan quota.

## AI Copilot

Copy `.env.example` to `.env` and set `GEMINI_API_KEY` if you want Gemini to interpret shopping requests. Product matches and prices come from the local catalog. Without a key, Copilot uses local matching. Restart the app after changing `.env`.

For optional local multilingual search, see [HF_LOCAL_SETUP.md](HF_LOCAL_SETUP.md).
