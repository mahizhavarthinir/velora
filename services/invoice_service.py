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
    """Generate a clean branded VELORA PDF invoice for an order."""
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
        "Discover More. Shop Better.  |  concierge@velora.com",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    # Order & Shipping metadata
    pdf.set_text_color(41, 41, 41)
    pdf.set_y(44)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(95, 7, "Billed & Shipped To:", new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(87, 7, "Order Summary:", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 10)
    created_str = order.created_at.strftime("%Y-%m-%d %H:%M UTC") if order.created_at else ""
    pdf.cell(95, 6, _pdf_safe(order.customer_name), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(87, 6, _pdf_safe(f"Order Date: {created_str}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.cell(95, 6, _pdf_safe(order.customer_email), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(87, 6, _pdf_safe(f"Status: {order.status} ({order.payment_status})"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.cell(95, 6, _pdf_safe(order.customer_phone), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(
        87,
        6,
        _pdf_safe(f"Delivery: {order.delivery_date or 'Standard'} ({order.delivery_slot or 'Daytime'})"),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    pdf.multi_cell(182, 6, _pdf_safe(f"Address: {order.shipping_address}"))
    pdf.ln(6)

    # Table Header
    pdf.set_fill_color(255, 225, 210)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(92, 9, "Product", border=1, fill=True)
    pdf.cell(30, 9, "Variant", border=1, fill=True)
    pdf.cell(18, 9, "Qty", border=1, align="C", fill=True)
    pdf.cell(20, 9, "Unit", border=1, align="R", fill=True)
    pdf.cell(22, 9, "Total", border=1, align="R", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Items
    pdf.set_font("Helvetica", "", 9.5)
    for item in order.items:
        name = _pdf_safe(item.product_name[:44])
        variant = _pdf_safe((item.selected_variant or "Standard")[:15])
        unit = _fmt_rs(item.price)
        line_total = _fmt_rs(float(item.price) * item.quantity)
        pdf.cell(92, 8, name, border=1)
        pdf.cell(30, 8, variant, border=1)
        pdf.cell(18, 8, str(item.quantity), border=1, align="C")
        pdf.cell(20, 8, unit, border=1, align="R")
        pdf.cell(22, 8, line_total, border=1, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(6)

    def add_total_row(label: str, value: str, bold: bool = False):
        pdf.set_x(118)
        pdf.set_font("Helvetica", "B" if bold else "", 10)
        pdf.cell(46, 7, _pdf_safe(label), align="R")
        pdf.cell(32, 7, _pdf_safe(value), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    add_total_row("Subtotal:", _fmt_rs(order.subtotal_amount))
    add_total_row(
        "Shipping:",
        "Free" if float(order.shipping_cost) == 0 else _fmt_rs(order.shipping_cost),
    )
    if float(order.discount_amount or 0) > 0:
        add_total_row(
            f"Coupon ({order.coupon_code or 'Promo'}):",
            f"-{_fmt_rs(order.discount_amount)}",
        )
    if float(order.loyalty_discount or 0) > 0:
        add_total_row(
            f"Loyalty ({order.loyalty_points_used} pts):",
            f"-{_fmt_rs(order.loyalty_discount)}",
        )
    if float(order.gift_card_amount or 0) > 0:
        add_total_row(
            f"Gift Card ({order.gift_card_code}):",
            f"-{_fmt_rs(order.gift_card_amount)}",
        )
    add_total_row("Total Paid (Demo):", _fmt_rs(order.total_amount), bold=True)

    pdf.ln(10)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(102, 96, 91)
    pdf.multi_cell(
        182,
        5,
        _pdf_safe(
            f"Thank you for shopping with VELORA! You earned {order.loyalty_points_earned or 0} reward points on this order. "
            "Note: This is a demonstration invoice generated by the VELORA Commerce platform."
        ),
    )

    output = BytesIO()
    pdf.output(output)
    return output.getvalue()
