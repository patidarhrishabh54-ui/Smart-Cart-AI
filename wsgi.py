"""Render/Gunicorn entry point for the public demo."""
import gzip
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ["SMARTCART_PUBLIC_DEMO"] = "1"
if not os.environ.get("FLASK_SECRET_KEY"):
    raise RuntimeError("Set FLASK_SECRET_KEY in the hosting environment.")

seed = ROOT / "data" / "public_catalog.sqlite.gz"
seed_version = hashlib.sha256(seed.read_bytes()).hexdigest()[:12]
database = Path(os.environ.get("SMARTCART_DB_PATH", str(Path(tempfile.gettempdir()) / f"smartcart-demo-{seed_version}.sqlite")))
database.parent.mkdir(parents=True, exist_ok=True)
if not database.exists():
    temporary = database.with_suffix(".initializing")
    with gzip.open(seed, "rb") as src, temporary.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    temporary.replace(database)
os.environ["SMARTCART_DB_PATH"] = str(database)

from app import app, ensure_feature_tables

ensure_feature_tables()
