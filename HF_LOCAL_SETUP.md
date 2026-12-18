# Free local Hugging Face search

The hosted Hugging Face Inference Providers API is not a free service for free accounts under its current pricing. SmartCart can instead download a public multilingual embedding model from Hugging Face once and run it locally without an inference API token or per-query API charges.

From the project folder, activate the virtual environment and install the optional dependencies:

```powershell
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-hf-local.txt
```

Add these settings to `.env`, then restart the Flask app:

```dotenv
SMARTCART_USE_HF_LOCAL=true
HF_LOCAL_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
```

The first semantic search downloads the model; later searches use the local model. If the optional package or model cannot load, search falls back to the existing TF-IDF implementation. This changes semantic product matching, not product catalogs, prices, or forecast data.
