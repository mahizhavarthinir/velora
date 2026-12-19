"""Phase 10J Supply Chain, Warehouse Transfers, Suppliers, Purchase Orders & Goods Receipts Admin Routes."""
from flask import Blueprint, jsonify, render_template, request
from database import db
from models.operations import PurchaseOrder, StockMovement, Supplier
from models.supply_chain import GoodsReceipt, StockTransfer
from services.auth_service import admin_required, get_current_user
from services.security_service import record_audit_log
from services.supply_chain_service import (
    SupplyChainError,
    adjust_inventory_with_audit,
    create_purchase_order_record,
    create_stock_transfer_request,
    dispatch_stock_transfer,
    get_low_stock_alerts_and_suggestions,
    get_warehouse_inventory_summary,
    receive_stock_transfer,
    record_goods_receipt,
    review_stock_transfer,
    transition_purchase_order,
)

supply_chain_bp = Blueprint("supply_chain", __name__)


@supply_chain_bp.route("/admin/supply-chain")
@admin_required
def admin_supply_chain_page():
    return render_template("admin/supply_chain.html", active_tab="supply_chain")


@supply_chain_bp.route("/api/admin/warehouses/summary", methods=["GET"])
@admin_required
def api_admin_warehouses_summary():
    cid_raw = request.args.get("center_id")
    cid = int(cid_raw) if cid_raw and cid_raw.isdigit() else None
    return jsonify({"warehouses": get_warehouse_inventory_summary(cid)}), 200


@supply_chain_bp.route("/api/admin/inventory/adjust", methods=["POST"])
@admin_required
def api_admin_inventory_adjust():
    data = request.get_json(silent=True) or {}
    try:
        product_id = int(data.get("product_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid product_id is required."}), 400

    fc_raw = data.get("fulfillment_center_id")
    fc_id = None
    if fc_raw not in (None, ""):
        try:
            fc_id = int(fc_raw)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid fulfillment_center_id."}), 400

    delta = None
    if data.get("delta") not in (None, ""):
        try:
            delta = int(data["delta"])
        except (TypeError, ValueError):
            return jsonify({"error": "delta must be an integer."}), 400

    set_qty = None
    if data.get("set_quantity") not in (None, ""):
        try:
            set_qty = int(data["set_quantity"])
        except (TypeError, ValueError):
            return jsonify({"error": "set_quantity must be an integer."}), 400

    reorder = None
    if data.get("reorder_level") not in (None, ""):
        try:
            reorder = int(data["reorder_level"])
        except (TypeError, ValueError):
            return jsonify({"error": "reorder_level must be an integer."}), 400

    admin = get_current_user()
    try:
        result = adjust_inventory_with_audit(
            product_id=product_id,
            fulfillment_center_id=fc_id,
            delta=delta,
            set_quantity=set_qty,
            reason=data.get("reason") or "",
            movement_type=(data.get("movement_type") or "admin_adjustment").strip()[:40],
            reorder_level=reorder,
            admin_user_id=admin.id if admin else None,
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    mv = result["movement"]
    record_audit_log(
        action="inventory_adjusted",
        target_type="stock_movement",
        target_id=mv["id"],
        details=f"scope={result['scope']} product={product_id} delta={mv['change_amount']} prev={mv['previous_quantity']} new={mv['new_quantity']} reason={mv['reason']}",
        actor_user=admin,
    )
    return jsonify({"message": "Inventory adjusted and audit logged.", **result}), 200


@supply_chain_bp.route("/api/admin/inventory/movements", methods=["GET"])
@admin_required
def api_admin_inventory_movements():
    pid_raw = request.args.get("product_id")
    cid_raw = request.args.get("center_id")
    mtype = (request.args.get("movement_type") or "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = max(1, min(100, int(request.args.get("per_page", 25))))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid pagination parameters."}), 400

    q = StockMovement.query
    if pid_raw and pid_raw.isdigit():
        q = q.filter(StockMovement.product_id == int(pid_raw))
    if cid_raw and cid_raw.isdigit():
        q = q.filter(StockMovement.fulfillment_center_id == int(cid_raw))
    if mtype and mtype != "all":
        q = q.filter(StockMovement.movement_type == mtype)

    total = q.count()
    rows = q.order_by(StockMovement.id.desc()).offset((page - 1) * per_page).limit(per_page).all()
    return jsonify(
        {
            "movements": [m.to_dict() for m in rows],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": max(1, (total + per_page - 1) // per_page),
        }
    ), 200


@supply_chain_bp.route("/api/admin/inventory/low-stock-alerts", methods=["GET"])
@admin_required
def api_admin_low_stock_alerts():
    cid_raw = request.args.get("center_id")
    thresh_raw = request.args.get("threshold", 5)
    try:
        threshold = int(thresh_raw)
        cid = int(cid_raw) if cid_raw and cid_raw.isdigit() else None
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid alert query parameters."}), 400
    return jsonify(get_low_stock_alerts_and_suggestions(global_threshold=threshold, center_id=cid)), 200


# ----------------- Inter-Warehouse Stock Transfers -----------------
@supply_chain_bp.route("/api/admin/stock-transfers", methods=["GET", "POST"])
@admin_required
def api_admin_stock_transfers():
    if request.method == "GET":
        st = (request.args.get("status") or "").strip()
        q = StockTransfer.query
        if st and st != "All":
            q = q.filter(StockTransfer.status == st)
        rows = q.order_by(StockTransfer.id.desc()).limit(200).all()
        return jsonify({"transfers": [t.to_dict() for t in rows]}), 200

    data = request.get_json(silent=True) or {}
    try:
        from_cid = int(data.get("from_center_id"))
        to_cid = int(data.get("to_center_id"))
        pid = int(data.get("product_id"))
        qty = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid from_center_id, to_center_id, product_id, and quantity are required."}), 400

    admin = get_current_user()
    try:
        tr = create_stock_transfer_request(
            from_center_id=from_cid,
            to_center_id=to_cid,
            product_id=pid,
            quantity=qty,
            reason=data.get("reason") or "",
            admin_user_id=admin.id if admin else None,
            idempotency_key=data.get("idempotency_key"),
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="stock_transfer_requested",
        target_type="stock_transfer",
        target_id=tr.id,
        details=f"num={tr.transfer_number} from={from_cid} to={to_cid} pid={pid} qty={qty}",
        actor_user=admin,
    )
    return jsonify({"message": "Stock transfer requested.", "transfer": tr.to_dict()}), 201


@supply_chain_bp.route("/api/admin/stock-transfers/<int:transfer_id>/review", methods=["POST"])
@admin_required
def api_admin_review_stock_transfer(transfer_id: int):
    data = request.get_json(silent=True) or {}
    admin = get_current_user()
    try:
        tr = review_stock_transfer(
            transfer_id=transfer_id,
            decision=data.get("decision") or "",
            admin_user_id=admin.id if admin else None,
            notes=data.get("notes") or "",
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="stock_transfer_reviewed",
        target_type="stock_transfer",
        target_id=tr.id,
        details=f"num={tr.transfer_number} status={tr.status}",
        actor_user=admin,
    )
    return jsonify({"message": f"Transfer {tr.status.lower()}.", "transfer": tr.to_dict()}), 200


@supply_chain_bp.route("/api/admin/stock-transfers/<int:transfer_id>/dispatch", methods=["POST"])
@admin_required
def api_admin_dispatch_stock_transfer(transfer_id: int):
    data = request.get_json(silent=True) or {}
    admin = get_current_user()
    try:
        tr = dispatch_stock_transfer(
            transfer_id=transfer_id,
            mark_in_transit=bool(data.get("mark_in_transit", True)),
            admin_user_id=admin.id if admin else None,
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="stock_transfer_dispatched",
        target_type="stock_transfer",
        target_id=tr.id,
        details=f"num={tr.transfer_number} qty={tr.dispatched_quantity} status={tr.status}",
        actor_user=admin,
    )
    return jsonify({"message": "Stock transfer dispatched.", "transfer": tr.to_dict()}), 200


@supply_chain_bp.route("/api/admin/stock-transfers/<int:transfer_id>/in-transit", methods=["POST"])
@admin_required
def api_admin_mark_transfer_in_transit(transfer_id: int):
    tr = db.session.get(StockTransfer, transfer_id)
    if not tr:
        return jsonify({"error": "Stock transfer not found."}), 404
    if tr.status != "Dispatched":
        return jsonify({"error": f"Transfer must be 'Dispatched' (current: '{tr.status}')."}), 400
    tr.status = "In Transit"
    db.session.commit()
    return jsonify({"message": "Transfer marked In Transit.", "transfer": tr.to_dict()}), 200


@supply_chain_bp.route("/api/admin/stock-transfers/<int:transfer_id>/receive", methods=["POST"])
@admin_required
def api_admin_receive_stock_transfer(transfer_id: int):
    data = request.get_json(silent=True) or {}
    try:
        acc = int(data.get("accepted_quantity", 0))
        dmg = int(data.get("damaged_quantity", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "accepted_quantity and damaged_quantity must be integers."}), 400

    admin = get_current_user()
    try:
        tr = receive_stock_transfer(
            transfer_id=transfer_id,
            accepted_quantity=acc,
            damaged_quantity=dmg,
            discrepancy_notes=data.get("discrepancy_notes") or "",
            admin_user_id=admin.id if admin else None,
            idempotency_key=data.get("idempotency_key"),
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="stock_transfer_received",
        target_type="stock_transfer",
        target_id=tr.id,
        details=f"num={tr.transfer_number} acc={acc} dmg={dmg} status={tr.status}",
        actor_user=admin,
    )
    return jsonify({"message": f"Transfer status: {tr.status}.", "transfer": tr.to_dict()}), 200


# ----------------- Suppliers -----------------
@supply_chain_bp.route("/api/admin/suppliers", methods=["GET", "POST"])
@admin_required
def api_admin_suppliers():
    if request.method == "GET":
        search = (request.args.get("search") or "").strip()
        q = Supplier.query
        if search:
            pat = f"%{search}%"
            q = q.filter(db.or_(Supplier.name.ilike(pat), Supplier.code.ilike(pat), Supplier.city.ilike(pat)))
        rows = q.order_by(Supplier.id.desc()).all()
        return jsonify({"suppliers": [s.to_dict(include_sensitive=True) for s in rows]}), 200

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if len(name) < 2:
        return jsonify({"error": "Supplier name must be at least 2 characters."}), 400
    if Supplier.query.filter(db.func.lower(Supplier.name) == name.lower()).first():
        return jsonify({"error": f"Supplier '{name}' already exists."}), 409

    code = (data.get("code") or "").strip().upper() or None
    if code and Supplier.query.filter_by(code=code).first():
        return jsonify({"error": f"Supplier code '{code}' already exists."}), 409

    sup = Supplier(
        name=name[:140],
        code=code[:40] if code else None,
        contact_person=(data.get("contact_person") or "").strip()[:120] or None,
        contact_email=(data.get("contact_email") or "").strip()[:180] or None,
        contact_phone=(data.get("contact_phone") or "").strip()[:40] or None,
        address=(data.get("address") or "").strip() or None,
        city=(data.get("city") or "").strip()[:100] or None,
        country=(data.get("country") or "India").strip()[:80],
        gstin=(data.get("gstin") or "").strip().upper()[:30] or None,
        notes=(data.get("notes") or "").strip()[:300] or None,
        is_approved=bool(data.get("is_approved", True)),
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(sup)
    db.session.commit()
    record_audit_log(
        action="supplier_created",
        target_type="supplier",
        target_id=sup.id,
        details=f"name={sup.name} gstin={sup.gstin or ''}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Supplier created.", "supplier": sup.to_dict(include_sensitive=True)}), 201


@supply_chain_bp.route("/api/admin/suppliers/<int:supplier_id>", methods=["GET", "PUT", "DELETE"])
@admin_required
def api_admin_supplier_detail(supplier_id: int):
    sup = db.session.get(Supplier, supplier_id)
    if not sup:
        return jsonify({"error": "Supplier not found."}), 404

    if request.method == "GET":
        return jsonify(
            {
                "supplier": sup.to_dict(include_sensitive=True),
                "products": [{"id": p.id, "name": p.name, "sku": p.sku or "", "stock": int(p.stock or 0)} for p in (sup.products or [])],
                "purchase_orders": [po.to_dict() for po in (sup.purchase_orders or [])],
            }
        ), 200

    if request.method == "DELETE":
        if sup.purchase_orders:
            sup.is_active = False
            db.session.commit()
            record_audit_log(action="supplier_deactivated", target_type="supplier", target_id=sup.id, actor_user=get_current_user())
            return jsonify({"message": "Supplier has purchase history; deactivated cleanly.", "supplier": sup.to_dict()}), 200
        db.session.delete(sup)
        db.session.commit()
        record_audit_log(action="supplier_deleted", target_type="supplier", target_id=supplier_id, actor_user=get_current_user())
        return jsonify({"message": "Supplier deleted."}), 200

    data = request.get_json(silent=True) or {}
    if "name" in data and len((data.get("name") or "").strip()) >= 2:
        sup.name = data["name"].strip()[:140]
    for field, limit in (
        ("code", 40),
        ("contact_person", 120),
        ("contact_email", 180),
        ("contact_phone", 40),
        ("city", 100),
        ("country", 80),
        ("gstin", 30),
        ("notes", 300),
    ):
        if field in data:
            val = (data.get(field) or "").strip()[:limit] or None
            setattr(sup, field, val)
    if "address" in data:
        sup.address = (data.get("address") or "").strip() or None
    if "is_approved" in data:
        sup.is_approved = bool(data["is_approved"])
    if "is_active" in data:
        sup.is_active = bool(data["is_active"])
    db.session.commit()
    record_audit_log(action="supplier_updated", target_type="supplier", target_id=sup.id, details=f"name={sup.name} active={sup.is_active}", actor_user=get_current_user())
    return jsonify({"message": "Supplier updated.", "supplier": sup.to_dict(include_sensitive=True)}), 200


# ----------------- Purchase Orders & Goods Receipts -----------------
@supply_chain_bp.route("/api/admin/purchase-orders", methods=["GET", "POST"])
@admin_required
def api_admin_purchase_orders():
    if request.method == "GET":
        st = (request.args.get("status") or "").strip()
        sup_id = request.args.get("supplier_id")
        q = PurchaseOrder.query
        if st and st != "All":
            q = q.filter(PurchaseOrder.status == st)
        if sup_id and sup_id.isdigit():
            q = q.filter(PurchaseOrder.supplier_id == int(sup_id))
        rows = q.order_by(PurchaseOrder.id.desc()).limit(200).all()
        return jsonify({"purchase_orders": [p.to_dict() for p in rows]}), 200

    data = request.get_json(silent=True) or {}
    try:
        sup_id = int(data.get("supplier_id"))
        pid = int(data.get("product_id"))
        qty = int(data.get("quantity"))
        fc_id = int(data["fulfillment_center_id"]) if data.get("fulfillment_center_id") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "Valid supplier_id, product_id, and quantity are required."}), 400

    admin = get_current_user()
    try:
        po = create_purchase_order_record(
            supplier_id=sup_id,
            product_id=pid,
            quantity=qty,
            unit_cost=data.get("unit_cost", 0),
            fulfillment_center_id=fc_id,
            expected_delivery_date=data.get("expected_delivery_date"),
            notes=data.get("notes") or "",
            submit=bool(data.get("submit", False)),
            admin_user_id=admin.id if admin else None,
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="purchase_order_created",
        target_type="purchase_order",
        target_id=po.id,
        details=f"po={po.po_number} sup={sup_id} pid={pid} qty={qty} status={po.status}",
        actor_user=admin,
    )
    return jsonify({"message": "Purchase order created.", "purchase_order": po.to_dict()}), 201


@supply_chain_bp.route("/api/admin/purchase-orders/<int:po_id>/status", methods=["POST"])
@admin_required
def api_admin_transition_purchase_order(po_id: int):
    data = request.get_json(silent=True) or {}
    admin = get_current_user()
    try:
        po = transition_purchase_order(
            po_id=po_id,
            target_status=data.get("status") or "",
            admin_user_id=admin.id if admin else None,
            notes=data.get("notes") or "",
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="purchase_order_status_updated",
        target_type="purchase_order",
        target_id=po.id,
        details=f"po={po.po_number} status={po.status}",
        actor_user=admin,
    )
    return jsonify({"message": f"Purchase order updated to {po.status}.", "purchase_order": po.to_dict()}), 200


@supply_chain_bp.route("/api/admin/goods-receipts", methods=["GET", "POST"])
@admin_required
def api_admin_goods_receipts():
    if request.method == "GET":
        po_id = request.args.get("po_id")
        q = GoodsReceipt.query
        if po_id and po_id.isdigit():
            q = q.filter(GoodsReceipt.purchase_order_id == int(po_id))
        rows = q.order_by(GoodsReceipt.id.desc()).limit(200).all()
        return jsonify({"goods_receipts": [g.to_dict() for g in rows]}), 200

    data = request.get_json(silent=True) or {}
    try:
        po_id = int(data.get("purchase_order_id"))
        rec = int(data.get("received_quantity"))
        acc = int(data.get("accepted_quantity"))
        dmg = int(data.get("damaged_quantity", 0))
        rej = int(data.get("rejected_quantity", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid purchase_order_id and integer receipt quantities are required."}), 400

    admin = get_current_user()
    try:
        grn = record_goods_receipt(
            po_id=po_id,
            received_quantity=rec,
            accepted_quantity=acc,
            damaged_quantity=dmg,
            rejected_quantity=rej,
            inspection_notes=data.get("inspection_notes") or "",
            discrepancy_notes=data.get("discrepancy_notes") or "",
            admin_user_id=admin.id if admin else None,
            idempotency_key=data.get("idempotency_key"),
        )
    except SupplyChainError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="goods_receipt_recorded",
        target_type="goods_receipt",
        target_id=grn.id,
        details=f"grn={grn.receipt_number} po={po_id} acc={acc} dmg={dmg} rej={rej}",
        actor_user=admin,
    )
    return jsonify({"message": "Goods receipt verified and stock updated cleanly.", "goods_receipt": grn.to_dict()}), 201
