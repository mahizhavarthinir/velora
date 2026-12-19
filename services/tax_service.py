"""Phase 10F Server-side Decimal GST Engine (CGST/SGST/IGST, inclusive & exclusive pricing)."""
from decimal import Decimal, ROUND_HALF_UP
from models.operations import StoreTaxSetting

HUNDRED = Decimal("100")
TWO = Decimal("2")
ZERO = Decimal("0.00")

# Standard India PIN 2-digit zone prefixes for state inference only when shipping_state is omitted
PIN_PREFIX_STATE_MAP = {
    "11": "Delhi",
    "12": "Haryana",
    "13": "Haryana",
    "14": "Punjab",
    "15": "Punjab",
    "16": "Punjab",
    "17": "Himachal Pradesh",
    "18": "Jammu and Kashmir",
    "19": "Jammu and Kashmir",
    "20": "Uttar Pradesh",
    "21": "Uttar Pradesh",
    "22": "Uttar Pradesh",
    "23": "Uttar Pradesh",
    "24": "Uttar Pradesh",
    "25": "Uttar Pradesh",
    "26": "Uttar Pradesh",
    "27": "Uttar Pradesh",
    "28": "Uttar Pradesh",
    "30": "Rajasthan",
    "31": "Rajasthan",
    "32": "Rajasthan",
    "33": "Rajasthan",
    "34": "Rajasthan",
    "36": "Gujarat",
    "37": "Gujarat",
    "38": "Gujarat",
    "39": "Gujarat",
    "40": "Maharashtra",
    "41": "Maharashtra",
    "42": "Maharashtra",
    "43": "Maharashtra",
    "44": "Maharashtra",
    "45": "Madhya Pradesh",
    "46": "Madhya Pradesh",
    "47": "Madhya Pradesh",
    "48": "Madhya Pradesh",
    "49": "Chhattisgarh",
    "50": "Telangana",
    "51": "Andhra Pradesh",
    "52": "Andhra Pradesh",
    "53": "Andhra Pradesh",
    "56": "Karnataka",
    "57": "Karnataka",
    "58": "Karnataka",
    "59": "Karnataka",
    "60": "Tamil Nadu",
    "61": "Tamil Nadu",
    "62": "Tamil Nadu",
    "63": "Tamil Nadu",
    "64": "Tamil Nadu",
    "67": "Kerala",
    "68": "Kerala",
    "69": "Kerala",
    "70": "West Bengal",
    "71": "West Bengal",
    "72": "West Bengal",
    "73": "West Bengal",
    "74": "West Bengal",
    "75": "Odisha",
    "76": "Odisha",
    "77": "Odisha",
    "78": "Assam",
    "80": "Bihar",
    "81": "Bihar",
    "82": "Jharkhand",
    "83": "Jharkhand",
}


def q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def get_store_tax_settings() -> StoreTaxSetting:
    row = StoreTaxSetting.query.order_by(StoreTaxSetting.id.asc()).first()
    if row:
        return row
    return StoreTaxSetting(
        seller_state="Karnataka",
        seller_gstin="",
        default_gst_rate=ZERO,
        prices_tax_inclusive=True,
        reservation_ttl_minutes=15,
    )


def resolve_customer_state(explicit_state: str | None, postal_code: str | None) -> str:
    clean = (explicit_state or "").strip()
    if clean:
        return clean[:80]
    digits = "".join(ch for ch in (postal_code or "") if ch.isdigit())
    if len(digits) >= 2:
        return PIN_PREFIX_STATE_MAP.get(digits[:2], "")
    return ""


def calculate_order_taxes(
    *,
    line_specs: list[tuple],
    subtotal: Decimal,
    discount_amount: Decimal,
    shipping_cost: Decimal,
    seller_state: str,
    customer_state: str,
    settings: StoreTaxSetting | None = None,
) -> dict:
    """Compute Decimal CGST/SGST/IGST per order line and order totals without guessing unconfigured rates."""
    cfg = settings or get_store_tax_settings()
    s_state = (seller_state or cfg.seller_state or "Karnataka").strip()
    c_state = (customer_state or "").strip()
    is_intra = bool(s_state and c_state and s_state.lower() == c_state.lower())

    line_grosses = [
        (Decimal(str(entry[2])) * int(entry[1])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        for entry in line_specs
    ]
    total_gross = sum(line_grosses, ZERO)
    discount_remaining = min(total_gross, max(ZERO, discount_amount))

    item_taxes = []
    total_taxable = ZERO
    total_cgst = ZERO
    total_sgst = ZERO
    total_igst = ZERO
    total_tax = ZERO
    exclusive_tax_added = ZERO
    unverified_count = 0

    for idx, entry in enumerate(line_specs):
        product = entry[0]
        gross = line_grosses[idx]

        if total_gross > ZERO and discount_remaining > ZERO:
            if idx == len(line_specs) - 1:
                line_disc = discount_remaining
            else:
                line_disc = q2((discount_amount * gross) / total_gross)
                line_disc = min(line_disc, discount_remaining)
                discount_remaining -= line_disc
        else:
            line_disc = ZERO

        net_line = max(ZERO, gross - line_disc)

        if product.gst_rate is not None:
            rate = Decimal(f"{float(product.gst_rate):.2f}")
            inclusive = bool(product.tax_inclusive)
            tax_source = "product_configured"
        elif Decimal(f"{float(cfg.default_gst_rate or 0):.2f}") > ZERO:
            rate = Decimal(f"{float(cfg.default_gst_rate):.2f}")
            inclusive = bool(cfg.prices_tax_inclusive)
            tax_source = "store_default"
        else:
            rate = ZERO
            inclusive = True
            tax_source = "unverified"
            unverified_count += 1

        if rate <= ZERO or net_line <= ZERO:
            taxable_val = net_line
            tax_amt = ZERO
            cgst = ZERO
            sgst = ZERO
            igst = ZERO
        elif inclusive:
            taxable_val = q2((net_line * HUNDRED) / (HUNDRED + rate))
            tax_amt = q2(net_line - taxable_val)
            if is_intra:
                cgst = q2(tax_amt / TWO)
                sgst = q2(tax_amt - cgst)
                igst = ZERO
            else:
                cgst = ZERO
                sgst = ZERO
                igst = tax_amt
        else:
            taxable_val = net_line
            tax_amt = q2((taxable_val * rate) / HUNDRED)
            exclusive_tax_added += tax_amt
            if is_intra:
                cgst = q2(tax_amt / TWO)
                sgst = q2(tax_amt - cgst)
                igst = ZERO
            else:
                cgst = ZERO
                sgst = ZERO
                igst = tax_amt

        total_taxable += taxable_val
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst
        total_tax += tax_amt

        item_taxes.append(
            {
                "product_id": product.id,
                "hsn_code": (product.hsn_code or "")[:20],
                "gst_rate": rate,
                "tax_inclusive": inclusive,
                "tax_source": tax_source,
                "taxable_value": taxable_val,
                "cgst_amount": cgst,
                "sgst_amount": sgst,
                "igst_amount": igst,
                "tax_amount": tax_amt,
            }
        )

    return {
        "seller_state": s_state,
        "shipping_state": c_state,
        "is_intra_state": is_intra,
        "taxable_amount": q2(total_taxable),
        "cgst_amount": q2(total_cgst),
        "sgst_amount": q2(total_sgst),
        "igst_amount": q2(total_igst),
        "total_tax_amount": q2(total_tax),
        "exclusive_tax_added": q2(exclusive_tax_added),
        "unverified_tax_items": unverified_count,
        "item_taxes": item_taxes,
    }


def get_gst_readiness_report() -> dict:
    """Inspect real catalog GST configuration completeness without inventing tax classifications."""
    from models.product import Product

    cfg = get_store_tax_settings()
    total_products = Product.query.count()
    configured_rate = Product.query.filter(Product.gst_rate.isnot(None)).count()
    configured_hsn = Product.query.filter(
        Product.hsn_code.isnot(None), Product.hsn_code != ""
    ).count()
    unverified_products = max(0, total_products - configured_rate) if float(cfg.default_gst_rate or 0) <= 0 else 0
    return {
        "seller_state": cfg.seller_state or "Karnataka",
        "seller_gstin_configured": bool((cfg.seller_gstin or "").strip()),
        "default_gst_rate": float(cfg.default_gst_rate or 0),
        "total_products": total_products,
        "products_with_explicit_gst_rate": configured_rate,
        "products_with_hsn_code": configured_hsn,
        "unverified_tax_products_count": unverified_products,
        "unverified_gst_present": unverified_products > 0 or not bool((cfg.seller_gstin or "").strip()),
        "compliance_note": (
            "Products without explicit GST/HSN configuration default to 0.00% unverified (NOT certified tax-exempt)."
            if unverified_products > 0
            else "All catalog products have configured GST classifications."
        ),
    }
