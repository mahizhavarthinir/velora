(() => {
  const esc = (s) => (window.VeloraUI ? window.VeloraUI.escapeHtml(s) : String(s ?? ""));
  const toast = (msg, kind = "success") => window.VeloraUI && window.VeloraUI.toast(msg, kind);
  const tab = document.body.dataset.adminTab || "";

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  // ---------------- DELIVERY ZONES TAB ----------------
  if (tab === "delivery_zones") {
    const form = document.getElementById("deliveryZoneForm");
    const tbody = document.getElementById("deliveryZonesBody");
    const centerSel = document.getElementById("dzCenterId");
    let zonesCache = [];

    async function loadZones() {
      const { ok, data } = await apiJson("/api/admin/delivery-zones");
      if (!ok) return;
      zonesCache = data.zones || [];
      const centers = data.centers || [];
      centerSel.innerHTML = `<option value="">Unassigned</option>` +
        centers.map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.code)})${c.is_active ? "" : " [Inactive]"}</option>`).join("");

      document.getElementById("zoneStatTotal").textContent = zonesCache.length;
      document.getElementById("zoneStatActive").textContent = zonesCache.filter((z) => z.is_active).length;
      document.getElementById("zoneStatQuick").textContent = zonesCache.filter((z) => z.is_quick_eligible && z.is_active).length;

      if (!zonesCache.length) {
        tbody.innerHTML = `<tr><td colspan="7" style="color:var(--muted);">No operational delivery zones configured yet.</td></tr>`;
        return;
      }

      tbody.innerHTML = zonesCache.map((z) => `
        <tr>
          <td><strong>${esc(z.pincode)}</strong></td>
          <td>${esc(z.zone_name)}<div style="font-size:0.78rem; color:var(--muted);">${esc(z.city)}</div></td>
          <td>${esc(z.fulfillment_center_name || "Unlinked")}${z.fulfillment_center_id && !z.fulfillment_center_active ? ' <span class="pill pill--oos">Centre Inactive</span>' : ""}</td>
          <td>&#8377;${Number(z.delivery_fee || 0).toFixed(0)} / Min &#8377;${Number(z.min_order_amount || 0).toFixed(0)}</td>
          <td>${z.estimated_minutes ? `${z.estimated_minutes} mins` : `${z.estimated_days} day(s)`}</td>
          <td>
            <span class="status-badge ${z.is_active ? "status-badge--Delivered" : "status-badge--Cancelled"}">${z.is_active ? "Active" : "Inactive"}</span>
            ${z.is_quick_eligible ? '<span class="pill pill--flash">Quick</span>' : ""}
          </td>
          <td style="display:flex; gap:6px; flex-wrap:wrap;">
            <button type="button" class="btn btn--outline btn--sm js-edit-zone" data-id="${z.id}">Edit</button>
            <button type="button" class="btn btn--outline btn--sm js-toggle-zone" data-id="${z.id}" data-active="${z.is_active ? "1" : "0"}">${z.is_active ? "Deactivate" : "Activate"}</button>
            <button type="button" class="btn btn--danger btn--sm js-del-zone" data-id="${z.id}">Delete</button>
          </td>
        </tr>
      `).join("");
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = document.getElementById("dzId").value;
      const payload = {
        pincode: document.getElementById("dzPincode").value.trim(),
        city: document.getElementById("dzCity").value.trim(),
        zone_name: document.getElementById("dzZoneName").value.trim(),
        fulfillment_center_id: centerSel.value || null,
        delivery_fee: document.getElementById("dzFee").value,
        min_order_amount: document.getElementById("dzMinOrder").value,
        free_delivery_threshold: document.getElementById("dzFreeThresh").value || null,
        estimated_minutes: document.getElementById("dzEstMins").value || null,
        estimated_days: document.getElementById("dzEstDays").value || 2,
        serviceability_notes: document.getElementById("dzNotes").value.trim(),
        is_quick_eligible: document.getElementById("dzQuickEligible").checked,
        is_active: document.getElementById("dzIsActive").checked,
      };
      const url = id ? `/api/admin/delivery-zones/${id}` : "/api/admin/delivery-zones";
      const method = id ? "PUT" : "POST";
      const { ok, data } = await apiJson(url, { method, body: JSON.stringify(payload) });
      toast(ok ? data.message : (data.error || "Failed to save zone."), ok ? "success" : "error");
      if (ok) {
        form.reset();
        document.getElementById("dzId").value = "";
        document.getElementById("dzIsActive").checked = true;
        loadZones();
      }
    });

    document.getElementById("dzResetBtn").addEventListener("click", () => {
      form.reset();
      document.getElementById("dzId").value = "";
      document.getElementById("dzIsActive").checked = true;
    });

    tbody.addEventListener("click", async (e) => {
      const editBtn = e.target.closest(".js-edit-zone");
      if (editBtn) {
        const z = zonesCache.find((x) => x.id === Number(editBtn.dataset.id));
        if (!z) return;
        document.getElementById("dzId").value = z.id;
        document.getElementById("dzPincode").value = z.pincode;
        document.getElementById("dzCity").value = z.city;
        document.getElementById("dzZoneName").value = z.zone_name;
        centerSel.value = z.fulfillment_center_id || "";
        document.getElementById("dzFee").value = z.delivery_fee;
        document.getElementById("dzMinOrder").value = z.min_order_amount;
        document.getElementById("dzFreeThresh").value = z.free_delivery_threshold ?? "";
        document.getElementById("dzEstMins").value = z.estimated_minutes ?? "";
        document.getElementById("dzEstDays").value = z.estimated_days;
        document.getElementById("dzNotes").value = z.serviceability_notes || "";
        document.getElementById("dzQuickEligible").checked = !!z.is_quick_eligible;
        document.getElementById("dzIsActive").checked = !!z.is_active;
        return;
      }
      const toggleBtn = e.target.closest(".js-toggle-zone");
      if (toggleBtn) {
        const active = toggleBtn.dataset.active !== "1";
        const { ok, data } = await apiJson(`/api/admin/delivery-zones/${toggleBtn.dataset.id}`, {
          method: "PUT",
          body: JSON.stringify({ is_active: active }),
        });
        toast(ok ? data.message : (data.error || "Update failed."), ok ? "success" : "error");
        if (ok) loadZones();
        return;
      }
      const delBtn = e.target.closest(".js-del-zone");
      if (delBtn) {
        const { ok, data } = await apiJson(`/api/admin/delivery-zones/${delBtn.dataset.id}`, { method: "DELETE" });
        toast(ok ? data.message : (data.error || "Delete failed."), ok ? "success" : "error");
        if (ok) loadZones();
      }
    });

    loadZones();
  }

  // ---------------- FULFILMENT & INVENTORY TAB ----------------
  if (tab === "fulfillment") {
    const centerForm = document.getElementById("fulfillmentCenterForm");
    const centersBody = document.getElementById("centersTableBody");
    const invBody = document.getElementById("centerInventoryBody");
    const movBody = document.getElementById("stockMovementsBody");
    const adjCenterSel = document.getElementById("adjCenterId");
    const trFromSel = document.getElementById("trFromCenterId");
    const trToSel = document.getElementById("trToCenterId");
    const invFilterSel = document.getElementById("invCenterFilter");
    const lowOnlyEl = document.getElementById("invLowOnlyFilter");
    let centersCache = [];

    async function loadAllFulfillment() {
      const [cRes, iRes, mRes] = await Promise.all([
        apiJson("/api/admin/fulfillment-centers"),
        apiJson(`/api/admin/center-inventory?center_id=${encodeURIComponent(invFilterSel.value || "")}&low_stock=${lowOnlyEl.checked ? "1" : "0"}`),
        apiJson("/api/admin/stock-movements"),
      ]);

      if (cRes.ok) {
        centersCache = cRes.data.centers || [];
        const optHtml = centersCache.map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.code)})</option>`).join("");
        adjCenterSel.innerHTML = optHtml;
        trFromSel.innerHTML = optHtml;
        trToSel.innerHTML = optHtml;
        const prevFilter = invFilterSel.value;
        invFilterSel.innerHTML = `<option value="">All Centres</option>` + optHtml;
        invFilterSel.value = prevFilter;

        centersBody.innerHTML = centersCache.length
          ? centersCache.map((c) => `
            <tr>
              <td><strong>${esc(c.code)}</strong></td>
              <td>${esc(c.name)}<div style="font-size:0.78rem; color:var(--muted);">${esc(c.city)} ${esc(c.state)}</div></td>
              <td>${esc(c.postal_code)}<div style="font-size:0.78rem; color:var(--muted);">${esc(c.operating_hours)}</div></td>
              <td>${esc(c.contact_phone || "—")}</td>
              <td>
                <span class="status-badge ${c.is_active ? "status-badge--Delivered" : "status-badge--Cancelled"}">${c.is_active ? "Active" : "Inactive"}</span>
                ${c.supports_quick_commerce ? '<span class="pill pill--flash">Quick</span>' : ""}
              </td>
              <td>
                <button type="button" class="btn btn--outline btn--sm js-edit-center" data-id="${c.id}">Edit</button>
                <button type="button" class="btn btn--outline btn--sm js-toggle-center" data-id="${c.id}" data-active="${c.is_active ? "1" : "0"}">${c.is_active ? "Deactivate" : "Activate"}</button>
              </td>
            </tr>`).join("")
          : `<tr><td colspan="6" style="color:var(--muted);">No fulfilment centres configured yet.</td></tr>`;
      }

      if (iRes.ok) {
        const rows = iRes.data.inventory || [];
        invBody.innerHTML = rows.length
          ? rows.map((r) => `
            <tr>
              <td>${esc(r.fulfillment_center_name)}</td>
              <td><strong>${esc(r.product_name)}</strong> <span style="color:var(--muted); font-size:0.78rem;">#${r.product_id}</span></td>
              <td>${r.stock_quantity}</td>
              <td>${r.reserved_quantity}</td>
              <td>${r.allocated_quantity}</td>
              <td><strong>${r.available_quantity}</strong></td>
              <td>${r.is_low_stock ? `<span class="pill pill--oos">Low Stock (&le;${r.reorder_level})</span>` : `<span class="pill pill--flash">Healthy</span>`}</td>
            </tr>`).join("")
          : `<tr><td colspan="7" style="color:var(--muted);">No centre inventory records found.</td></tr>`;
      }

      if (mRes.ok) {
        const movs = mRes.data.movements || [];
        movBody.innerHTML = movs.length
          ? movs.slice(0, 40).map((m) => `
            <tr>
              <td style="font-size:0.78rem;">${esc((m.created_at || "").slice(0, 19).replace("T", " "))}</td>
              <td>${esc(m.fulfillment_center_name)}</td>
              <td>${esc(m.product_name)}</td>
              <td><code>${esc(m.movement_type)}</code></td>
              <td><strong>${m.change_amount >= 0 ? "+" + m.change_amount : m.change_amount}</strong></td>
              <td>${m.balance_after}</td>
              <td style="font-size:0.8rem; color:var(--muted);">${esc(m.notes)}</td>
            </tr>`).join("")
          : `<tr><td colspan="7" style="color:var(--muted);">No stock movements logged yet.</td></tr>`;
      }
    }

    centerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = document.getElementById("fcId").value;
      const payload = {
        code: document.getElementById("fcCode").value.trim(),
        name: document.getElementById("fcName").value.trim(),
        city: document.getElementById("fcCity").value.trim(),
        state: document.getElementById("fcState").value.trim(),
        postal_code: document.getElementById("fcPostal").value.trim(),
        contact_phone: document.getElementById("fcPhone").value.trim(),
        operating_hours: document.getElementById("fcHours").value.trim(),
        address: document.getElementById("fcAddress").value.trim(),
        supports_quick_commerce: document.getElementById("fcQuickCommerce").checked,
        is_active: document.getElementById("fcIsActive").checked,
      };
      const { ok, data } = await apiJson(
        id ? `/api/admin/fulfillment-centers/${id}` : "/api/admin/fulfillment-centers",
        { method: id ? "PUT" : "POST", body: JSON.stringify(payload) }
      );
      toast(ok ? data.message : (data.error || "Failed to save centre."), ok ? "success" : "error");
      if (ok) {
        centerForm.reset();
        document.getElementById("fcId").value = "";
        document.getElementById("fcHours").value = "07:00 - 22:00";
        document.getElementById("fcIsActive").checked = true;
        loadAllFulfillment();
      }
    });

    document.getElementById("fcResetBtn").addEventListener("click", () => {
      centerForm.reset();
      document.getElementById("fcId").value = "";
      document.getElementById("fcHours").value = "07:00 - 22:00";
      document.getElementById("fcIsActive").checked = true;
    });

    centersBody.addEventListener("click", async (e) => {
      const editBtn = e.target.closest(".js-edit-center");
      if (editBtn) {
        const c = centersCache.find((x) => x.id === Number(editBtn.dataset.id));
        if (!c) return;
        document.getElementById("fcId").value = c.id;
        document.getElementById("fcCode").value = c.code;
        document.getElementById("fcName").value = c.name;
        document.getElementById("fcCity").value = c.city;
        document.getElementById("fcState").value = c.state || "";
        document.getElementById("fcPostal").value = c.postal_code;
        document.getElementById("fcPhone").value = c.contact_phone || "";
        document.getElementById("fcHours").value = c.operating_hours || "07:00 - 22:00";
        document.getElementById("fcAddress").value = c.address || "";
        document.getElementById("fcQuickCommerce").checked = !!c.supports_quick_commerce;
        document.getElementById("fcIsActive").checked = !!c.is_active;
        return;
      }
      const toggleBtn = e.target.closest(".js-toggle-center");
      if (toggleBtn) {
        const active = toggleBtn.dataset.active !== "1";
        const { ok, data } = await apiJson(`/api/admin/fulfillment-centers/${toggleBtn.dataset.id}`, {
          method: "PUT",
          body: JSON.stringify({ is_active: active }),
        });
        toast(ok ? data.message : (data.error || "Update failed."), ok ? "success" : "error");
        if (ok) loadAllFulfillment();
      }
    });

    document.getElementById("centerAdjustForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { ok, data } = await apiJson("/api/admin/center-inventory/adjust", {
        method: "POST",
        body: JSON.stringify({
          fulfillment_center_id: adjCenterSel.value,
          product_id: document.getElementById("adjProductId").value,
          delta: document.getElementById("adjDelta").value,
          reorder_level: document.getElementById("adjReorder").value || null,
          notes: document.getElementById("adjNotes").value.trim(),
        }),
      });
      toast(ok ? data.message : (data.error || "Adjustment failed."), ok ? "success" : "error");
      if (ok) loadAllFulfillment();
    });

    document.getElementById("centerTransferForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { ok, data } = await apiJson("/api/admin/center-inventory/transfer", {
        method: "POST",
        body: JSON.stringify({
          from_center_id: trFromSel.value,
          to_center_id: trToSel.value,
          product_id: document.getElementById("trProductId").value,
          quantity: document.getElementById("trQty").value,
          notes: document.getElementById("trNotes").value.trim(),
        }),
      });
      toast(ok ? data.message : (data.error || "Transfer failed."), ok ? "success" : "error");
      if (ok) loadAllFulfillment();
    });

    invFilterSel.addEventListener("change", loadAllFulfillment);
    lowOnlyEl.addEventListener("change", loadAllFulfillment);
    loadAllFulfillment();
  }

  // ---------------- DELIVERY PARTNERS & ASSIGNMENT TAB ----------------
  if (tab === "delivery_partners") {
    const dpForm = document.getElementById("deliveryPartnerForm");
    const dpBody = document.getElementById("deliveryPartnersBody");
    const ordersBody = document.getElementById("adminAssignmentOrdersBody");
    const dpCenterSel = document.getElementById("dpCenterId");
    const trackModal = document.getElementById("trackingTimelineModal");
    const trackTitle = document.getElementById("trackingTimelineTitle");
    const trackBody = document.getElementById("trackingTimelineBody");
    document.getElementById("closeTrackingTimelineBtn").addEventListener("click", () => trackModal.classList.remove("is-open"));

    async function loadPartnersAndOrders() {
      const [pRes, oRes] = await Promise.all([
        apiJson("/api/admin/delivery-partners"),
        apiJson("/api/admin/orders"),
      ]);
      const partners = pRes.ok ? (pRes.data.partners || []) : [];
      const centers = pRes.ok ? (pRes.data.centers || []) : [];
      dpCenterSel.innerHTML = `<option value="">Any Centre</option>` +
        centers.map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.code)})</option>`).join("");

      dpBody.innerHTML = partners.length
        ? partners.map((p) => `
          <tr>
            <td><strong>${esc(p.name)}</strong>${p.email ? `<div style="font-size:0.78rem; color:var(--muted);">${esc(p.email)}</div>` : ""}</td>
            <td>${esc(p.phone)}</td>
            <td>${esc(p.vehicle_type)} ${p.vehicle_number ? `(${esc(p.vehicle_number)})` : ""}</td>
            <td>${esc(p.fulfillment_center_name || "Unassigned")}</td>
            <td>${esc(p.status)}</td>
            <td>
              <button type="button" class="btn btn--outline btn--sm js-toggle-dp" data-id="${p.id}" data-active="${p.is_active ? "1" : "0"}">${p.is_active ? "Active" : "Inactive"}</button>
            </td>
          </tr>`).join("")
        : `<tr><td colspan="6" style="color:var(--muted);">No delivery partners registered yet.</td></tr>`;

      if (oRes.ok) {
        const orders = oRes.data.orders || [];
        const activePartners = partners.filter((p) => p.is_active);
        ordersBody.innerHTML = orders.length
          ? orders.map((o) => `
            <tr>
              <td><strong>${esc(o.order_number)}</strong></td>
              <td>${esc(o.customer_name)}<div style="font-size:0.78rem; color:var(--muted);">PIN: ${esc(o.postal_code)}</div></td>
              <td>${esc(o.fulfillment_center_name || "Global")}${o.is_quick_commerce ? ' <span class="pill pill--flash">Quick</span>' : ""}</td>
              <td><span class="status-badge status-badge--${o.status}">${esc(o.status)}</span></td>
              <td>${o.delivery_partner ? `${esc(o.delivery_partner.name)} (${esc(o.delivery_status || "Assigned")})` : "Unassigned"}</td>
              <td>
                <div style="display:flex; gap:6px;">
                  <select class="select js-assign-partner-select" data-order-id="${o.id}" style="min-width:140px; padding:6px;">
                    <option value="">Select Partner</option>
                    ${activePartners.map((p) => `<option value="${p.id}" ${o.delivery_partner_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
                  </select>
                  <button type="button" class="btn btn--primary btn--sm js-assign-partner-btn" data-order-id="${o.id}">Assign</button>
                </div>
              </td>
              <td><button type="button" class="btn btn--outline btn--sm js-view-tracking" data-order-id="${o.id}">History</button></td>
            </tr>`).join("")
          : `<tr><td colspan="7" style="color:var(--muted);">No orders found.</td></tr>`;
      }
    }

    dpForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const { ok, data } = await apiJson("/api/admin/delivery-partners", {
        method: "POST",
        body: JSON.stringify({
          name: document.getElementById("dpName").value.trim(),
          phone: document.getElementById("dpPhone").value.trim(),
          vehicle_type: document.getElementById("dpVehicle").value,
          vehicle_number: document.getElementById("dpVehicleNum").value.trim(),
          fulfillment_center_id: dpCenterSel.value || null,
          email: document.getElementById("dpEmail").value.trim(),
          password: document.getElementById("dpPassword").value,
        }),
      });
      toast(ok ? data.message : (data.error || "Failed to create partner."), ok ? "success" : "error");
      if (ok) {
        dpForm.reset();
        loadPartnersAndOrders();
      }
    });

    dpBody.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-toggle-dp");
      if (!btn) return;
      const { ok, data } = await apiJson(`/api/admin/delivery-partners/${btn.dataset.id}`, {
        method: "PUT",
        body: JSON.stringify({ is_active: btn.dataset.active !== "1" }),
      });
      toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
      if (ok) loadPartnersAndOrders();
    });

    ordersBody.addEventListener("click", async (e) => {
      const assignBtn = e.target.closest(".js-assign-partner-btn");
      if (assignBtn) {
        const oid = assignBtn.dataset.orderId;
        const sel = ordersBody.querySelector(`.js-assign-partner-select[data-order-id="${oid}"]`);
        if (!sel || !sel.value) {
          toast("Select a delivery partner first.", "error");
          return;
        }
        const { ok, data } = await apiJson(`/api/admin/orders/${oid}/assign-partner`, {
          method: "POST",
          body: JSON.stringify({ delivery_partner_id: Number(sel.value) }),
        });
        toast(ok ? data.message : (data.error || "Assignment failed."), ok ? "success" : "error");
        if (ok) loadPartnersAndOrders();
        return;
      }

      const trackBtn = e.target.closest(".js-view-tracking");
      if (trackBtn) {
        const { ok, data } = await apiJson(`/api/orders/${trackBtn.dataset.orderId}/tracking`);
        if (!ok) {
          toast(data.error || "Unable to fetch tracking history.", "error");
          return;
        }
        trackTitle.textContent = `Tracking: ${data.order_number}`;
        const hist = data.status_history || [];
        const atts = data.delivery_attempts || [];
        trackBody.innerHTML = `
          <div style="margin-bottom:14px;"><strong>Status:</strong> ${esc(data.status)} (${esc(data.delivery_status)})</div>
          <h4 style="font-size:0.9rem; margin-bottom:6px;">OrderStatusHistory (${hist.length})</h4>
          <div style="display:grid; gap:6px; margin-bottom:14px; font-size:0.84rem;">
            ${hist.length ? hist.map((h) => `<div style="padding:8px; background:var(--surface-subtle); border-radius:6px;"><strong>${esc(h.to_status)}</strong> &middot; ${esc(h.note)} <div style="color:var(--muted); font-size:0.76rem;">${esc(h.created_at)}</div></div>`).join("") : `<div style="color:var(--muted);">No status transitions logged yet.</div>`}
          </div>
          <h4 style="font-size:0.9rem; margin-bottom:6px;">Delivery Attempts (${atts.length})</h4>
          <div style="display:grid; gap:6px; font-size:0.84rem;">
            ${atts.length ? atts.map((a) => `<div style="padding:8px; background:var(--surface-subtle); border-radius:6px;">Attempt #${a.attempt_number}: <strong>${esc(a.outcome)}</strong> ${a.failure_reason ? `- ${esc(a.failure_reason)}` : ""} ${a.proof_note ? `(${esc(a.proof_note)})` : ""}</div>`).join("") : `<div style="color:var(--muted);">No delivery attempts logged yet.</div>`}
          </div>`;
        trackModal.classList.add("is-open");
      }
    });

    loadPartnersAndOrders();
  }
})();
