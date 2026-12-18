"""Export only catalog data for the public demo. Never export account or cart data."""
import gzip
import shutil
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TABLES = (
    "products", "price_history", "stores", "store_prices", "product_specs",
    "product_categories", "product_attributes", "product_variants", "product_colors", "product_images",
)


def main():
    source = sqlite3.connect(f"{(ROOT / 'smartcart.db').as_uri()}?mode=ro", uri=True)
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "catalog.sqlite"
            target = sqlite3.connect(path)
            try:
                for table in TABLES:
                    row = source.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
                    ).fetchone()
                    if not row:
                        continue
                    target.execute(row[0])
                    columns = [r[1] for r in source.execute(f'PRAGMA table_info("{table}")')]
                    names = ",".join(f'"{col}"' for col in columns)
                    placeholders = ",".join("?" for _ in columns)
                    rows = source.execute(f'SELECT {names} FROM "{table}"')
                    if table == "products":
                        # Retain product image paths and omit free-text reviews.
                        rows = (
                            tuple("" if col == "review_text" else value
                                  for col, value in zip(columns, row))
                            for row in rows
                        )
                    target.executemany(f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})', rows)
                target.commit()
            finally:
                target.close()
            output = ROOT / "data" / "public_catalog.sqlite.gz"
            output.parent.mkdir(exist_ok=True)
            with path.open("rb") as src, gzip.open(output, "wb", compresslevel=9) as dst:
                shutil.copyfileobj(src, dst)
            print(f"Public catalog exported: {output.stat().st_size} bytes")
    finally:
        source.close()


if __name__ == "__main__":
    main()
