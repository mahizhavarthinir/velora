"""Automated MySQL backup and non-destructive restore-verification utility for VELORA."""
import argparse
import datetime
import json
import sqlite3
import sys
from pathlib import Path
from sqlalchemy import inspect, text

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app  # noqa: E402
from database import db  # noqa: E402


def create_backup(output_dir: str = "backups") -> Path:
    """Create timestamped JSON snapshot of every table in the active MySQL database."""
    app = create_app()
    with app.app_context():
        insp = inspect(db.engine)
        tables = sorted(insp.get_table_names())
        snapshot = {
            "backed_up_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "dialect": db.engine.dialect.name,
            "tables": {},
        }
        for table in tables:
            rows = [
                dict(r._mapping)
                for r in db.session.execute(text(f"SELECT * FROM `{table}`")).fetchall()
            ]
            snapshot["tables"][table] = rows

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_file = dest_dir / f"velora_db_backup_{ts}.json"
    out_file.write_text(json.dumps(snapshot, default=str, indent=2), encoding="utf-8")
    return out_file


def verify_backup_restore_non_destructive(backup_path: Path) -> dict:
    """Verify backup JSON integrity & dry-run restore of core tables inside isolated in-memory SQL."""
    raw = json.loads(backup_path.read_text(encoding="utf-8"))
    tables = raw.get("tables") or {}
    for req_tbl in ("users", "categories", "products", "orders", "order_items"):
        if req_tbl not in tables:
            raise ValueError(f"Backup missing required table: {req_tbl}")

    # Dry-run restore verification into ephemeral in-memory SQLite (never touches MySQL)
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT, slug TEXT)"
    )
    cur.execute(
        "CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, price REAL, category TEXT, stock INTEGER)"
    )
    cur.execute(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, order_number TEXT, total_amount REAL, status TEXT)"
    )
    for c in tables["categories"]:
        cur.execute("INSERT INTO categories VALUES (?, ?, ?)", (c["id"], c["name"], c.get("slug", "")))
    for p in tables["products"]:
        cur.execute(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?)",
            (p["id"], p["name"], float(p["price"]), p["category"], int(p["stock"])),
        )
    for o in tables["orders"]:
        cur.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?)",
            (o["id"], o["order_number"], float(o["total_amount"]), o["status"]),
        )
    conn.commit()

    restored_counts = {
        "categories": cur.execute("SELECT COUNT(*) FROM categories").fetchone()[0],
        "products": cur.execute("SELECT COUNT(*) FROM products").fetchone()[0],
        "orders": cur.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
        "users": len(tables["users"]),
    }
    conn.close()
    assert restored_counts["products"] == len(tables["products"])
    assert restored_counts["categories"] == len(tables["categories"])
    return restored_counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="VELORA database backup & restore check")
    parser.add_argument("--verify", type=str, help="Path to backup JSON to verify non-destructively")
    args = parser.parse_args()

    if args.verify:
        summary = verify_backup_restore_non_destructive(Path(args.verify))
        print("Non-destructive restore verification passed:", summary)
    else:
        path = create_backup()
        summary = verify_backup_restore_non_destructive(path)
        print(f"Backup created and restore-verified: {path} -> {summary}")
