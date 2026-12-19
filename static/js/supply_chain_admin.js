/**
 * Phase 10J Admin Supply Chain, Transfers, Suppliers, POs, Goods Receipts & Low-Stock Alerts Controller
 */
(function () {
  document.addEventListener("DOMContentLoaded", () => {
    const whContainer = document.getElementById("scWarehouseCards");
    if (!whContainer) return;

    const esc = (v) => (window.VeloraUI ? window.VeloraUI.escapeHtml(v) : String(v ?? ""));

    async function loadAll() {
      const [whRes, trRes, supRes, poRes, alertRes, mvRes] = await Promise.all([
        fetch("/api/admin/warehouses/summary"),
        fetch(`/api/admin/stock-transfers?status=${encodeURIComponent(document.getElementById("scTrStatusFilter").value)}`),
        fetch("/api/admin/suppliers"),
        fetch("/api/admin/purchase-orders"),
        fetch("/api/admin/inventory/low-stock-alerts"),
        fetch("/api/admin/inventory/movements?per_page=15"),
      ]);

      const whData = (await whRes.json()).warehouses || [];
      whContainer.innerHTML = whData.length
        ? whData.map((w) => `
            <div class="card-panel" style="padding:14px;">
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <strong>${esc(w.code)} &middot; ${esc(w.name)}</strong>
                <span class="pill ${w.is_active ? "pill--success" : "pill--oos"}">${w.is_active ? "Active" : "Inactive"}</span>
              </div>
              <div style="font-size:0.78rem; color:var(--muted); margin:4px 0;">${esc(w.city)} &middot; PIN ${esc(w.postal_code)}</div>
              <div style="font-size:0.82rem;">
                Physical: <strong>${w.physical_stock}</strong> &middot; Avail: <strong>${w.available_quantity}</strong><br>
                Reserved: ${w.reserved_quantity} &middot; Transit: ${w.in_transit_quantity} &middot; Quarantine: ${w.quarantined_quantity}
              </div>
            </div>
          `).join("")
        : `<div class="card-panel" style="color:var(--muted);">No warehouses configured yet. Create centres in Centres &amp; Inventory.</div>`;

      const centerOpts = whData.map((w) => `<option value="${w.id}">${esc(w.code)} — ${esc(w.name)}</option>`).join("");
      document.getElementById("scAdjCenter").innerHTML = `<option value="">Global Catalogue Stock</option>${centerOpts}`;
      document.getElementById("scTrFrom").innerHTML = centerOpts || `<option value="">No source</option>`;
      document.getElementById("scTrTo").innerHTML = centerOpts || `<option value="">No dest</option>`;
      document.getElementById("poCenterId").innerHTML = `<option value="">Global Storefront</option>${centerOpts}`;

      const sups = (await supRes.json()).suppliers || [];
      document.getElementById("poSupplierId").innerHTML = sups.length
        ? sups.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")
        : `<option value="">Add a supplier first</option>`;

      const trs = (await trRes.json()).transfers || [];
      document.getElementById("scTransfersBody").innerHTML = trs.length
        ? trs.map((t) => {
            let btns = "";
            if (t.status === "Requested") {
              btns = `<button class="btn btn--outline btn--sm js-tr-act" data-act="approve" data-id="${t.id}">Approve</button>
                      <button class="btn btn--ghost btn--sm js-tr-act" data-act="reject" data-id="${t.id}">Reject</button>`;
            } else if (t.status === "Approved") {
              btns = `<button class="btn btn--primary btn--sm js-tr-act" data-act="dispatch" data-id="${t.id}">Dispatch</button>`;
            } else if (["Dispatched", "In Transit", "Partially Received"].includes(t.status)) {
              btns = `<button class="btn btn--dark btn--sm js-tr-act" data-act="receive" data-rem="${t.in_transit_remaining}" data-id="${t.id}">Receive All (${t.in_transit_remaining})</button>`;
            } else {
              btns = `<span style="color:var(--muted); font-size:0.78rem;">&mdash;</span>`;
            }
            return `
              <tr>
                <td><strong>${esc(t.transfer_number)}</strong></td>
                <td>${esc(t.from_center_code)} &rarr; ${esc(t.to_center_code)}</td>
                <td>${esc(t.product_name)}</td>
                <td>${t.requested_quantity} / ${t.received_quantity} / ${t.damaged_quantity}</td>
                <td><span class="pill pill--new">${esc(t.status)}</span></td>
                <td style="display:flex; gap:6px; flex-wrap:wrap;">${btns}</td>
              </tr>
            `;
          }).join("")
        : `<tr><td colspan="6" style="color:var(--muted);">No stock transfers found.</td></tr>`;

      const pos = (await poRes.json()).purchase_orders || [];
      document.getElementById("scPosBody").innerHTML = pos.length
        ? pos.map((p) => {
            let act = `<span style="color:var(--muted); font-size:0.78rem;">&mdash;</span>`;
            if (p.status === "Draft" || p.status === "Submitted") {
              act = `<button class="btn btn--outline btn--sm js-po-act" data-act="approve" data-id="${p.id}">Approve</button>`;
            } else if (p.status === "Approved" || p.status === "Partially Received") {
              act = `<button class="btn btn--primary btn--sm js-po-act" data-act="receive" data-out="${p.outstanding_quantity}" data-id="${p.id}">Receive Goods (${p.outstanding_quantity})</button>`;
            }
            return `
              <tr>
                <td><strong>${esc(p.po_number)}</strong></td>
                <td>${esc(p.supplier_name)}</td>
                <td>${esc(p.product_name)} (${esc(p.fulfillment_center_name || "Global")})</td>
                <td>${p.quantity} / ${p.received_quantity} / ${p.outstanding_quantity}</td>
                <td>&#8377;${p.unit_cost.toFixed(2)} / <strong>&#8377;${p.total_cost.toFixed(2)}</strong></td>
                <td><span class="pill pill--new">${esc(p.status)}</span></td>
                <td>${act}</td>
              </tr>
            `;
          }).join("")
        : `<tr><td colspan="7" style="color:var(--muted);">No purchase orders yet.</td></tr>`;

      const alerts = await alertRes.json();
      const combinedAlerts = [...(alerts.warehouse_alerts || []), ...(alerts.global_alerts || [])].slice(0, 15);
      document.getElementById("scLowAlertsBody").innerHTML = combinedAlerts.length
        ? combinedAlerts.map((a) => `
            <tr>
              <td><span class="pill pill--new">${esc(a.fulfillment_center_code || "GLOBAL")}</span></td>
              <td>${esc(a.product_name)}</td>
              <td><strong>${a.available_stock}</strong> / ${a.reorder_threshold}</td>
              <td>+${a.suggested_reorder_qty}</td>
            </tr>
          `).join("")
        : `<tr><td colspan="4" style="color:var(--success);">All monitored SKUs above threshold.</td></tr>`;

      const mvs = (await mvRes.json()).movements || [];
      document.getElementById("scMovementsBody").innerHTML = mvs.length
        ? mvs.map((m) => `
            <tr>
              <td>${esc(m.product_name)}</td>
              <td>${esc(m.fulfillment_center_code)}</td>
              <td>${m.previous_quantity ?? "?"} &rarr; ${m.new_quantity ?? m.balance_after} (<strong>${m.change_amount >= 0 ? "+" : ""}${m.change_amount}</strong>)</td>
              <td>${esc(m.reason || m.movement_type)}</td>
            </tr>
          `).join("")
        : `<tr><td colspan="4" style="color:var(--muted);">No stock movements yet.</td></tr>`;
    }

    document.getElementById("scAdjustForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/admin/inventory/adjust", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          fulfillment_center_id: document.getElementById("scAdjCenter").value || null,
          product_id: document.getElementById("scAdjProductId").value,
          delta: document.getElementById("scAdjDelta").value,
          reason: document.getElementById("scAdjReason").value,
        }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Failed"), res.ok ? "success" : "error");
      if (res.ok) { e.target.reset(); loadAll(); }
    });

    document.getElementById("scTransferForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/admin/stock-transfers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          from_center_id: document.getElementById("scTrFrom").value,
          to_center_id: document.getElementById("scTrTo").value,
          product_id: document.getElementById("scTrProductId").value,
          quantity: document.getElementById("scTrQty").value,
          reason: document.getElementById("scTrReason").value,
        }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Failed"), res.ok ? "success" : "error");
      if (res.ok) { e.target.reset(); loadAll(); }
    });

    document.getElementById("scSupplierForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/admin/suppliers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: document.getElementById("supName").value,
          code: document.getElementById("supCode").value,
          contact_person: document.getElementById("supPerson").value,
          contact_phone: document.getElementById("supPhone").value,
          contact_email: document.getElementById("supEmail").value,
          gstin: document.getElementById("supGstin").value,
          city: document.getElementById("supCity").value,
        }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Failed"), res.ok ? "success" : "error");
      if (res.ok) { e.target.reset(); loadAll(); }
    });

    document.getElementById("scPoForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/admin/purchase-orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          supplier_id: document.getElementById("poSupplierId").value,
          fulfillment_center_id: document.getElementById("poCenterId").value || null,
          product_id: document.getElementById("poProductId").value,
          quantity: document.getElementById("poQty").value,
          unit_cost: document.getElementById("poCost").value,
          notes: document.getElementById("poNotes").value,
          submit: true,
        }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Failed"), res.ok ? "success" : "error");
      if (res.ok) { e.target.reset(); loadAll(); }
    });

    document.getElementById("scTransfersBody")?.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-tr-act");
      if (!btn) return;
      const act = btn.dataset.act;
      const id = btn.dataset.id;
      let res;
      if (act === "approve" || act === "reject") {
        res = await fetch(`/api/admin/stock-transfers/${id}/review`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ decision: act === "approve" ? "Approved" : "Rejected" }),
        });
      } else if (act === "dispatch") {
        res = await fetch(`/api/admin/stock-transfers/${id}/dispatch`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      } else if (act === "receive") {
        const qty = Number(btn.dataset.rem || 0);
        res = await fetch(`/api/admin/stock-transfers/${id}/receive`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ accepted_quantity: qty, damaged_quantity: 0 }),
        });
      }
      if (res) {
        const d = await res.json();
        window.VeloraUI.toast(res.ok ? d.message : (d.error || "Action failed"), res.ok ? "success" : "error");
        loadAll();
      }
    });

    document.getElementById("scPosBody")?.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-po-act");
      if (!btn) return;
      const act = btn.dataset.act;
      const id = btn.dataset.id;
      let res;
      if (act === "approve") {
        res = await fetch(`/api/admin/purchase-orders/${id}/status`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "Approved" }),
        });
      } else if (act === "receive") {
        const out = Number(btn.dataset.out || 0);
        res = await fetch("/api/admin/goods-receipts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ purchase_order_id: Number(id), received_quantity: out, accepted_quantity: out, damaged_quantity: 0, rejected_quantity: 0 }),
        });
      }
      if (res) {
        const d = await res.json();
        window.VeloraUI.toast(res.ok ? d.message : (d.error || "Action failed"), res.ok ? "success" : "error");
        loadAll();
      }
    });

    document.getElementById("scTrStatusFilter")?.addEventListener("change", loadAll);
    loadAll();
  });
})();
