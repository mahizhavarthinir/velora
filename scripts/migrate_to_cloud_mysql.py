"""Safe, idempotent MySQL 8 Cloud connection verifier and backup-to-cloud migrator for VELORA."""
import argparse
import datetime
import json
import sys
from pathlib import Path
from sqlalchemy import inspect, text

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app  # noqa: E402
from database import _apply_incremental_migrations, db  # noqa: E402


def _register_all_models() -> None:
    """Import every SQLAlchemy model so db.metadata covers all 48 tables."""
    import models  # noqa: F401
    from models.operations import (  # noqa: F401
        Banner,
        CenterInventory,
        DeliveryAttempt,
        DeliveryPartner,
        DeliveryZone,
        FulfillmentCenter,
        InventoryReservation,
        NewsletterSubscriber,
        OrderStatusHistory,
        PurchaseOrder,
        StockMovement,
        StoreTaxSetting,
        Supplier,
    )
    from models.product import (  # noqa: F401
        BeautyCollection,
        Brand,
        Category,
        FrequentlyBoughtAssociation,
        Product,
        ProductImage,
        ProductVariant,
    )
    from models.order import (  # noqa: F401
        Order,
        OrderItem,
        PaymentTransaction,
        PaymentWebhookEvent,
        RefundTransaction,
    )
    from models.supply_chain import GoodsReceipt, StockTransfer  # noqa: F401
    from models.notifications import (  # noqa: F401
        NotificationOutbox,
        NotificationPreference,
        NotificationTemplate,
    )
    from models.cart import CartItem  # noqa: F401
    from models.extras import (  # noqa: F401
        Address,
        AuditLog,
        CancellationRequest,
        Coupon,
        GiftCard,
        Notification,
        OtpVerification,
        ReturnPolicy,
        ReturnRequest,
        Review,
        SmsLog,
        SupportConversation,
        SupportMessage,
        SupportTicket,
    )


def _coerce_row_values(row: dict, column_types: dict[str, str]) -> dict:
    """Convert serialized JSON backup values back into native DB parameter types."""
    out = {}
    for col, val in row.items():
        if val is None:
            out[col] = None
            continue
        ctype = (column_types.get(col) or "").upper()
        if isinstance(val, str) and ("DATETIME" in ctype or "TIMESTAMP" in ctype):
            s = val.strip()
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            try:
                dt = datetime.datetime.fromisoformat(s)
                if dt.tzinfo is not None:
                    dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
                out[col] = dt
                continue
            except ValueError:
                pass
        elif isinstance(val, str) and ctype == "DATE":
            try:
                out[col] = datetime.date.fromisoformat(val[:10])
                continue
            except ValueError:
                pass
        out[col] = val
    return out


def check_target_connection(app=None) -> dict:
    """Verify live MySQL/SQL connectivity, TLS cipher, charset, and table counts without exposing secrets."""
    own_app = app or create_app()
    with own_app.app_context():
        url = db.engine.url
        dialect = db.engine.dialect.name
        info: dict = {
            "connected": False,
            "dialect": dialect,
            "host": url.host or "",
            "port": url.port or 3306,
            "database": url.database or "",
            "server_version": "",
            "ssl_cipher": "",
            "tables_count": 0,
            "core_counts": {},
        }
        db.session.execute(text("SELECT 1")).scalar()
        info["connected"] = True
        if dialect == "mysql":
            info["server_version"] = str(db.session.execute(text("SELECT VERSION()")).scalar() or "")
            cipher_row = db.session.execute(text("SHOW STATUS LIKE 'Ssl_cipher'")).fetchone()
            info["ssl_cipher"] = str(cipher_row[1]) if cipher_row and len(cipher_row) > 1 else ""
        insp = inspect(db.engine)
        tbls = sorted(insp.get_table_names())
        info["tables_count"] = len(tbls)
        for tbl in ("categories", "brands", "products", "product_images", "product_variants", "users", "orders", "order_items"):
            if tbl in tbls:
                info["core_counts"][tbl] = int(
                    db.session.execute(text(f"SELECT COUNT(*) FROM `{tbl}`")).scalar() or 0
                )
        return info


def migrate_backup_to_target(backup_path: Path, app=None, backup_target_dir: Path | None = None) -> dict:
    """Create schema cleanly in target DB and migrate missing records idempotently from verified JSON."""
    raw = json.loads(backup_path.read_text(encoding="utf-8"))
    source_tables: dict[str, list[dict]] = raw.get("tables") or {}
    if not source_tables:
        raise ValueError("Backup file contains zero tables.")

    own_app = app or create_app()
    with own_app.app_context():
        _register_all_models()
        insp = inspect(db.engine)
        dialect = db.engine.dialect.name
        pre_tables = sorted(insp.get_table_names())

        # Create pre-migration snapshot if target already has tables/data
        pre_backup_path = None
        if pre_tables and backup_target_dir is not None:
            pre_snapshot = {
                "backed_up_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "dialect": dialect,
                "tables": {},
            }
            for t in pre_tables:
                pre_snapshot["tables"][t] = [
                    dict(r._mapping)
                    for r in db.session.execute(text(f"SELECT * FROM `{t}`")).fetchall()
                ]
            backup_target_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            pre_backup_path = backup_target_dir / f"velora_target_pre_migrate_{ts}.json"
            pre_backup_path.write_text(json.dumps(pre_snapshot, default=str, indent=2), encoding="utf-8")

        # Create missing tables and apply additive incremental schema migrations
        db.create_all()
        _apply_incremental_migrations()

        insp = inspect(db.engine)
        target_tables = sorted(insp.get_table_names())
        table_meta: dict[str, dict] = {}
        for tbl_name in target_tables:
            cols_meta = insp.get_columns(tbl_name)
            pk_info = insp.get_pk_constraint(tbl_name) or {}
            table_meta[tbl_name] = {
                "valid_cols": [c["name"] for c in cols_meta],
                "col_types": {c["name"]: str(c["type"]) for c in cols_meta},
                "pk_cols": pk_info.get("constrained_columns") or [],
            }
        inserted_counts: dict[str, int] = {}
        final_counts: dict[str, int] = {}

        conn = db.engine.connect()
        trans = conn.begin()
        try:
            if dialect == "mysql":
                conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
            elif dialect == "sqlite":
                conn.execute(text("PRAGMA foreign_keys=OFF"))

            for tbl_name, rows in source_tables.items():
                if tbl_name not in table_meta:
                    continue
                if not rows:
                    inserted_counts[tbl_name] = 0
                    continue

                meta = table_meta[tbl_name]
                valid_cols = meta["valid_cols"]
                col_types = meta["col_types"]
                pk_cols = meta["pk_cols"]

                existing_pks: set = set()
                if len(pk_cols) == 1:
                    pk_col = pk_cols[0]
                    existing_pks = {
                        r[0]
                        for r in conn.execute(text(f"SELECT `{pk_col}` FROM `{tbl_name}`")).fetchall()
                    }

                to_insert = []
                for r in rows:
                    filtered = {k: v for k, v in r.items() if k in valid_cols}
                    if len(pk_cols) == 1 and filtered.get(pk_cols[0]) in existing_pks:
                        continue
                    to_insert.append(_coerce_row_values(filtered, col_types))

                inserted_counts[tbl_name] = len(to_insert)
                if to_insert:
                    insert_cols = list(to_insert[0].keys())
                    col_list_sql = ", ".join(f"`{c}`" for c in insert_cols)
                    bind_list_sql = ", ".join(f":{c}" for c in insert_cols)
                    stmt = text(f"INSERT INTO `{tbl_name}` ({col_list_sql}) VALUES ({bind_list_sql})")
                    batch_size = 200
                    for i in range(0, len(to_insert), batch_size):
                        conn.execute(stmt, to_insert[i : i + batch_size])

            trans.commit()
        except Exception:
            trans.rollback()
            raise
        finally:
            if dialect == "mysql":
                conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
            elif dialect == "sqlite":
                conn.execute(text("PRAGMA foreign_keys=ON"))
            conn.close()

        # Verify target counts across every table
        for tbl_name in target_tables:
            final_counts[tbl_name] = int(
                db.session.execute(text(f"SELECT COUNT(*) FROM `{tbl_name}`")).scalar() or 0
            )

        return {
            "dialect": dialect,
            "tables_verified": len(target_tables),
            "total_records_inserted": sum(inserted_counts.values()),
            "inserted_counts": inserted_counts,
            "final_counts": final_counts,
            "pre_migration_backup": str(pre_backup_path) if pre_backup_path else None,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify & migrate VELORA MySQL schema/data to cloud")
    parser.add_argument("--check-only", action="store_true", help="Check target MySQL connection safely")
    parser.add_argument("--migrate", type=str, help="Path to verified local backup JSON to migrate")
    args = parser.parse_args()

    if args.check_only:
        print("TARGET_DB_STATUS:", json.dumps(check_target_connection(), indent=2))
    elif args.migrate:
        result = migrate_backup_to_target(
            Path(args.migrate),
            backup_target_dir=ROOT_DIR / "backups",
        )
        print("CLOUD_MIGRATION_RESULT:", json.dumps(result, indent=2))
    else:
        print("Specify --check-only or --migrate <backup_json>")
