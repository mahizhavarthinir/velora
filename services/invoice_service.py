from io import BytesIO
from decimal import Decimal
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from models.order import Order
from services.currency_service import format_indian_number


def _fmt_rs(val) -> str:
    return f"Rs. {format_indian_number(Decimal(str(val or 0)))}"


def _pdf_safe(text: str) -> str:
    """Ensure strings render cleanly inside core Helvetica PDF fonts."""
    return str(text or "").encode("latin-1", "replace").decode("latin-1")


def generate_order_invoice_pdf(order: Order) -> bytes:
    """Generate a clean branded VELORA PDF Tax Invoice with full GST & item breakdown."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header band
    pdf.set_fill_color(41, 41, 41)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_xy(14, 10)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_text_color(255, 118, 87)
    pdf.cell(90, 10, "VELORA", new_x=XPos.RIGHT, new_y=YPos.TOP)

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(255, 249, 242)
    pdf.cell(
        92,
        10,
        _pdf_safe(f"TAX INVOICE  |  {order.order_number}"),
        align="R",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_xy(14, 20)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(
        182,
        6,
        _pdf_safe(
            f"Discover More. Shop Better.  |  Origin State: {order.seller_state or 'Karnataka'}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    # Order & Shipping metadata
    pdf.set_text_color(41, 41, 41)
    pdf.set_y(42)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(95, 7, "Billed & Shipped To:", new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(87, 7, "Invoice Summary:", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 9.5)
    created_str = order.created_at.strftime("%Y-%m-%d %H:%M UTC") if order.created_at else ""
    pdf.cell(95, 6, _pdf_safe(order.customer_name), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(87, 6, _pdf_safe(f"Order Date: {created_str}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.cell(95, 6, _pdf_safe(order.customer_email), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(87, 6, _pdf_safe(f"Payment: {order.payment_status} ({order.payment_method})"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.cell(95, 6, _pdf_safe(order.customer_phone), new_x=XPos.RIGHT, new_y=YPos.TOP)
    supply_state = order.shipping_state or "Inter-State / Unspecified"
    pdf.cell(87, 6, _pdf_safe(f"Place of Supply: {supply_state}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.multi_cell(182, 6, _pdf_safe(f"Address: {order.shipping_address}"))
    if order.razorpay_payment_id:
        pdf.cell(182, 5, _pdf_safe(f"Payment Ref: {order.razorpay_payment_id}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    # Table Header
    pdf.set_fill_color(255, 225, 210)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(62, 8, "Product", border=1, fill=True)
    pdf.cell(22, 8, "HSN", border=1, fill=True)
    pdf.cell(12, 8, "Qty", border=1, align="C", fill=True)
    pdf.cell(24, 8, "Taxable", border=1, align="R", fill=True)
    pdf.cell(16, 8, "GST%", border=1, align="R", fill=True)
    pdf.cell(22, 8, "Tax", border=1, align="R", fill=True)
    pdf.cell(24, 8, "Total", border=1, align="R", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Items
    pdf.set_font("Helvetica", "", 8.5)
    for item in order.items:
        name = _pdf_safe(item.product_name[:30])
        hsn = _pdf_safe((item.hsn_code or "-")[:10])
        taxable_val = _fmt_rs(item.taxable_value if item.taxable_value else (float(item.price) * item.quantity))
        if not item.hsn_code and float(item.gst_rate or 0) == 0:
            gst_pct = "Unconf."
        else:
            gst_pct = f"{float(item.gst_rate or 0):.1f}%"
        tax_amt = _fmt_rs(item.tax_amount or 0)
        line_total = _fmt_rs(float(item.price) * item.quantity)
        pdf.cell(62, 7.5, name, border=1)
        pdf.cell(22, 7.5, hsn, border=1)
        pdf.cell(12, 7.5, str(item.quantity), border=1, align="C")
        pdf.cell(24, 7.5, taxable_val, border=1, align="R")
        pdf.cell(16, 7.5, gst_pct, border=1, align="R")
        pdf.cell(22, 7.5, tax_amt, border=1, align="R")
        pdf.cell(24, 7.5, line_total, border=1, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(5)

    def add_total_row(label: str, value: str, bold: bool = False):
        pdf.set_x(106)
        pdf.set_font("Helvetica", "B" if bold else "", 9.5)
        pdf.cell(54, 6.5, _pdf_safe(label), align="R")
        pdf.cell(36, 6.5, _pdf_safe(value), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    add_total_row("Subtotal:", _fmt_rs(order.subtotal_amount))
    if float(order.discount_amount or 0) > 0:
        add_total_row(f"Coupon ({order.coupon_code or 'Promo'}):", f"-{_fmt_rs(order.discount_amount)}")
    if float(order.taxable_amount or 0) > 0:
        add_total_row("Taxable Value:", _fmt_rs(order.taxable_amount))
    if float(order.cgst_amount or 0) > 0 or float(order.sgst_amount or 0) > 0:
        add_total_row("CGST:", _fmt_rs(order.cgst_amount))
        add_total_row("SGST:", _fmt_rs(order.sgst_amount))
    elif float(order.igst_amount or 0) > 0:
        add_total_row("IGST:", _fmt_rs(order.igst_amount))
    else:
        add_total_row("GST Total:", _fmt_rs(order.total_tax_amount or 0))
    add_total_row("Shipping:", "Free" if float(order.shipping_cost) == 0 else _fmt_rs(order.shipping_cost))
    if float(order.loyalty_discount or 0) > 0:
        add_total_row(f"Loyalty ({order.loyalty_points_used} pts):", f"-{_fmt_rs(order.loyalty_discount)}")
    if float(order.gift_card_amount or 0) > 0:
        add_total_row(f"Gift Card ({order.gift_card_code}):", f"-{_fmt_rs(order.gift_card_amount)}")
    add_total_row(f"Grand Total ({order.payment_status}):", _fmt_rs(order.total_amount), bold=True)

    pdf.ln(8)
    pdf.set_font("Helvetica", "I", 8.5)
    pdf.set_text_color(102, 96, 91)
    pdf.multi_cell(
        182,
        5,
        _pdf_safe(
            f"Thank you for shopping with VELORA! You earned {order.loyalty_points_earned or 0} reward points on this order. "
            "Where product GST rate is not admin-configured, GST defaults transparently to 0.00% without estimation."
        ),
    )

    output = BytesIO()
    pdf.output(output)
    return output.getvalue()
