"""Phase 10J supply chain operational models: inter-warehouse StockTransfer and PO GoodsReceipt."""
from datetime import datetime, timezone
from database import db

TRANSFER_STATUSES = (
    "Requested",
    "Approved",
    "Dispatched",
    "In Transit",
    "Partially Received",
    "Received",
    "Rejected",
    "Cancelled",
)

PO_STATUSES = (
    "Draft",
    "Submitted",
    "Approved",
    "Partially Received",
    "Received",
    "Rejected",
    "Cancelled",
)


class StockTransfer(db.Model):
    __tablename__ = "stock_transfers"

    id = db.Column(db.Integer, primary_key=True)
    transfer_number = db.Column(db.String(40), unique=True, nullable=False, index=True)
    from_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    to_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_quantity = db.Column(db.Integer, nullable=False)
    dispatched_quantity = db.Column(db.Integer, nullable=False, default=0)
    received_quantity = db.Column(db.Integer, nullable=False, default=0)
    damaged_quantity = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(30), nullable=False, default="Requested", index=True)
    reason = db.Column(db.String(255), nullable=False)
    discrepancy_notes = db.Column(db.String(300), nullable=True)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=True, index=True)
    requested_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    dispatched_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    received_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at = db.Column(db.DateTime, nullable=True)
    dispatched_at = db.Column(db.DateTime, nullable=True)
    received_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    from_center = db.relationship("FulfillmentCenter", foreign_keys=[from_center_id])
    to_center = db.relationship("FulfillmentCenter", foreign_keys=[to_center_id])
    product = db.relationship("Product")

    __table_args__ = (
        db.CheckConstraint("requested_quantity > 0", name="ck_transfer_req_qty_pos"),
        db.CheckConstraint("dispatched_quantity >= 0", name="ck_transfer_disp_nonneg"),
        db.CheckConstraint("received_quantity >= 0", name="ck_transfer_rec_nonneg"),
        db.CheckConstraint("damaged_quantity >= 0", name="ck_transfer_dmg_nonneg"),
    )

    def to_dict(self) -> dict:
        in_transit = max(
            0,
            int(self.dispatched_quantity or 0)
            - int(self.received_quantity or 0)
            - int(self.damaged_quantity or 0),
        )
        return {
            "id": self.id,
            "transfer_number": self.transfer_number,
            "from_center_id": self.from_center_id,
            "from_center_code": self.from_center.code if self.from_center else "",
            "from_center_name": self.from_center.name if self.from_center else "",
            "to_center_id": self.to_center_id,
            "to_center_code": self.to_center.code if self.to_center else "",
            "to_center_name": self.to_center.name if self.to_center else "",
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else "",
            "requested_quantity": int(self.requested_quantity),
            "dispatched_quantity": int(self.dispatched_quantity or 0),
            "received_quantity": int(self.received_quantity or 0),
            "damaged_quantity": int(self.damaged_quantity or 0),
            "in_transit_remaining": in_transit,
            "status": self.status,
            "reason": self.reason,
            "discrepancy_notes": self.discrepancy_notes or "",
            "approved_at": self.approved_at.isoformat() if self.approved_at else None,
            "dispatched_at": self.dispatched_at.isoformat() if self.dispatched_at else None,
            "received_at": self.received_at.isoformat() if self.received_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class GoodsReceipt(db.Model):
    __tablename__ = "goods_receipts"

    id = db.Column(db.Integer, primary_key=True)
    receipt_number = db.Column(db.String(40), unique=True, nullable=False, index=True)
    purchase_order_id = db.Column(
        db.Integer,
        db.ForeignKey("purchase_orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    supplier_id = db.Column(
        db.Integer,
        db.ForeignKey("suppliers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    received_quantity = db.Column(db.Integer, nullable=False)
    accepted_quantity = db.Column(db.Integer, nullable=False)
    damaged_quantity = db.Column(db.Integer, nullable=False, default=0)
    rejected_quantity = db.Column(db.Integer, nullable=False, default=0)
    inspection_notes = db.Column(db.String(300), nullable=True)
    discrepancy_notes = db.Column(db.String(300), nullable=True)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=True, index=True)
    received_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )

    purchase_order = db.relationship("PurchaseOrder")
    supplier = db.relationship("Supplier")
    fulfillment_center = db.relationship("FulfillmentCenter")
    product = db.relationship("Product")

    __table_args__ = (
        db.CheckConstraint("received_quantity > 0", name="ck_grn_rec_pos"),
        db.CheckConstraint("accepted_quantity >= 0", name="ck_grn_acc_nonneg"),
        db.CheckConstraint("damaged_quantity >= 0", name="ck_grn_dmg_nonneg"),
        db.CheckConstraint("rejected_quantity >= 0", name="ck_grn_rej_nonneg"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "receipt_number": self.receipt_number,
            "purchase_order_id": self.purchase_order_id,
            "po_number": self.purchase_order.po_number if self.purchase_order else "",
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier.name if self.supplier else "",
            "fulfillment_center_id": self.fulfillment_center_id,
            "fulfillment_center_code": self.fulfillment_center.code if self.fulfillment_center else "GLOBAL",
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else "",
            "received_quantity": int(self.received_quantity),
            "accepted_quantity": int(self.accepted_quantity),
            "damaged_quantity": int(self.damaged_quantity or 0),
            "rejected_quantity": int(self.rejected_quantity or 0),
            "inspection_notes": self.inspection_notes or "",
            "discrepancy_notes": self.discrepancy_notes or "",
            "received_by_user_id": self.received_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
