/**
 * Phase 10I Business Intelligence & Analytics Dashboard Controller
 */
(function () {
  document.addEventListener("DOMContentLoaded", () => {
    const root = document.getElementById("biAnalyticsSection");
    if (!root) return;

    const esc = (v) => (window.VeloraUI ? window.VeloraUI.escapeHtml(v) : String(v ?? ""));
    const fmtMoney = (v) => {
      if (window.VeloraCurrency) return window.VeloraCurrency.format(v);
      const num = Math.round((Number(v) || 0) * 100) / 100;
      const cents = Math.abs(num - Math.round(num)) > 0.001;
      return `\u20B9${num.toLocaleString("en-IN", { minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0 })}`;
    };

    const presetSel = document.getElementById("biPresetSelect");
    const dateFromEl = document.getElementById("biDateFrom");
    const dateToEl = document.getElementById("biDateTo");
    const applyBtn = document.getElementById("biApplyBtn");
    const errEl = document.getElementById("biErrorBanner");
    const invFilterEl = document.getElementById("biInvFilter");

    let invPage = 1;
    let custPage = 1;

    function buildQuery() {
      const q = new URLSearchParams();
      const p = presetSel.value || "all";
      q.set("preset", p);
      if (p === "custom") {
        if (dateFromEl.value) q.set("date_from", dateFromEl.value);
        if (dateToEl.value) q.set("date_to", dateToEl.value);
      }
      return q;
    }

    function renderLineSvg(container, items, valueKey, labelText, strokeColor) {
      if (!container) return;
      if (!items || !items.length) {
        container.innerHTML = `<div style="padding:28px 12px; text-align:center; color:var(--muted); font-size:0.86rem;">No ${esc(labelText)} data available for selected range.</div>`;
        return;
      }
      const w = 440;
      const h = 130;
      const padX = 24;
      const padY = 18;
      const vals = items.map((d) => Number(d[valueKey] || 0));
      const maxV = Math.max(1, ...vals);
      const stepX = items.length > 1 ? (w - padX * 2) / (items.length - 1) : 0;
      const pts = items.map((d, i) => {
        const x = items.length === 1 ? w / 2 : padX + i * stepX;
        const y = h - padY - ((Number(d[valueKey] || 0) / maxV) * (h - padY * 2));
        return { x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10, label: d.label, val: Number(d[valueKey] || 0) };
      });
      const poly = pts.map((p) => `${p.x},${p.y}`).join(" ");
      const dots = pts
        .map(
          (p) =>
            `<circle cx="${p.x}" cy="${p.y}" r="4" fill="${strokeColor}"><title>${esc(p.label)}: ${esc(valueKey.includes("sales") || valueKey.includes("amount") ? fmtMoney(p.val) : p.val)}</title></circle>`
        )
        .join("");
      const firstLbl = esc(pts[0].label);
      const lastLbl = esc(pts[pts.length - 1].label);
      container.innerHTML = `
        <svg viewBox="0 0 ${w} ${h}" style="width:100%; height:136px; display:block;" role="img" aria-label="${esc(labelText)} trend">
          <line x1="${padX}" y1="${h - padY}" x2="${w - padX}" y2="${h - padY}" stroke="#E5DDD3" stroke-width="1"/>
          ${pts.length > 1 ? `<polyline fill="none" stroke="${strokeColor}" stroke-width="2.5" points="${poly}"/>` : ""}
          ${dots}
          <text x="${padX}" y="${h - 2}" font-size="10" fill="#737780">${firstLbl}</text>
          ${pts.length > 1 ? `<text x="${w - padX}" y="${h - 2}" font-size="10" text-anchor="end" fill="#737780">${lastLbl}</text>` : ""}
        </svg>
      `;
    }

    function renderBarList(container, items, nameKey, valKey, money = true, emptyMsg = "No data available.") {
      if (!container) return;
      if (!items || !items.length) {
        container.innerHTML = `<div style="padding:18px 8px; color:var(--muted); font-size:0.85rem;">${esc(emptyMsg)}</div>`;
        return;
      }
      const maxVal = Math.max(1, ...items.map((x) => Number(x[valKey] || 0)));
      container.innerHTML = items
        .map((x) => {
          const val = Number(x[valKey] || 0);
          const pct = val > 0 ? Math.max(4, Math.round((val / maxVal) * 100)) : 0;
          return `
            <div style="margin-bottom:8px;">
              <div style="display:flex; justify-content:space-between; font-size:0.8rem; margin-bottom:2px;">
                <span style="font-weight:600; color:var(--charcoal);">${esc(x[nameKey])}</span>
                <span style="font-weight:700;">${esc(money ? fmtMoney(val) : val)}</span>
              </div>
              <div style="height:7px; background:var(--cream); border-radius:999px; overflow:hidden;">
                <div style="width:${pct}%; height:100%; background:var(--coral); border-radius:999px;"></div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    async function loadOverview() {
      errEl.style.display = "none";
      errEl.textContent = "";
      const q = buildQuery();
      const res = await fetch(`/api/admin/analytics/overview?${q.toString()}`);
      const data = await res.json();
      if (!res.ok) {
        errEl.textContent = data.error || "Failed to load analytics.";
        errEl.style.display = "block";
        return;
      }

      const ov = data.overview;
      const cmp = data.comparison || {};
      const deltaTag = cmp.has_baseline && cmp.net_sales_delta_pct !== null
        ? `(${cmp.net_sales_delta_pct >= 0 ? "+" : ""}${cmp.net_sales_delta_pct}% vs prior period)`
        : "(No prior baseline in window)";

      document.getElementById("biFinanceCards").innerHTML = [
        ["Gross Sales", fmtMoney(ov.gross_sales), `${ov.active_orders} active orders (${ov.cancelled_orders} cancelled)`],
        ["Discounts", fmtMoney(ov.discounts), `Coupons ${fmtMoney(ov.coupon_discount)} · Loyalty ${fmtMoney(ov.loyalty_discount)}`],
        ["Net Sales", fmtMoney(ov.net_sales), `AOV ${fmtMoney(ov.average_order_value)} ${deltaTag}`],
        ["Tax Collected (GST)", fmtMoney(ov.tax_collected), `CGST ${fmtMoney(ov.cgst_total)} · SGST ${fmtMoney(ov.sgst_total)} · IGST ${fmtMoney(ov.igst_total)}`],
        ["Delivery Charges", fmtMoney(ov.delivery_charges), `Billed Total ${fmtMoney(ov.order_payable_total)}`],
        ["Captured Payments", fmtMoney(ov.captured_payments), `Refunds (${ov.refund_count}): ${fmtMoney(ov.refund_amounts)}`],
        ["Net Collected Revenue", fmtMoney(ov.net_collected_revenue), "Captured payments minus processed refunds"],
      ]
        .map(
          ([t, v, s]) => `
        <div class="card-panel" style="padding:14px;">
          <div style="font-size:0.74rem; font-weight:800; text-transform:uppercase; color:var(--muted);">${esc(t)}</div>
          <div style="font-family:Manrope,sans-serif; font-size:1.35rem; font-weight:800; color:var(--charcoal); margin:4px 0;">${esc(v)}</div>
          <div style="font-size:0.75rem; color:var(--muted);">${esc(s)}</div>
        </div>
      `
        )
        .join("");

      const cad = data.sales_cadence || {};
      document.getElementById("biCadenceBanner").textContent =
        `IST Cadence — Today: ${fmtMoney(cad.today?.net_sales)} (${cad.today?.orders || 0} orders) · Last 7d: ${fmtMoney(cad.last_7_days?.net_sales)} · This Month: ${fmtMoney(cad.this_month?.net_sales)} · This Year: ${fmtMoney(cad.this_year?.net_sales)} · Timezone: ${data.date_filter?.timezone || "IST"}`;

      renderLineSvg(document.getElementById("biSalesTrendChart"), data.sales_trend, "net_sales", "sales", "#FF7657");
      renderLineSvg(document.getElementById("biRefundTrendChart"), data.refund_trend, "refund_amount", "refund", "#D93025");
      renderLineSvg(document.getElementById("biCustomerGrowthChart"), data.customer_analytics?.growth_trend, "new_customers", "customer growth", "#16865C");

      renderBarList(document.getElementById("biCategoryChart"), data.product_analytics?.category_sales, "category", "revenue", true, "No category sales yet.");
      renderBarList(document.getElementById("biOrderStatusChart"), data.order_analytics?.status_distribution, "status", "count", false, "No orders in range.");
      renderBarList(document.getElementById("biPaymentStatusChart"), data.payment_refund_analytics?.payment_status_distribution, "status", "count", false, "No payment transactions in range.");

      // Delivery & Return Summary
      const del = data.delivery_analytics || {};
      const oa = data.order_analytics || {};
      const ca = data.customer_analytics || {};
      const inv = data.product_analytics?.inventory || {};
      document.getElementById("biOpsSummary").innerHTML = `
        <div class="card-panel" style="padding:14px;">
          <div style="font-size:0.78rem; font-weight:800; color:var(--muted);">CUSTOMER INSIGHTS</div>
          <div style="margin-top:6px; font-size:0.86rem;">
            Registered: <strong>${ca.total_registered}</strong> &middot; New in range: <strong>${ca.new_customers}</strong><br>
            Repeat Buyers (&ge;2 orders): <strong>${ca.repeat_customers}</strong> &middot; Avg Freq: <strong>${ca.avg_order_frequency}</strong>
          </div>
        </div>
        <div class="card-panel" style="padding:14px;">
          <div style="font-size:0.78rem; font-weight:800; color:var(--muted);">DELIVERY &amp; RETURNS</div>
          <div style="margin-top:6px; font-size:0.86rem;">
            Completion Rate: <strong>${del.completion_rate_pct !== null && del.completion_rate_pct !== undefined ? del.completion_rate_pct + "%" : "No dispatches"}</strong> &middot; Failed Attempts: <strong>${del.failed_attempts || 0}</strong><br>
            Avg Delivery Time: <strong>${del.avg_delivery_hours !== null && del.avg_delivery_hours !== undefined ? del.avg_delivery_hours + " hrs" : "Insufficient timestamps"}</strong> &middot; Returns: <strong>${oa.return_requests || 0}</strong> (${oa.completed_returns || 0} refunded)
          </div>
        </div>
        <div class="card-panel" style="padding:14px;">
          <div style="font-size:0.78rem; font-weight:800; color:var(--muted);">INVENTORY HEALTH (${inv.total_products || 0} SKUs)</div>
          <div style="margin-top:6px; font-size:0.86rem;">
            Healthy (&gt;5): <strong>${inv.healthy_stock_count || 0}</strong> &middot; Low (1&ndash;5): <strong>${inv.low_stock_count || 0}</strong> &middot; Out of Stock: <strong>${inv.out_of_stock_count || 0}</strong><br>
            Reserved: <strong>${inv.total_reserved_units || 0}</strong> &middot; Damaged Quarantine: <strong>${inv.total_quarantined_units || 0}</strong>
          </div>
        </div>
      `;

      // Best & Lowest Selling
      const best = data.product_analytics?.best_selling || [];
      document.getElementById("biBestSellingBody").innerHTML = best.length
        ? best.map((b) => `<tr><td><strong>${esc(b.name)}</strong><div style="font-size:0.74rem; color:var(--muted);">${esc(b.category)} &middot; ${esc(b.brand)}</div></td><td>${b.units_sold}</td><td>${fmtMoney(b.gross_revenue)}</td></tr>`).join("")
        : `<tr><td colspan="3" style="color:var(--muted);">No product sales yet.</td></tr>`;

      const lowest = data.product_analytics?.lowest_selling || [];
      document.getElementById("biLowestSellingBody").innerHTML = lowest.length
        ? lowest.map((l) => `<tr><td><strong>${esc(l.name)}</strong><div style="font-size:0.74rem; color:var(--muted);">${esc(l.category)}</div></td><td>${l.units_sold}</td><td>${l.stock}</td></tr>`).join("")
        : `<tr><td colspan="3" style="color:var(--muted);">No products found.</td></tr>`;

      // Sync export links cleanly
      document.querySelectorAll(".js-bi-export-btn").forEach((a) => {
        const eq = buildQuery();
        eq.set("type", a.dataset.type);
        a.href = `/api/admin/analytics/export?${eq.toString()}`;
      });
    }

    async function loadInventoryPage() {
      const f = invFilterEl ? invFilterEl.value : "all";
      const res = await fetch(`/api/admin/analytics/inventory?filter=${encodeURIComponent(f)}&page=${invPage}&per_page=10`);
      const data = await res.json();
      if (!res.ok) return;
      const body = document.getElementById("biInventoryBody");
      const items = data.items || [];
      body.innerHTML = items.length
        ? items
            .map(
              (p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.category)}</td><td>${p.stock}</td><td>${p.reserved_stock}</td><td>${p.damaged_quarantine_stock}</td></tr>`
            )
            .join("")
        : `<tr><td colspan="5" style="color:var(--muted);">No matching inventory rows.</td></tr>`;
      document.getElementById("biInvPageLbl").textContent = `Page ${data.page} of ${data.total_pages} (${data.total} items)`;
      document.getElementById("biInvPrev").disabled = data.page <= 1;
      document.getElementById("biInvNext").disabled = data.page >= data.total_pages;
    }

    async function loadCustomerPage() {
      const res = await fetch(`/api/admin/analytics/customers?page=${custPage}&per_page=10`);
      const data = await res.json();
      if (!res.ok) return;
      const body = document.getElementById("biCustomersBody");
      const rows = data.customers || [];
      body.innerHTML = rows.length
        ? rows
            .map(
              (c) => `<tr><td><strong>${esc(c.name)}</strong><div style="font-size:0.74rem; color:var(--muted);">${esc(c.email_masked)}</div></td><td>${c.order_count}</td><td>${fmtMoney(c.total_spend)}</td></tr>`
            )
            .join("")
        : `<tr><td colspan="3" style="color:var(--muted);">No customers found.</td></tr>`;
      document.getElementById("biCustPageLbl").textContent = `Page ${data.page} of ${data.total_pages} (${data.total} customers)`;
      document.getElementById("biCustPrev").disabled = data.page <= 1;
      document.getElementById("biCustNext").disabled = data.page >= data.total_pages;
    }

    presetSel.addEventListener("change", () => {
      const isCustom = presetSel.value === "custom";
      document.getElementById("biCustomDatesWrap").style.display = isCustom ? "flex" : "none";
      if (!isCustom) loadOverview();
    });
    applyBtn?.addEventListener("click", loadOverview);
    invFilterEl?.addEventListener("change", () => { invPage = 1; loadInventoryPage(); });
    document.getElementById("biInvPrev")?.addEventListener("click", () => { if (invPage > 1) { invPage -= 1; loadInventoryPage(); } });
    document.getElementById("biInvNext")?.addEventListener("click", () => { invPage += 1; loadInventoryPage(); });
    document.getElementById("biCustPrev")?.addEventListener("click", () => { if (custPage > 1) { custPage -= 1; loadCustomerPage(); } });
    document.getElementById("biCustNext")?.addEventListener("click", () => { custPage += 1; loadCustomerPage(); });

    loadOverview();
    loadInventoryPage();
    loadCustomerPage();
  });
})();
