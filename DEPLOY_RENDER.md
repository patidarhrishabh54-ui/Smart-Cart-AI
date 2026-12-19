# Deploy the public demo on Render

The repository includes a Render Blueprint in `render.yaml`. The public catalog
seed contains product data only. Account, OTP, cart and alert records are excluded.
Product photos in `static/images/products/real/` are included in the hosted demo.
Ensure you have permission to publish the photos. Missing images use a category illustration.

1. Push the repository to GitHub.
2. Sign in at https://dashboard.render.com and choose **New > Blueprint**.
3. Connect the GitHub repository and review the free web service configuration.
4. Apply the Blueprint. Render generates the Flask secret and provides an HTTPS URL.
5. For Gemini Copilot, add `GEMINI_API_KEY` in the service's Environment settings.
   Set `GEMINI_MODEL` to a model available to your key. Keep keys out of GitHub.

Free web services sleep when idle and their local filesystem is temporary.
Cart and alert changes can be lost on restart. Public login is disabled because
the local demo OTP flow does not deliver or securely verify codes. Use a
persistent database and a real authentication provider before serving real users.
The price forecasts are illustrative estimates, not verified future prices.

To test the hosted entry point locally, set `FLASK_SECRET_KEY` to a random value
and run `python -m flask --app wsgi run`. For normal local development, continue
using `python app.py`.

To refresh the public catalog after editing the local database, run
`python export_public_catalog.py` and commit only the generated
`data/public_catalog.sqlite.gz` file.

## Indian store comparison

Product details include search links for Croma, Reliance Digital, Amazon India,
Flipkart and other Indian retailers. The Find current store prices button uses
Google Shopping results through SerpApi when SERPAPI_KEY is configured in the
Render service environment. Add the key under Render > Environment and redeploy.
Keep the key private. Searches are limited to five per process per UTC day and
cached for one hour. Results depend on retailer coverage and may differ by
variant or location. Confirm the final price at the retailer.
