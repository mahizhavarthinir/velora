"""Phase 10D Operations routes: Delivery Zones, Fulfilment Centres, Centre Inventory, Delivery Partners & Serviceability."""
from datetime import datetime, timezone
from decimal import Decimal
from flask import Blueprint, jsonify, render_template, request, session
from database import db
from models.cart import CartItem
from models.extras import Notification
from models.operations import (
    CenterInventory,
    DeliveryAttempt,
    DeliveryPartner,
    DeliveryZone,
    FulfillmentCenter,
    OrderStatusHistory,
    StockMovement,
)
from models.order import ORDER_STATUSES, Order
from models.product import Product
from models.user import User
from services.auth_service import (
    admin_required,
    delivery_partner_required,
    get_current_user,
)
from services.cart_service import get_cart_summary
from services.otp_service import notify_order_sms_event
from services.quick_commerce_service import (
    QuickCommerceError,
    adjust_center_inventory,
    check_cart_serviceability,
    finalize_center_stock_on_delivery,
    get_active_partner_for_user,
    record_order_status_history,
    transfer_center_inventory,
    validate_indian_pincode,
)
from services.security_service import record_audit_log, validate_password_strength

operations_bp = Blueprint("operations", __name__)


def _mask_order_for_partner(order: Order) -> dict:
    """Serialize order for its assigned delivery partner with PII masked after completion."""
    done_or_cancelled = order.status in ("Delivered", "Cancelled")
    phone = order.customer_phone or ""
    if done_or_cancelled:
        last4 = phone[-4:] if len(phone) >= 4 else "****"
        masked_phone = f"******{last4}"
        masked_addr = f"{order.city} - {order.postal_code} (Protected after {order.status})"
    else:
        masked_phone = phone
        masked_addr = order.shipping_address

    return {
        "id": order.id,
        "order_number": order.order_number,
        "customer_name": order.customer_name,
        "customer_phone": masked_phone,
        "shipping_address": masked_addr,
        "city": order.city,
        "postal_code": order.postal_code,
        "delivery_date": order.delivery_date or "",
        "delivery_slot": order.delivery_slot or "",
        "estimated_delivery": order.estimated_delivery or "",
        "is_quick_commerce": bool(order.is_quick_commerce),
        "fulfillment_center_name": order.fulfillment_center.name if order.fulfillment_center else "",
        "status": order.status,
        "delivery_status": order.delivery_status or order.status,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "total_amount": float(order.total_amount),
        "item_count": sum(i.quantity for i in order.items),
        "items": [
            {
                "product_name": i.product_name,
                "quantity": i.quantity,
                "selected_variant": i.selected_variant or "Standard",
            }
            for i in order.items
        ],
        "assigned_at": order.assigned_at.isoformat() if order.assigned_at else None,
        "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
        "delivery_proof_note": order.delivery_proof_note or "",
        "delivery_attempts": [a.to_dict() for a in order.delivery_attempts],
        "pii_masked": done_or_cancelled,
    }


# ----------------- Customer & Checkout Quick-Commerce Serviceability -----------------
@operations_bp.route("/api/quick-commerce/serviceability", methods=["GET", "POST"])
def api_quick_commerce_serviceability():
    """Check operational delivery zone, centre eligibility & stock availability for cart or product."""
    user = get_current_user()
    data = request.get_json(silent=True) or {} if request.method == "POST" else {}
    raw_pin = (
        (data.get("pincode") if request.method == "POST" else request.args.get("pincode"))
        or session.get("delivery_pincode")
        or (user.delivery_pincode if user and user.delivery_pincode else "")
        or ""
    ).strip()
    require_quick = str(
        data.get("require_quick")
        if request.method == "POST"
        else request.args.get("require_quick", "1")
    ).strip().lower() not in ("0", "false", "no")

    line_specs: list[tuple[Product, int]] = []
    single_pid = data.get("product_id") if request.method == "POST" else request.args.get("product_id")
    if single_pid not in (None, ""):
        try:
            pid = int(single_pid)
            qty = max(
                1,
                int(
                    (data.get("quantity") if request.method == "POST" else request.args.get("quantity"))
                    or 1
                ),
            )
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid product_id or quantity."}), 400
        product = db.session.get(Product, pid)
        if not product:
            return jsonify({"error": "Product not found."}), 404
        line_specs.append((product, qty))
    else:
        if user:
            for row in CartItem.query.filter_by(user_id=user.id).all():
                prod = db.session.get(Product, row.product_id)
                if prod:
                    line_specs.append((prod, row.quantity))
        else:
            summary = get_cart_summary(None)
            for item in summary.get("items", []):
                prod = db.session.get(Product, item["product_id"])
                if prod:
                    line_specs.append((prod, int(item["quantity"])))

    if not raw_pin:
        return (
            jsonify(
                {
                    "valid": False,
                    "serviceable": False,
                    "pincode": "",
                    "reason": "Enter a 6-digit Indian PIN code to check operational delivery availability.",
                    "zone": None,
                    "fulfillment_center": None,
                    "unavailable_items": [],
                    "item_checks": [],
                }
            ),
            200,
        )

    result = check_cart_serviceability(raw_pin, line_specs, require_quick=require_quick)
    if not result["valid"]:
        return jsonify(result), 400
    return jsonify(result), 200


# ----------------- Admin Views -----------------
@operations_bp.route("/admin/delivery-zones")
@admin_required
def admin_delivery_zones_page():
    return render_template("admin/delivery_zones.html", active_tab="delivery_zones")


@operations_bp.route("/admin/fulfillment")
@admin_required
def admin_fulfillment_page():
    return render_template("admin/fulfillment.html", active_tab="fulfillment")


@operations_bp.route("/admin/delivery-partners")
@admin_required
def admin_delivery_partners_page():
    return render_template(
        "admin/delivery_partners.html",
        active_tab="delivery_partners",
        order_statuses=ORDER_STATUSES,
    )


# ----------------- Admin Delivery Zones CRUD -----------------
@operations_bp.route("/api/admin/delivery-zones", methods=["GET", "POST"])
@admin_required
def api_admin_delivery_zones():
    if request.method == "GET":
        zones = DeliveryZone.query.order_by(DeliveryZone.id.desc()).all()
        centers = FulfillmentCenter.query.order_by(FulfillmentCenter.name.asc()).all()
        return (
            jsonify(
                {
                    "zones": [z.to_dict() for z in zones],
                    "centers": [c.to_dict() for c in centers],
                }
            ),
            200,
        )

    data = request.get_json(silent=True) or {}
    ok, pin_or_err = validate_indian_pincode(data.get("pincode") or "")
    if not ok:
        return jsonify({"error": pin_or_err}), 400
    city = (data.get("city") or "").strip()
    zone_name = (data.get("zone_name") or "").strip()
    if len(city) < 2 or len(zone_name) < 2:
        return jsonify({"error": "City and zone name are required."}), 400

    center_id = data.get("fulfillment_center_id")
    if center_id in (None, ""):
        center_id = None
    else:
        try:
            center_id = int(center_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid fulfilment centre ID."}), 400
        if not db.session.get(FulfillmentCenter, center_id):
            return jsonify({"error": "Selected fulfilment centre does not exist."}), 404

    if DeliveryZone.query.filter_by(
        pincode=pin_or_err, fulfillment_center_id=center_id
    ).first():
        return jsonify({"error": f"A zone already exists for PIN {pin_or_err} and that centre."}), 409

    try:
        delivery_fee = Decimal(str(data.get("delivery_fee", 0) or 0))
        min_order = Decimal(str(data.get("min_order_amount", 0) or 0))
        free_thresh = (
            Decimal(str(data.get("free_delivery_threshold")))
            if data.get("free_delivery_threshold") not in (None, "")
            else None
        )
        est_mins = (
            int(data.get("estimated_minutes"))
            if data.get("estimated_minutes") not in (None, "")
            else None
        )
        est_days = max(1, int(data.get("estimated_days", 2) or 2))
        cut_off_hour = int(data.get("cut_off_hour", 21) if data.get("cut_off_hour") not in (None, "") else 21)
    except Exception:
        return jsonify({"error": "Invalid numeric values for zone fees or delivery window."}), 400

    if delivery_fee < 0 or min_order < 0 or (free_thresh is not None and free_thresh < 0):
        return jsonify({"error": "Fees and order thresholds cannot be negative."}), 400
    if not (0 <= cut_off_hour <= 23):
        return jsonify({"error": "Cut-off hour must be between 0 and 23."}), 400

    zone = DeliveryZone(
        pincode=pin_or_err,
        city=city[:100],
        zone_name=zone_name[:120],
        fulfillment_center_id=center_id,
        delivery_fee=delivery_fee,
        min_order_amount=min_order,
        free_delivery_threshold=free_thresh,
        estimated_minutes=est_mins,
        estimated_days=est_days,
        is_quick_eligible=bool(data.get("is_quick_eligible", False)),
        is_active=bool(data.get("is_active", True)),
        serviceability_notes=(data.get("serviceability_notes") or "").strip()[:255] or None,
        cut_off_hour=cut_off_hour,
    )
    db.session.add(zone)
    db.session.commit()

    record_audit_log(
        action="delivery_zone_created",
        target_type="delivery_zone",
        target_id=zone.id,
        details=f"pin={zone.pincode} center={zone.fulfillment_center_id} quick={zone.is_quick_eligible}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Delivery zone created.", "zone": zone.to_dict()}), 201


@operations_bp.route("/api/admin/delivery-zones/<int:zone_id>", methods=["PUT", "DELETE"])
@admin_required
def api_admin_delivery_zone_detail(zone_id: int):
    zone = db.session.get(DeliveryZone, zone_id)
    if not zone:
        return jsonify({"error": "Delivery zone not found."}), 404

    if request.method == "DELETE":
        pin = zone.pincode
        db.session.delete(zone)
        db.session.commit()
        record_audit_log(
            action="delivery_zone_deleted",
            target_type="delivery_zone",
            target_id=zone_id,
            details=f"pin={pin}",
            actor_user=get_current_user(),
        )
        return jsonify({"message": "Delivery zone deleted."}), 200

    data = request.get_json(silent=True) or {}
    if "pincode" in data:
        ok, pin_or_err = validate_indian_pincode(data.get("pincode") or "")
        if not ok:
            return jsonify({"error": pin_or_err}), 400
        zone.pincode = pin_or_err
    if "city" in data and str(data["city"]).strip():
        zone.city = str(data["city"]).strip()[:100]
    if "zone_name" in data and str(data["zone_name"]).strip():
        zone.zone_name = str(data["zone_name"]).strip()[:120]
    if "fulfillment_center_id" in data:
        cid = data["fulfillment_center_id"]
        if cid in (None, ""):
            zone.fulfillment_center_id = None
        else:
            center = db.session.get(FulfillmentCenter, int(cid))
            if not center:
                return jsonify({"error": "Fulfilment centre not found."}), 404
            zone.fulfillment_center_id = center.id
    for num_field in ("delivery_fee", "min_order_amount"):
        if num_field in data and data[num_field] not in (None, ""):
            val = Decimal(str(data[num_field]))
            if val < 0:
                return jsonify({"error": f"{num_field} cannot be negative."}), 400
            setattr(zone, num_field, val)
    if "free_delivery_threshold" in data:
        raw = data["free_delivery_threshold"]
        if raw in (None, ""):
            zone.free_delivery_threshold = None
        else:
            val = Decimal(str(raw))
            if val < 0:
                return jsonify({"error": "free_delivery_threshold cannot be negative."}), 400
            zone.free_delivery_threshold = val
    if "estimated_minutes" in data:
        zone.estimated_minutes = (
            int(data["estimated_minutes"])
            if data["estimated_minutes"] not in (None, "")
            else None
        )
    if "estimated_days" in data and data["estimated_days"] not in (None, ""):
        zone.estimated_days = max(1, int(data["estimated_days"]))
    if "is_quick_eligible" in data:
        zone.is_quick_eligible = bool(data["is_quick_eligible"])
    if "is_active" in data:
        zone.is_active = bool(data["is_active"])
    if "serviceability_notes" in data:
        zone.serviceability_notes = (data.get("serviceability_notes") or "").strip()[:255] or None
    if "cut_off_hour" in data and data["cut_off_hour"] not in (None, ""):
        zone.cut_off_hour = max(0, min(23, int(data["cut_off_hour"])))

    db.session.commit()
    record_audit_log(
        action="delivery_zone_updated",
        target_type="delivery_zone",
        target_id=zone.id,
        details=f"pin={zone.pincode} is_active={zone.is_active} quick={zone.is_quick_eligible}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Delivery zone updated.", "zone": zone.to_dict()}), 200


# ----------------- Admin Fulfilment Centres & Centre Inventory -----------------
@operations_bp.route("/api/admin/fulfillment-centers", methods=["GET", "POST"])
@admin_required
def api_admin_fulfillment_centers():
    if request.method == "GET":
        centers = FulfillmentCenter.query.order_by(FulfillmentCenter.id.desc()).all()
        return jsonify({"centers": [c.to_dict() for c in centers]}), 200

    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    city = (data.get("city") or "").strip()
    ok, pin_or_err = validate_indian_pincode(data.get("postal_code") or "")
    if len(code) < 2 or len(name) < 2 or len(city) < 2:
        return jsonify({"error": "Centre code, name, and city are required."}), 400
    if not ok:
        return jsonify({"error": pin_or_err}), 400
    if FulfillmentCenter.query.filter_by(code=code).first():
        return jsonify({"error": f"Fulfilment centre code '{code}' already exists."}), 409

    cap_raw = data.get("capacity_units")
    cap_units = int(cap_raw) if cap_raw not in (None, "") and str(cap_raw).isdigit() else None
    center = FulfillmentCenter(
        code=code[:40],
        name=name[:140],
        city=city[:100],
        state=(data.get("state") or "").strip()[:100] or None,
        postal_code=pin_or_err,
        address=(data.get("address") or "").strip() or None,
        contact_phone=(data.get("contact_phone") or "").strip()[:40] or None,
        contact_email=(data.get("contact_email") or "").strip()[:180] or None,
        operating_hours=(data.get("operating_hours") or "07:00 - 22:00").strip()[:120],
        capacity_units=cap_units,
        supports_quick_commerce=bool(data.get("supports_quick_commerce", False)),
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(center)
    db.session.commit()
    record_audit_log(
        action="fulfillment_center_created",
        target_type="fulfillment_center",
        target_id=center.id,
        details=f"code={center.code} pin={center.postal_code} quick={center.supports_quick_commerce}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Fulfilment centre created.", "center": center.to_dict()}), 201


@operations_bp.route("/api/admin/fulfillment-centers/<int:center_id>", methods=["PUT"])
@admin_required
def api_admin_update_fulfillment_center(center_id: int):
    center = db.session.get(FulfillmentCenter, center_id)
    if not center:
        return jsonify({"error": "Fulfilment centre not found."}), 404

    data = request.get_json(silent=True) or {}
    if "postal_code" in data:
        ok, pin_or_err = validate_indian_pincode(data.get("postal_code") or "")
        if not ok:
            return jsonify({"error": pin_or_err}), 400
        center.postal_code = pin_or_err
    for field, limit in (
        ("name", 140),
        ("city", 100),
        ("state", 100),
        ("contact_phone", 40),
        ("contact_email", 180),
        ("operating_hours", 120),
    ):
        if field in data:
            val = (data.get(field) or "").strip()[:limit]
            if field in ("name", "city") and len(val) < 2:
                return jsonify({"error": f"{field} must be at least 2 characters."}), 400
            setattr(center, field, val or None if field not in ("name", "city", "operating_hours") else val or "07:00 - 22:00")
    if "address" in data:
        center.address = (data.get("address") or "").strip() or None
    if "capacity_units" in data:
        cap_val = data.get("capacity_units")
        if cap_val in (None, ""):
            center.capacity_units = None
        else:
            try:
                parsed_cap = int(cap_val)
            except (TypeError, ValueError):
                return jsonify({"error": "capacity_units must be a positive integer."}), 400
            if parsed_cap < 0:
                return jsonify({"error": "capacity_units cannot be negative."}), 400
            center.capacity_units = parsed_cap
    if "supports_quick_commerce" in data:
        center.supports_quick_commerce = bool(data["supports_quick_commerce"])
    if "is_active" in data:
        center.is_active = bool(data["is_active"])

    db.session.commit()
    record_audit_log(
        action="fulfillment_center_updated",
        target_type="fulfillment_center",
        target_id=center.id,
        details=f"code={center.code} is_active={center.is_active} quick={center.supports_quick_commerce}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Fulfilment centre updated.", "center": center.to_dict()}), 200


@operations_bp.route("/api/admin/center-inventory", methods=["GET"])
@admin_required
def api_admin_center_inventory():
    center_id = request.args.get("center_id")
    low_stock = request.args.get("low_stock")
    search = (request.args.get("search") or "").strip()

    q = CenterInventory.query.join(Product, Product.id == CenterInventory.product_id)
    if center_id and center_id.isdigit():
        q = q.filter(CenterInventory.fulfillment_center_id == int(center_id))
    if search:
        pat = f"%{search}%"
        q = q.filter(db.or_(Product.name.ilike(pat), Product.sku.ilike(pat)))
    rows = q.order_by(CenterInventory.updated_at.desc()).limit(250).all()
    items = [r.to_dict() for r in rows]
    if low_stock in ("1", "true", "yes"):
        items = [i for i in items if i["is_low_stock"]]
    return jsonify({"inventory": items}), 200


@operations_bp.route("/api/admin/center-inventory/adjust", methods=["POST"])
@admin_required
def api_admin_adjust_center_inventory():
    data = request.get_json(silent=True) or {}
    try:
        center_id = int(data.get("fulfillment_center_id"))
        product_id = int(data.get("product_id"))
        delta = int(data.get("delta"))
        reorder = (
            int(data.get("reorder_level"))
            if data.get("reorder_level") not in (None, "")
            else None
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Valid fulfilment_center_id, product_id, and delta are required."}), 400

    movement_type = (data.get("movement_type") or "adjustment").strip()[:40]
    notes = (data.get("notes") or "").strip()
    admin = get_current_user()
    try:
        inv = adjust_center_inventory(
            center_id=center_id,
            product_id=product_id,
            delta=delta,
            movement_type=movement_type,
            notes=notes,
            actor_user_id=admin.id if admin else None,
            reorder_level=reorder,
        )
    except QuickCommerceError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="center_inventory_adjusted",
        target_type="center_inventory",
        target_id=inv.id,
        details=f"center={center_id} product={product_id} delta={delta} avail={inv.available_quantity}",
        actor_user=admin,
    )
    return jsonify({"message": "Centre inventory updated.", "inventory": inv.to_dict()}), 200


@operations_bp.route("/api/admin/center-inventory/transfer", methods=["POST"])
@admin_required
def api_admin_transfer_center_inventory():
    data = request.get_json(silent=True) or {}
    try:
        from_cid = int(data.get("from_center_id"))
        to_cid = int(data.get("to_center_id"))
        product_id = int(data.get("product_id"))
        quantity = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid source centre, destination centre, product_id, and quantity are required."}), 400

    admin = get_current_user()
    try:
        src_inv, dst_inv = transfer_center_inventory(
            from_center_id=from_cid,
            to_center_id=to_cid,
            product_id=product_id,
            quantity=quantity,
            notes=(data.get("notes") or "").strip(),
            actor_user_id=admin.id if admin else None,
        )
    except QuickCommerceError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="center_inventory_transferred",
        target_type="center_inventory",
        target_id=src_inv.id,
        details=f"from={from_cid} to={to_cid} product={product_id} qty={quantity}",
        actor_user=admin,
    )
    return (
        jsonify(
            {
                "message": f"Transferred {quantity} unit(s) between centres.",
                "source": src_inv.to_dict(),
                "destination": dst_inv.to_dict(),
            }
        ),
        200,
    )


@operations_bp.route("/api/admin/stock-movements", methods=["GET"])
@admin_required
def api_admin_stock_movements():
    center_id = request.args.get("center_id")
    product_id = request.args.get("product_id")
    q = StockMovement.query
    if center_id and center_id.isdigit():
        q = q.filter(StockMovement.fulfillment_center_id == int(center_id))
    if product_id and product_id.isdigit():
        q = q.filter(StockMovement.product_id == int(product_id))
    rows = q.order_by(StockMovement.id.desc()).limit(200).all()

    center_map = {c.id: c.name for c in FulfillmentCenter.query.all()}
    out = []
    for row in rows:
        item = row.to_dict()
        item["product_name"] = row.product.name if row.product else ""
        item["fulfillment_center_name"] = center_map.get(row.fulfillment_center_id, "Global")
        out.append(item)
    return jsonify({"movements": out}), 200


# ----------------- Admin Delivery Partners & Order Assignment -----------------
@operations_bp.route("/api/admin/delivery-partners", methods=["GET", "POST"])
@admin_required
def api_admin_delivery_partners():
    if request.method == "GET":
        partners = DeliveryPartner.query.order_by(DeliveryPartner.id.desc()).all()
        centers = FulfillmentCenter.query.order_by(FulfillmentCenter.name.asc()).all()
        return (
            jsonify(
                {
                    "partners": [p.to_dict(include_contact=True) for p in partners],
                    "centers": [c.to_dict() for c in centers],
                }
            ),
            200,
        )

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    phone = (data.get("phone") or "").strip()
    vehicle_type = (data.get("vehicle_type") or "Two-Wheeler").strip()[:40]
    vehicle_number = (data.get("vehicle_number") or "").strip()[:40] or None
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if len(name) < 2 or len(phone) < 8:
        return jsonify({"error": "Partner name and valid phone number are required."}), 400
    if DeliveryPartner.query.filter_by(phone=phone).first():
        return jsonify({"error": f"A delivery partner with phone '{phone}' already exists."}), 409

    center_id = data.get("fulfillment_center_id")
    if center_id in (None, ""):
        center_id = None
    else:
        center_id = int(center_id)
        if not db.session.get(FulfillmentCenter, center_id):
            return jsonify({"error": "Fulfilment centre not found."}), 404

    linked_user_id = None
    if email:
        if "@" not in email or "." not in email:
            return jsonify({"error": "Invalid partner portal email address."}), 400
        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            return jsonify({"error": f"Email '{email}' is already registered."}), 409
        ok_pw, pw_err = validate_password_strength(password)
        if not ok_pw:
            return jsonify({"error": pw_err}), 400
        partner_user = User(
            name=name[:120],
            email=email,
            phone=phone[:40],
            role="delivery_partner",
            is_active=bool(data.get("is_active", True)),
            loyalty_points=0,
        )
        partner_user.set_password(password)
        db.session.add(partner_user)
        db.session.flush()
        linked_user_id = partner_user.id

    partner = DeliveryPartner(
        user_id=linked_user_id,
        name=name[:120],
        phone=phone[:30],
        vehicle_type=vehicle_type,
        vehicle_number=vehicle_number,
        fulfillment_center_id=center_id,
        status=(data.get("status") or "Available").strip()[:30],
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(partner)
    db.session.commit()

    record_audit_log(
        action="delivery_partner_created",
        target_type="delivery_partner",
        target_id=partner.id,
        details=f"name={partner.name} center={partner.fulfillment_center_id} portal_user={bool(linked_user_id)}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Delivery partner created.", "partner": partner.to_dict(include_contact=True)}), 201


@operations_bp.route("/api/admin/delivery-partners/<int:partner_id>", methods=["PUT"])
@admin_required
def api_admin_update_delivery_partner(partner_id: int):
    partner = db.session.get(DeliveryPartner, partner_id)
    if not partner:
        return jsonify({"error": "Delivery partner not found."}), 404

    data = request.get_json(silent=True) or {}
    if "name" in data and len(str(data["name"]).strip()) >= 2:
        partner.name = str(data["name"]).strip()[:120]
    if "vehicle_type" in data and str(data["vehicle_type"]).strip():
        partner.vehicle_type = str(data["vehicle_type"]).strip()[:40]
    if "vehicle_number" in data:
        partner.vehicle_number = (data.get("vehicle_number") or "").strip()[:40] or None
    if "status" in data and data["status"] in ("Available", "On Delivery", "Offline"):
        partner.status = data["status"]
    if "fulfillment_center_id" in data:
        cid = data["fulfillment_center_id"]
        if cid in (None, ""):
            partner.fulfillment_center_id = None
        else:
            c = db.session.get(FulfillmentCenter, int(cid))
            if not c:
                return jsonify({"error": "Fulfilment centre not found."}), 404
            partner.fulfillment_center_id = c.id
    if "is_active" in data:
        partner.is_active = bool(data["is_active"])
        if partner.user:
            partner.user.is_active = partner.is_active

    db.session.commit()
    record_audit_log(
        action="delivery_partner_updated",
        target_type="delivery_partner",
        target_id=partner.id,
        details=f"is_active={partner.is_active} status={partner.status}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Delivery partner updated.", "partner": partner.to_dict(include_contact=True)}), 200


@operations_bp.route("/api/admin/orders/<int:order_id>/assign-partner", methods=["POST"])
@admin_required
def api_admin_assign_order_partner(order_id: int):
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if order.status in ("Cancelled", "Delivered"):
        return jsonify({"error": f"Cannot assign a delivery partner to a {order.status} order."}), 400

    data = request.get_json(silent=True) or {}
    try:
        partner_id = int(data.get("delivery_partner_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid delivery_partner_id is required."}), 400

    partner = db.session.get(DeliveryPartner, partner_id)
    if not partner or not partner.is_active:
        return jsonify({"error": "Selected delivery partner is inactive or does not exist."}), 400

    if (
        order.fulfillment_center_id
        and partner.fulfillment_center_id
        and order.fulfillment_center_id != partner.fulfillment_center_id
    ):
        return (
            jsonify(
                {
                    "error": "Selected delivery partner is assigned to a different fulfilment centre."
                }
            ),
            400,
        )

    admin = get_current_user()
    now = datetime.now(timezone.utc)
    prev_status = order.status
    order.delivery_partner_id = partner.id
    order.delivery_status = "Assigned"
    order.assigned_at = now
    partner.status = "On Delivery"
    if order.status in ("Pending", "Confirmed"):
        order.status = "Processing"

    record_order_status_history(
        order,
        prev_status,
        order.status,
        note=f"Assigned to delivery partner {partner.name} ({partner.vehicle_type})",
        changed_by_user_id=admin.id if admin else None,
    )
    db.session.add(
        Notification(
            user_id=order.user_id,
            title=f"Delivery Partner Assigned ({order.order_number})",
            message=f"{partner.name} has been assigned to deliver your order.",
            link="/orders",
        )
    )
    db.session.commit()

    record_audit_log(
        action="order_partner_assigned",
        target_type="order",
        target_id=order.id,
        details=f"order={order.order_number} partner_id={partner.id} ({partner.name})",
        actor_user=admin,
    )
    return jsonify({"message": f"Order assigned to {partner.name}.", "order": order.to_dict()}), 200


# ----------------- Delivery Partner Portal & APIs -----------------
@operations_bp.route("/delivery-partner")
@delivery_partner_required
def delivery_partner_page():
    user = get_current_user()
    partner = get_active_partner_for_user(user)
    return render_template("delivery_partner.html", partner=partner)


@operations_bp.route("/api/delivery-partner/orders", methods=["GET"])
@delivery_partner_required
def api_partner_list_orders():
    user = get_current_user()
    partner = get_active_partner_for_user(user)
    orders = (
        Order.query.filter_by(delivery_partner_id=partner.id)
        .order_by(Order.assigned_at.desc(), Order.created_at.desc())
        .all()
    )
    return (
        jsonify(
            {
                "partner": partner.to_dict(include_contact=True),
                "orders": [_mask_order_for_partner(o) for o in orders],
            }
        ),
        200,
    )


@operations_bp.route("/api/delivery-partner/orders/<int:order_id>", methods=["GET"])
@delivery_partner_required
def api_partner_get_order(order_id: int):
    user = get_current_user()
    partner = get_active_partner_for_user(user)
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if order.delivery_partner_id != partner.id:
        return jsonify({"error": "You are only authorized to access your own assigned deliveries."}), 403
    return jsonify({"order": _mask_order_for_partner(order)}), 200


@operations_bp.route("/api/delivery-partner/orders/<int:order_id>/status", methods=["PUT"])
@delivery_partner_required
def api_partner_update_delivery_status(order_id: int):
    user = get_current_user()
    partner = get_active_partner_for_user(user)
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if order.delivery_partner_id != partner.id:
        return jsonify({"error": "You are not assigned to this order."}), 403
    if order.status in ("Cancelled", "Delivered"):
        return jsonify({"error": f"Order is already finalized as {order.status}."}), 400

    data = request.get_json(silent=True) or {}
    outcome = (data.get("delivery_status") or "").strip()
    allowed = ("Picked Up", "Out for Delivery", "Attempted", "Failed", "Delivered")
    if outcome not in allowed:
        return jsonify({"error": f"Invalid delivery status. Allowed: {', '.join(allowed)}."}), 400

    failure_reason = (data.get("failure_reason") or "").strip()[:255]
    proof_note = (data.get("proof_note") or "").strip()[:255]
    proof_code = (data.get("proof_code") or "").strip()[:60]

    if outcome in ("Attempted", "Failed") and len(failure_reason) < 5:
        return jsonify({"error": "A failure/attempt reason (5+ characters) is required."}), 400
    if outcome == "Delivered" and not proof_note and not proof_code:
        proof_note = f"Confirmed delivered by {partner.name}"

    now = datetime.now(timezone.utc)
    prev_order_status = order.status
    attempt_num = len(order.delivery_attempts) + 1

    attempt = DeliveryAttempt(
        order_id=order.id,
        delivery_partner_id=partner.id,
        attempt_number=attempt_num,
        outcome=outcome,
        failure_reason=failure_reason or None,
        proof_note=proof_note or None,
        proof_code=proof_code or None,
        attempted_at=now,
    )
    db.session.add(attempt)

    order.delivery_status = outcome
    note = proof_note or failure_reason or f"Partner update: {outcome}"

    if outcome == "Picked Up":
        order.status = "Shipped"
    elif outcome == "Out for Delivery":
        order.status = "Out for Delivery"
    elif outcome == "Delivered":
        order.status = "Delivered"
        order.delivered_at = now
        order.delivery_proof_note = proof_note
        finalize_center_stock_on_delivery(order, actor_user_id=user.id)
        remaining_active = Order.query.filter(
            Order.delivery_partner_id == partner.id,
            Order.id != order.id,
            Order.status.notin_(["Delivered", "Cancelled"]),
        ).count()
        if remaining_active == 0:
            partner.status = "Available"

    record_order_status_history(
        order,
        prev_order_status,
        order.status,
        note=f"[{outcome}] {note}",
        changed_by_user_id=user.id,
    )
    db.session.commit()

    from services.notification_service import dispatch_notification_event

    if outcome == "Out for Delivery":
        dispatch_notification_event(
            user_id=order.user_id,
            event_type="out_for_delivery",
            category="order",
            order_id=order.id,
            context={
                "order_number": order.order_number,
                "delivery_slot": order.delivery_slot or "Today",
            },
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"ord:{order.id}:out_for_delivery",
        )
        notify_order_sms_event(order, "out_for_delivery")
    elif outcome == "Delivered":
        dispatch_notification_event(
            user_id=order.user_id,
            event_type="order_delivered",
            category="order",
            order_id=order.id,
            context={"order_number": order.order_number},
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"ord:{order.id}:order_delivered",
        )
        notify_order_sms_event(order, "order_delivered")
    else:
        dispatch_notification_event(
            user_id=order.user_id,
            event_type=f"delivery_attempt_{attempt_num}",
            category="order",
            order_id=order.id,
            context={
                "title": f"Delivery Update ({order.order_number})",
                "message": f"Status: {outcome}" + (f" — {failure_reason}" if failure_reason else ""),
                "order_number": order.order_number,
            },
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"ord:{order.id}:attempt:{attempt_num}:{outcome}",
        )

    record_audit_log(
        action="partner_delivery_status_updated",
        target_type="order",
        target_id=order.id,
        details=f"order={order.order_number} outcome={outcome} attempt={attempt_num}",
        actor_user=user,
    )

    return jsonify(
        {
            "message": f"Delivery marked as {outcome}.",
            "order": _mask_order_for_partner(order),
            "attempt": attempt.to_dict(),
        }
    ), 200
