(function () {
  function fmtAdminMoney(v) {
    if (window.VeloraCurrency) return window.VeloraCurrency.format(v);
    const num = Math.round((Number(v) || 0) * 100) / 100;
    const hasCents = Math.abs(num - Math.round(num)) > 0.001;
    return `\u20B9${num.toLocaleString("en-IN", { minimumFractionDigits: hasCents ? 2 : 0, maximumFractionDigits: hasCents ? 2 : 0 })}`;
  }

  function confirmAction(title, message, proceedLabel = "Confirm") {
    return new Promise((resolve) => {
      const modal = document.getElementById("confirmDialogModal");
      const titleEl = document.getElementById("confirmDialogTitle");
      const msgEl = document.getElementById("confirmDialogMessage");
      const proceedBtn = document.getElementById("confirmProceedBtn");
      const cancelBtn = document.getElementById("confirmCancelBtn");
      const cancelX = document.getElementById("confirmCancelX");

      titleEl.textContent = title;
      msgEl.textContent = message;
      proceedBtn.textContent = proceedLabel;
      modal.classList.add("is-open");

      function cleanup(result) {
        modal.classList.remove("is-open");
        proceedBtn.removeEventListener("click", onProceed);
        cancelBtn.removeEventListener("click", onCancel);
        cancelX.removeEventListener("click", onCancel);
        resolve(result);
      }

      function onProceed() { cleanup(true); }
      function onCancel() { cleanup(false); }

      proceedBtn.addEventListener("click", onProceed);
      cancelBtn.addEventListener("click", onCancel);
      cancelX.addEventListener("click", onCancel);
    });
  }

  async function initOverview() {
    const kpiProducts = document.getElementById("kpiProducts");
    if (!kpiProducts) return;

    const res = await fetch("/api/admin/stats");
    const data = await res.json();
    if (!res.ok) return;

    const s = data.stats;
    kpiProducts.textContent = s.total_products;
    document.getElementById("kpiCustomers").textContent = s.total_customers;
    document.getElementById("kpiOrders").textContent = s.total_orders;
    document.getElementById("kpiRevenue").textContent = fmtAdminMoney(s.total_revenue);
    document.getElementById("kpiLowStock").textContent = `${s.low_stock_count} item(s) low on stock`;
    document.getElementById("kpiPendingOrders").textContent = `${s.pending_orders_count} active order(s)`;
    const salesWin = document.getElementById("kpiSalesWindow");
    if (salesWin) {
      salesWin.textContent = `Today ${fmtAdminMoney(s.daily_sales)} · 7d ${fmtAdminMoney(s.weekly_sales)} · 30d ${fmtAdminMoney(s.monthly_sales)}`;
    }
    const salesLine = document.getElementById("salesSummaryLine");
    if (salesLine) {
      salesLine.textContent = `Daily: ${fmtAdminMoney(s.daily_sales)} · Weekly: ${fmtAdminMoney(s.weekly_sales)} · Monthly: ${fmtAdminMoney(s.monthly_sales)}`;
    }
    const retBadge = document.getElementById("pendingReturnsBadge");
    if (retBadge) {
      retBadge.textContent = `${s.pending_returns_count} pending return(s)`;
    }

    // 7-Day Revenue Chart
    const chartEl = document.getElementById("revenueChartBars");
    if (chartEl && data.daily_series) {
      const maxVal = Math.max(10, ...data.daily_series.map((d) => d.revenue));
      chartEl.innerHTML = data.daily_series
        .map((d) => {
          const hPct = Math.max(6, Math.round((d.revenue / maxVal) * 100));
          return `
          <div class="chart-bar-col" title="${d.label}: ${fmtAdminMoney(d.revenue)}">
            <div style="font-size:0.72rem; font-weight:700; color:var(--muted);">${fmtAdminMoney(d.revenue)}</div>
            <div class="chart-bar-fill" style="height:${hPct}%;"></div>
            <div style="font-size:0.72rem; color:var(--muted);">${window.VeloraUI.escapeHtml(d.label)}</div>
          </div>`;
        })
        .join("");
    }

    // Top-Selling Products
    const topBody = document.getElementById("topSellingBody");
    if (topBody) {
      if (!data.top_selling || !data.top_selling.length) {
        topBody.innerHTML = `<tr><td colspan="3" style="color:var(--muted);">No sales recorded yet.</td></tr>`;
      } else {
        topBody.innerHTML = data.top_selling
          .map(
            (t) => `
          <tr>
            <td><strong>${window.VeloraUI.escapeHtml(t.name)}</strong></td>
            <td>${t.units_sold}</td>
            <td><strong>${fmtAdminMoney(t.revenue)}</strong></td>
          </tr>
        `
          )
          .join("");
      }
    }

    const recentBody = document.getElementById("recentOrdersBody");
    if (!data.recent_orders.length) {
      recentBody.innerHTML = `<tr><td colspan="4" style="color:var(--muted);">No orders placed yet.</td></tr>`;
    } else {
      recentBody.innerHTML = data.recent_orders
        .map(
          (o) => `
        <tr>
          <td><strong>${window.VeloraUI.escapeHtml(o.order_number)}</strong></td>
          <td>${window.VeloraUI.escapeHtml(o.customer_name)}</td>
          <td>${fmtAdminMoney(o.total_amount)}</td>
          <td><span class="status-badge status-badge--${o.status}">${o.status}</span></td>
        </tr>
      `
        )
        .join("");
    }

    const lowBody = document.getElementById("lowStockBody");
    if (!data.low_stock_products.length) {
      lowBody.innerHTML = `<tr><td colspan="3" style="color:var(--success); font-weight:600;">All products are well stocked.</td></tr>`;
    } else {
      lowBody.innerHTML = data.low_stock_products
        .map(
          (p) => `
        <tr>
          <td>${window.VeloraUI.escapeHtml(p.name)}</td>
          <td>${window.VeloraUI.escapeHtml(p.category)}</td>
          <td><span class="pill ${p.stock === 0 ? "pill--oos" : "pill--new"}">${p.stock} left</span></td>
        </tr>
      `
        )
        .join("");
    }
  }

  async function initAdminProducts() {
    const tbody = document.getElementById("adminProductsBody");
    if (!tbody) return;

    const searchInput = document.getElementById("adminProductSearch");
    const catFilter = document.getElementById("adminCategoryFilter");
    const reviewFilter = document.getElementById("adminImageReviewFilter");
    const productModal = document.getElementById("productFormModal");
    const categoriesModal = document.getElementById("categoriesModal");
    const prodCategorySelect = document.getElementById("prodCategory");

    let allProducts = [];
    let allCategories = [];

    async function loadCategories() {
      const res = await fetch("/api/categories");
      const data = await res.json();
      allCategories = data.categories || [];

      const filterVal = catFilter.value;
      catFilter.innerHTML = `<option value="">All Categories</option>` + allCategories.map((c) => `<option value="${window.VeloraUI.escapeHtml(c.name)}">${window.VeloraUI.escapeHtml(c.name)}</option>`).join("");
      catFilter.value = filterVal;

      prodCategorySelect.innerHTML = allCategories
        .map((c) => `<option value="${window.VeloraUI.escapeHtml(c.name)}">${window.VeloraUI.escapeHtml(c.name)}</option>`)
        .join("");

      const catListEl = document.getElementById("categoriesManageList");
      catListEl.innerHTML = allCategories
        .map(
          (c) => `
        <div style="display:flex; align-items:center; justify-content:space-between; padding:10px 12px; border:1px solid var(--border); border-radius:8px;">
          <div>
            <strong>${window.VeloraUI.escapeHtml(c.name)}</strong>
            <span style="font-size:0.8rem; color:var(--muted); margin-left:8px;">${c.product_count ?? 0} product(s)</span>
          </div>
          <button type="button" class="btn btn--ghost btn--sm js-del-category" data-id="${c.id}" data-name="${window.VeloraUI.escapeHtml(c.name)}" style="color:var(--danger);">Delete</button>
        </div>
      `
        )
        .join("");
    }

    async function loadProducts() {
      const params = new URLSearchParams({ per_page: "100" });
      if (searchInput.value.trim()) params.set("search", searchInput.value.trim());
      if (catFilter.value) params.set("category", catFilter.value);
      if (reviewFilter && reviewFilter.checked) params.set("image_needs_review", "true");

      const res = await fetch(`/api/products?${params.toString()}`);
      const data = await res.json();
      allProducts = data.products || [];

      if (!allProducts.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="color:var(--muted); text-align:center; padding:32px;">No products found.</td></tr>`;
        return;
      }

      tbody.innerHTML = allProducts
        .map(
          (p) => `
        <tr>
          <td>
            <div class="table-product-cell">
              <img src="${window.VeloraUI.escapeHtml(p.image)}" alt="" class="table-product-thumb">
              <div>
                <div style="font-weight:700;">${window.VeloraUI.escapeHtml(p.name)}</div>
                <div style="font-size:0.78rem; color:var(--muted);">ID #${p.id}</div>
              </div>
            </div>
          </td>
          <td>${window.VeloraUI.escapeHtml(p.category)}</td>
          <td>
            <strong>${fmtAdminMoney(p.price)}</strong>
            ${p.is_flash_sale ? `<div class="pill pill--flash" style="margin-top:4px;">Flash</div>` : ""}
          </td>
          <td>
            <input type="number" min="0" value="${p.stock}" class="input js-inline-stock" data-id="${p.id}" style="width:74px; padding:6px 8px;">
          </td>
          <td>
            ${p.is_featured ? `<span class="pill pill--new">Featured</span>` : ""}
            ${p.is_new_arrival ? `<span class="pill pill--success">New</span>` : ""}
            ${p.image_needs_review ? `<span class="pill pill--oos" style="margin-top:4px;">Photo Review</span>` : ""}
          </td>
          <td>
            <div style="display:flex; flex-wrap:wrap; gap:6px;">
              <button type="button" class="btn btn--outline btn--sm js-edit-product" data-id="${p.id}">Edit</button>
              <button type="button" class="btn btn--outline btn--sm js-toggle-photo-flag" data-id="${p.id}" data-flag="${p.image_needs_review ? "false" : "true"}">${p.image_needs_review ? "Clear Flag" : "Flag Photo"}</button>
              <button type="button" class="btn btn--danger btn--sm js-delete-product" data-id="${p.id}" data-name="${window.VeloraUI.escapeHtml(p.name)}">Delete</button>
            </div>
          </td>
        </tr>
      `
        )
        .join("");
    }

    function openProductModal(product = null) {
      document.getElementById("productFormError").textContent = "";
      if (product) {
        document.getElementById("productModalTitle").textContent = "Edit Product";
        document.getElementById("prodId").value = product.id;
        document.getElementById("prodName").value = product.name;
        if (document.getElementById("prodBrand")) document.getElementById("prodBrand").value = product.brand || "";
        if (document.getElementById("prodSku")) document.getElementById("prodSku").value = product.sku || "";
        document.getElementById("prodCategory").value = product.category;
        document.getElementById("prodSubcategory").value = product.subcategory || "";
        document.getElementById("prodStock").value = product.stock;
        document.getElementById("prodPrice").value = product.base_price ?? product.price;
        document.getElementById("prodOriginalPrice").value = product.original_price ?? "";
        document.getElementById("prodFlashPrice").value = product.flash_sale_price ?? "";
        document.getElementById("prodDescription").value = product.description;
        document.getElementById("prodImage").value = product.image;
        document.getElementById("prodGallery").value = (product.gallery_images || []).join(", ");
        const specEl = document.getElementById("prodSpecifications");
        if (specEl) specEl.value = product.specifications && Object.keys(product.specifications).length ? JSON.stringify(product.specifications) : "";
        document.getElementById("prodFeatured").checked = product.is_featured;
        document.getElementById("prodNewArrival").checked = product.is_new_arrival;
        document.getElementById("prodBestSeller").checked = product.is_best_seller;
        document.getElementById("prodFlashSale").checked = product.is_flash_sale;
        const flagEl = document.getElementById("prodImageNeedsReview");
        if (flagEl) flagEl.checked = Boolean(product.image_needs_review);
      } else {
        document.getElementById("productModalTitle").textContent = "Add New Product";
        document.getElementById("productForm").reset();
        document.getElementById("prodId").value = "";
        document.getElementById("prodImage").value = "/static/images/prod-headphones.jpg";
        document.getElementById("prodNewArrival").checked = true;
        const flagEl = document.getElementById("prodImageNeedsReview");
        if (flagEl) flagEl.checked = false;
      }
      productModal.classList.add("is-open");
    }

    document.getElementById("openAddProductBtn").addEventListener("click", () => openProductModal(null));
    document.getElementById("closeProductModalBtn").addEventListener("click", () => productModal.classList.remove("is-open"));
    document.getElementById("cancelProductModalBtn").addEventListener("click", () => productModal.classList.remove("is-open"));
    document.getElementById("openCategoriesModalBtn").addEventListener("click", () => categoriesModal.classList.add("is-open"));
    document.getElementById("closeCategoriesModalBtn").addEventListener("click", () => categoriesModal.classList.remove("is-open"));

    document.getElementById("prodImageFile").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("image", file);
      const res = await fetch("/api/admin/upload", { method: "POST", body: fd });
      const data = await res.json();
      if (res.ok) {
        document.getElementById("prodImage").value = data.image_url;
        window.VeloraUI.toast("Image uploaded.", "success");
      } else {
        window.VeloraUI.toast(data.error || "Image upload failed.", "error");
      }
    });

    document.getElementById("productForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("productFormError");
      errEl.textContent = "";

      const id = document.getElementById("prodId").value;
      const flashActive = document.getElementById("prodFlashSale").checked;
      const flashEnds = flashActive ? new Date(Date.now() + 36 * 3600 * 1000).toISOString() : null;

      const payload = {
        name: document.getElementById("prodName").value.trim(),
        brand: document.getElementById("prodBrand") ? document.getElementById("prodBrand").value.trim() : "",
        sku: document.getElementById("prodSku") ? document.getElementById("prodSku").value.trim() : "",
        category: document.getElementById("prodCategory").value,
        subcategory: document.getElementById("prodSubcategory").value.trim(),
        stock: Number(document.getElementById("prodStock").value),
        price: document.getElementById("prodPrice").value,
        original_price: document.getElementById("prodOriginalPrice").value || null,
        flash_sale_price: document.getElementById("prodFlashPrice").value || null,
        flash_sale_ends_at: flashEnds,
        description: document.getElementById("prodDescription").value.trim(),
        image: document.getElementById("prodImage").value.trim(),
        gallery_images: document.getElementById("prodGallery").value.trim(),
        is_featured: document.getElementById("prodFeatured").checked,
        is_new_arrival: document.getElementById("prodNewArrival").checked,
        is_best_seller: document.getElementById("prodBestSeller").checked,
        is_flash_sale: flashActive,
        image_needs_review: Boolean(document.getElementById("prodImageNeedsReview")?.checked),
      };
      const specRaw = document.getElementById("prodSpecifications")?.value.trim();
      if (specRaw) {
        try {
          payload.specifications = JSON.parse(specRaw);
        } catch {
          errEl.textContent = "Specifications must be valid JSON (e.g. {\"Material\": \"Cotton\"}).";
          return;
        }
      }

      const url = id ? `/api/products/${id}` : "/api/products";
      const method = id ? "PUT" : "POST";

      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        errEl.textContent = data.error || "Failed to save product.";
        return;
      }

      productModal.classList.remove("is-open");
      window.VeloraUI.toast(id ? "Product updated." : "Product created.", "success");
      await loadCategories();
      await loadProducts();
    });

    document.getElementById("addCategoryForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("newCategoryName");
      const name = input.value.trim();
      if (!name) return;
      const res = await fetch("/api/admin/categories", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const data = await res.json();
      if (!res.ok) {
        window.VeloraUI.toast(data.error || "Could not create category.", "error");
        return;
      }
      input.value = "";
      window.VeloraUI.toast("Category added.", "success");
      await loadCategories();
    });

    document.getElementById("categoriesManageList").addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-del-category");
      if (!btn) return;
      const ok = await confirmAction("Delete Category", `Delete category "${btn.dataset.name}"?`);
      if (!ok) return;
      const res = await fetch(`/api/admin/categories/${btn.dataset.id}`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) {
        window.VeloraUI.toast(data.error || "Cannot delete category.", "error");
        return;
      }
      window.VeloraUI.toast("Category deleted.");
      await loadCategories();
    });

    tbody.addEventListener("click", async (e) => {
      const flagBtn = e.target.closest(".js-toggle-photo-flag");
      if (flagBtn) {
        const flagVal = flagBtn.dataset.flag === "true";
        const r = await fetch(`/api/products/${flagBtn.dataset.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_needs_review: flagVal }),
        });
        if (r.ok) {
          window.VeloraUI.toast(flagVal ? "Product flagged for photo review." : "Photo review flag cleared.", "success");
          await loadProducts();
        }
        return;
      }
      const editBtn = e.target.closest(".js-edit-product");
      if (editBtn) {
        const prod = allProducts.find((p) => p.id === Number(editBtn.dataset.id));
        if (prod) openProductModal(prod);
        return;
      }
      const delBtn = e.target.closest(".js-delete-product");
      if (delBtn) {
        const ok = await confirmAction(
          "Delete Product",
          `Are you sure you want to permanently delete "${delBtn.dataset.name}"?`
        );
        if (!ok) return;
        const res = await fetch(`/api/products/${delBtn.dataset.id}`, { method: "DELETE" });
        if (res.ok) {
          window.VeloraUI.toast("Product deleted.");
          await loadCategories();
          await loadProducts();
        }
      }
    });

    tbody.addEventListener("change", async (e) => {
      const stockInput = e.target.closest(".js-inline-stock");
      if (!stockInput) return;
      const res = await fetch(`/api/products/${stockInput.dataset.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stock: Number(stockInput.value) }),
      });
      const data = await res.json();
      if (res.ok) {
        window.VeloraUI.toast("Stock updated.", "success");
      } else {
        window.VeloraUI.toast(data.error || "Invalid stock.", "error");
        loadProducts();
      }
    });

    searchInput.addEventListener("input", loadProducts);
    catFilter.addEventListener("change", loadProducts);
    if (reviewFilter) reviewFilter.addEventListener("change", loadProducts);

    // Phase 10C: CSV Import & Catalog Completeness Audit
    const csvModal = document.getElementById("csvImportModal");
    const auditModal = document.getElementById("catalogAuditModal");
    document.getElementById("openCsvImportBtn")?.addEventListener("click", () => csvModal?.classList.add("is-open"));
    document.getElementById("closeCsvImportBtn")?.addEventListener("click", () => csvModal?.classList.remove("is-open"));
    document.getElementById("closeCatalogAuditBtn")?.addEventListener("click", () => auditModal?.classList.remove("is-open"));

    document.getElementById("csvImportForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fileInput = document.getElementById("csvImportFile");
      const outEl = document.getElementById("csvImportResult");
      if (!fileInput?.files?.length) return;
      const fd = new FormData();
      fd.append("file", fileInput.files[0]);
      const res = await fetch("/api/admin/products/import", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) {
        if (outEl) outEl.innerHTML = `<span style="color:var(--danger);">${window.VeloraUI.escapeHtml(data.error || "Import failed.")}</span>`;
        return;
      }
      if (outEl) {
        outEl.innerHTML = `<span style="color:var(--success); font-weight:600;">${window.VeloraUI.escapeHtml(data.message)}</span>`;
      }
      await loadCategories();
      await loadProducts();
    });

    document.getElementById("openCatalogAuditBtn")?.addEventListener("click", async () => {
      const bodyEl = document.getElementById("catalogAuditBody");
      auditModal?.classList.add("is-open");
      if (bodyEl) bodyEl.textContent = "Inspecting database catalog records...";
      const res = await fetch("/api/admin/products/audit");
      const data = await res.json();
      if (!res.ok || !bodyEl) return;
      bodyEl.innerHTML = `
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(170px, 1fr)); gap:10px; margin-bottom:14px;">
          <div style="padding:10px; background:var(--surface-subtle); border-radius:8px;"><strong>${data.total_products}</strong><div style="font-size:0.78rem; color:var(--muted);">Total Products</div></div>
          <div style="padding:10px; background:var(--surface-subtle); border-radius:8px;"><strong>${data.missing_specifications_count}</strong><div style="font-size:0.78rem; color:var(--muted);">Missing Specs</div></div>
          <div style="padding:10px; background:var(--surface-subtle); border-radius:8px;"><strong>${data.missing_mrp_count}</strong><div style="font-size:0.78rem; color:var(--muted);">Missing MRP</div></div>
          <div style="padding:10px; background:var(--surface-subtle); border-radius:8px;"><strong>${data.missing_gtin_count}</strong><div style="font-size:0.78rem; color:var(--muted);">Missing GTIN</div></div>
          <div style="padding:10px; background:var(--surface-subtle); border-radius:8px;"><strong>${data.flagged_images_count}</strong><div style="font-size:0.78rem; color:var(--muted);">Flagged Photos</div></div>
          <div style="padding:10px; background:var(--surface-subtle); border-radius:8px;"><strong>${data.unverified_count}</strong><div style="font-size:0.78rem; color:var(--muted);">Unverified Source</div></div>
        </div>
      `;
    });

    await loadCategories();
    await loadProducts();
  }

  async function initAdminOrders() {
    const tbody = document.getElementById("adminOrdersBody");
    if (!tbody) return;

    const searchInput = document.getElementById("adminOrderSearch");
    const statusFilter = document.getElementById("adminOrderStatusFilter");
    const modal = document.getElementById("adminOrderModal");
    const statuses = ["Pending", "Confirmed", "Processing", "Shipped", "Out for Delivery", "Delivered", "Cancelled"];

    document.getElementById("closeAdminOrderModalBtn").addEventListener("click", () => {
      modal.classList.remove("is-open");
    });

    async function loadOrders() {
      const params = new URLSearchParams();
      if (statusFilter.value && statusFilter.value !== "All") params.set("status", statusFilter.value);
      if (searchInput.value.trim()) params.set("search", searchInput.value.trim());

      const res = await fetch(`/api/admin/orders?${params.toString()}`);
      const data = await res.json();
      const orders = data.orders || [];

      if (!orders.length) {
        tbody.innerHTML = `<tr><td colspan="8" style="color:var(--muted); text-align:center; padding:32px;">No matching orders found.</td></tr>`;
        return;
      }

      tbody.innerHTML = orders
        .map(
          (o) => `
        <tr>
          <td><strong>${window.VeloraUI.escapeHtml(o.order_number)}</strong></td>
          <td>
            <div style="font-weight:600;">${window.VeloraUI.escapeHtml(o.customer_name)}</div>
            <div style="font-size:0.78rem; color:var(--muted);">${window.VeloraUI.escapeHtml(o.customer_email)}</div>
          </td>
          <td>${new Date(o.created_at).toLocaleDateString()}</td>
          <td>${o.item_count}</td>
          <td><strong>${fmtAdminMoney(o.total_amount)}</strong></td>
          <td><span class="status-badge status-badge--${o.status}">${o.status}</span></td>
          <td>
            <select class="select js-order-status" data-id="${o.id}" style="padding:6px 10px; min-width:130px;">
              ${statuses.map((st) => `<option value="${st}" ${st === o.status ? "selected" : ""}>${st}</option>`).join("")}
            </select>
          </td>
          <td>
            <button type="button" class="btn btn--outline btn--sm js-admin-order-view" data-id="${o.id}">View</button>
          </td>
        </tr>
      `
        )
        .join("");
    }

    tbody.addEventListener("change", async (e) => {
      const sel = e.target.closest(".js-order-status");
      if (!sel) return;
      const res = await fetch(`/api/orders/${sel.dataset.id}/status`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: sel.value }),
      });
      const data = await res.json();
      if (res.ok) {
        window.VeloraUI.toast(`Order updated to ${data.order.status}.`, "success");
        loadOrders();
      } else {
        window.VeloraUI.toast(data.error || "Could not update order.", "error");
        loadOrders();
      }
    });

    tbody.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-admin-order-view");
      if (!btn) return;
      const res = await fetch(`/api/orders/${btn.dataset.id}`);
      const data = await res.json();
      if (!res.ok) return;
      const o = data.order;
      document.getElementById("adminOrderModalTitle").textContent = o.order_number;
      document.getElementById("adminOrderModalBody").innerHTML = `
        <div style="background:var(--surface-subtle); padding:14px; border-radius:8px; margin-bottom:16px; font-size:0.86rem;">
          <div><strong>Customer:</strong> ${window.VeloraUI.escapeHtml(o.customer_name)} (${window.VeloraUI.escapeHtml(o.customer_email)})</div>
          <div style="margin-top:4px;"><strong>Phone:</strong> ${window.VeloraUI.escapeHtml(o.customer_phone)}</div>
          <div style="margin-top:4px;"><strong>Shipping:</strong> ${window.VeloraUI.escapeHtml(o.shipping_address)} ${o.shipping_state ? `(${window.VeloraUI.escapeHtml(o.shipping_state)})` : ""}</div>
          <div style="margin-top:4px;"><strong>Delivery Window:</strong> ${window.VeloraUI.escapeHtml(o.delivery_date)} &middot; ${window.VeloraUI.escapeHtml(o.delivery_slot)}</div>
          <div style="margin-top:4px;"><strong>Payment:</strong> ${window.VeloraUI.escapeHtml(o.payment_status)} via ${window.VeloraUI.escapeHtml(o.payment_method)} ${o.razorpay_payment_id ? `<code>${window.VeloraUI.escapeHtml(o.razorpay_payment_id)}</code>` : ""}</div>
          <div style="margin-top:4px;"><strong>Inventory Reservation:</strong> <code>${window.VeloraUI.escapeHtml(o.inventory_reservation_status || "none")}</code>${o.latest_payment && o.latest_payment.refund_id ? ` &middot; <strong>Refund Ref:</strong> <code>${window.VeloraUI.escapeHtml(o.latest_payment.refund_id)}</code>` : ""}</div>
        </div>
        <div style="display:flex; flex-direction:column; gap:10px; margin-bottom:16px;">
          ${o.items
            .map(
              (item) => `
            <div style="display:flex; justify-content:space-between; border-bottom:1px solid var(--border); padding-bottom:8px;">
              <div>
                <span>${window.VeloraUI.escapeHtml(item.product_name)} (${window.VeloraUI.escapeHtml(item.selected_variant || "Standard")}) &times; ${item.quantity}</span>
                ${item.gst_rate > 0 ? `<div style="font-size:0.75rem; color:var(--muted);">HSN: ${window.VeloraUI.escapeHtml(item.hsn_code || "-")} &middot; GST ${item.gst_rate}% (${fmtAdminMoney(item.tax_amount)})</div>` : ""}
              </div>
              <strong>${fmtAdminMoney(item.line_total)}</strong>
            </div>
          `
            )
            .join("")}
        </div>
        <div class="summary-row"><span>Subtotal</span><span>${fmtAdminMoney(o.subtotal_amount)}</span></div>
        ${o.discount_amount > 0 ? `<div class="summary-row" style="color:var(--success);"><span>Coupon Discount</span><span>-${fmtAdminMoney(o.discount_amount)}</span></div>` : ""}
        <div class="summary-row"><span>Taxable Value</span><span>${fmtAdminMoney(o.taxable_amount || o.subtotal_amount)}</span></div>
        ${(o.cgst_amount > 0 || o.sgst_amount > 0) ? `<div class="summary-row"><span>CGST + SGST</span><span>${fmtAdminMoney(o.cgst_amount)} + ${fmtAdminMoney(o.sgst_amount)}</span></div>` : `<div class="summary-row"><span>IGST / Total GST</span><span>${fmtAdminMoney(o.igst_amount || o.total_tax_amount || 0)}</span></div>`}
        <div class="summary-row"><span>Delivery Fee</span><span>${o.shipping_cost === 0 ? "Free" : fmtAdminMoney(o.shipping_cost)}</span></div>
        <div class="summary-row summary-row--total"><span>Total Payable</span><span>${fmtAdminMoney(o.total_amount)}</span></div>
      `;
      modal.classList.add("is-open");
    });

    searchInput.addEventListener("input", loadOrders);
    statusFilter.addEventListener("change", loadOrders);
    loadOrders();
  }

  async function initAdminCoupons() {
    const tbody = document.getElementById("adminCouponsBody");
    if (!tbody) return;

    async function loadCoupons() {
      const res = await fetch("/api/admin/coupons");
      const data = await res.json();
      const coupons = data.coupons || [];
      if (!coupons.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="color:var(--muted);">No coupons created yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = coupons
        .map(
          (c) => `
        <tr>
          <td><strong>${window.VeloraUI.escapeHtml(c.code)}</strong></td>
          <td>${c.discount_type === "percent" ? c.discount_value + "%" : fmtAdminMoney(c.discount_value)}</td>
          <td>${fmtAdminMoney(c.min_order_amount)}</td>
          <td>${c.usage_count}</td>
          <td><span class="pill ${c.is_active ? "pill--success" : "pill--oos"}">${c.is_active ? "Active" : "Paused"}</span></td>
          <td>
            <div style="display:flex; gap:6px;">
              <button type="button" class="btn btn--outline btn--sm js-toggle-coupon" data-id="${c.id}">${c.is_active ? "Pause" : "Activate"}</button>
              <button type="button" class="btn btn--danger btn--sm js-delete-coupon" data-id="${c.id}">Delete</button>
            </div>
          </td>
        </tr>
      `
        )
        .join("");
    }

    document.getElementById("createCouponForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("cpError");
      errEl.textContent = "";
      const res = await fetch("/api/admin/coupons", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: document.getElementById("cpCode").value.trim(),
          discount_type: document.getElementById("cpType").value,
          discount_value: document.getElementById("cpValue").value,
          min_order_amount: document.getElementById("cpMinOrder").value,
          max_discount: document.getElementById("cpMaxDisc").value || null,
          description: document.getElementById("cpDesc").value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        errEl.textContent = data.error || "Could not create coupon.";
        return;
      }
      e.target.reset();
      window.VeloraUI.toast("Coupon created.", "success");
      loadCoupons();
    });

    tbody.addEventListener("click", async (e) => {
      const tog = e.target.closest(".js-toggle-coupon");
      if (tog) {
        await fetch(`/api/admin/coupons/${tog.dataset.id}/toggle`, { method: "PUT" });
        loadCoupons();
        return;
      }
      const del = e.target.closest(".js-delete-coupon");
      if (del) {
        const ok = await confirmAction("Delete Coupon", "Remove this promotional coupon?");
        if (!ok) return;
        await fetch(`/api/admin/coupons/${del.dataset.id}`, { method: "DELETE" });
        loadCoupons();
      }
    });

    loadCoupons();
  }

  async function initAdminReviews() {
    const tbody = document.getElementById("adminReviewsBody");
    if (!tbody) return;

    async function loadReviews() {
      const res = await fetch("/api/admin/reviews");
      const data = await res.json();
      const reviews = data.reviews || [];
      if (!reviews.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="color:var(--muted);">No reviews submitted yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = reviews
        .map(
          (r) => `
        <tr>
          <td><strong>${window.VeloraUI.escapeHtml(r.product_name)}</strong></td>
          <td>${window.VeloraUI.escapeHtml(r.reviewer_name)}</td>
          <td>${r.rating} / 5</td>
          <td>
            <div style="font-weight:700;">${window.VeloraUI.escapeHtml(r.title)}</div>
            <div style="font-size:0.8rem; color:var(--muted);">${window.VeloraUI.escapeHtml(r.comment)}</div>
          </td>
          <td><span class="pill ${r.is_approved ? "pill--success" : "pill--oos"}">${r.is_approved ? "Visible" : "Hidden"}</span></td>
          <td>
            <div style="display:flex; gap:6px;">
              <button type="button" class="btn btn--outline btn--sm js-toggle-review" data-id="${r.id}">${r.is_approved ? "Hide" : "Approve"}</button>
              <button type="button" class="btn btn--danger btn--sm js-delete-review" data-id="${r.id}">Delete</button>
            </div>
          </td>
        </tr>
      `
        )
        .join("");
    }

    tbody.addEventListener("click", async (e) => {
      const tog = e.target.closest(".js-toggle-review");
      if (tog) {
        await fetch(`/api/admin/reviews/${tog.dataset.id}/toggle`, { method: "PUT" });
        loadReviews();
        return;
      }
      const del = e.target.closest(".js-delete-review");
      if (del) {
        const ok = await confirmAction("Delete Review", "Permanently delete this review?");
        if (!ok) return;
        await fetch(`/api/admin/reviews/${del.dataset.id}`, { method: "DELETE" });
        loadReviews();
      }
    });

    loadReviews();
  }

  async function initAdminReturns() {
    const tbody = document.getElementById("adminReturnsBody");
    if (!tbody) return;
    const cancBody = document.getElementById("adminCancellationsBody");
    const rfBody = document.getElementById("adminRefundsBody");
    const statuses = [
      "Requested",
      "Approved",
      "Pickup Scheduled",
      "Picked Up",
      "Received",
      "Inspected",
      "Refund Approved",
      "Refunded",
      "Rejected",
      "Cancelled",
      "Failed",
    ];

    async function loadReturns() {
      const q = new URLSearchParams();
      const sVal = document.getElementById("retFilterStatus")?.value || "";
      const srch = document.getElementById("retFilterSearch")?.value.trim() || "";
      const dFrom = document.getElementById("retFilterFrom")?.value || "";
      const dTo = document.getElementById("retFilterTo")?.value || "";
      if (sVal && sVal !== "All") q.set("status", sVal);
      if (srch) q.set("search", srch);
      if (dFrom) q.set("date_from", dFrom);
      if (dTo) q.set("date_to", dTo);

      const [rRes, cRes, rfRes] = await Promise.all([
        fetch(`/api/admin/returns?${q.toString()}`),
        fetch("/api/admin/cancellations"),
        fetch(`/api/admin/refunds?status=${encodeURIComponent(document.getElementById("adminRefundStatusFilter")?.value || "all")}`),
      ]);
      const data = await rRes.json();
      const rows = data.returns || [];
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="color:var(--muted);">No matching return or refund requests.</td></tr>`;
      } else {
        tbody.innerHTML = rows
          .map(
            (r) => `
          <tr>
            <td>
              <strong>${window.VeloraUI.escapeHtml(r.order_number)}</strong>
              ${r.product_name ? `<div style="font-size:0.78rem; color:var(--muted);">${window.VeloraUI.escapeHtml(r.product_name)} (Qty: ${r.return_quantity || "All"})</div>` : ""}
              <div style="font-size:0.75rem; color:var(--muted);">${window.VeloraUI.escapeHtml(r.customer_name || "")}</div>
            </td>
            <td>
              <span class="pill pill--new">${window.VeloraUI.escapeHtml(r.reason_code || "other")}</span>
              <div>${window.VeloraUI.escapeHtml(r.reason)}</div>
              ${r.evidence_image_url ? `<a href="${window.VeloraUI.escapeHtml(r.evidence_image_url)}" target="_blank" style="font-size:0.76rem; color:var(--coral);">View Proof Image</a>` : ""}
            </td>
            <td>
              <span class="status-badge status-badge--${r.status}">${r.status}</span>
              <div style="font-size:0.74rem; color:var(--muted); margin-top:4px;">Pickup: ${window.VeloraUI.escapeHtml(r.pickup_status || "Pending Manual Arrangement")}</div>
            </td>
            <td>
              <div style="font-size:0.8rem;"><strong>${window.VeloraUI.escapeHtml(r.inventory_disposition || "Pending Inspection")}</strong></div>
              ${r.inventory_disposition === "Pending Inspection" ? `
                <div style="display:flex; gap:4px; margin-top:6px; flex-wrap:wrap;">
                  <button type="button" class="btn btn--outline btn--sm js-inspect-ret" data-id="${r.id}" data-disp="restockable">Restock OK</button>
                  <button type="button" class="btn btn--danger btn--sm js-inspect-ret" data-id="${r.id}" data-disp="damaged_non_restockable">Damaged</button>
                </div>` : ""}
            </td>
            <td>
              <select class="select js-return-status" data-id="${r.id}" style="padding:6px 10px;">
                ${statuses.map((st) => `<option value="${st}" ${st === r.status ? "selected" : ""}>${st}</option>`).join("")}
              </select>
            </td>
            <td>
              <button type="button" class="btn btn--primary btn--sm js-issue-ret-refund" data-order-id="${r.order_id}" data-ret-id="${r.id}" data-max="${Math.max(0, (r.order_total || 0) - (r.order_refunded || 0)).toFixed(2)}">Refund</button>
            </td>
          </tr>`
          )
          .join("");
      }

      if (cancBody && cRes.ok) {
        const cRows = (await cRes.json()).cancellations || [];
        cancBody.innerHTML = cRows.length
          ? cRows.map((c) => `
            <tr>
              <td><strong>${window.VeloraUI.escapeHtml(c.order_number)}</strong><div style="font-size:0.75rem; color:var(--muted);">${window.VeloraUI.escapeHtml(c.scope)} &times;${c.cancelled_quantity}</div></td>
              <td>${window.VeloraUI.escapeHtml(c.reason_text)}</td>
              <td>${window.VeloraUI.escapeHtml(c.status)}${c.stock_released ? " (Stock Released)" : ""}</td>
              <td>
                ${c.status === "Requested" ? `
                  <button type="button" class="btn btn--primary btn--sm js-rev-cancel" data-id="${c.id}" data-dec="Approved">Approve</button>
                  <button type="button" class="btn btn--danger btn--sm js-rev-cancel" data-id="${c.id}" data-dec="Rejected">Reject</button>
                ` : "—"}
              </td>
            </tr>`).join("")
          : `<tr><td colspan="4" style="color:var(--muted);">No cancellation requests recorded.</td></tr>`;
      }

      if (rfBody && rfRes.ok) {
        const rfRows = (await rfRes.json()).refunds || [];
        rfBody.innerHTML = rfRows.length
          ? rfRows.map((rf) => `
            <tr>
              <td><strong>${window.VeloraUI.escapeHtml(rf.order_number)}</strong><div style="font-size:0.75rem; color:var(--muted);">${window.VeloraUI.escapeHtml(rf.refund_mode)} (${window.VeloraUI.escapeHtml(rf.refund_type)})</div></td>
              <td>&#8377;${Number(rf.amount || 0).toFixed(2)}</td>
              <td style="font-size:0.76rem; font-family:monospace;">${window.VeloraUI.escapeHtml(rf.provider_refund_id || rf.manual_reference || "—")}</td>
              <td><span class="pill">${window.VeloraUI.escapeHtml(rf.status)}</span></td>
              <td>
                ${rf.refund_mode === "manual_cod" && rf.status === "pending"
                  ? `<button type="button" class="btn btn--primary btn--sm js-confirm-cod-rf" data-id="${rf.id}">Confirm Payout</button>`
                  : "—"}
              </td>
            </tr>`).join("")
          : `<tr><td colspan="5" style="color:var(--muted);">No refund transactions yet.</td></tr>`;
      }
    }

    tbody.addEventListener("change", async (e) => {
      const sel = e.target.closest(".js-return-status");
      if (!sel) return;
      const res = await fetch(`/api/admin/returns/${sel.dataset.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: sel.value }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? `Return status updated to ${sel.value}.` : (d.error || "Update failed."), res.ok ? "success" : "error");
      loadReturns();
    });

    tbody.addEventListener("click", async (e) => {
      const inspBtn = e.target.closest(".js-inspect-ret");
      if (inspBtn) {
        const res = await fetch(`/api/admin/returns/${inspBtn.dataset.id}/inspect`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ disposition: inspBtn.dataset.disp }),
        });
        const d = await res.json();
        window.VeloraUI.toast(res.ok ? d.message : (d.error || "Inspection failed."), res.ok ? "success" : "error");
        if (res.ok) loadReturns();
        return;
      }

      const rfBtn = e.target.closest(".js-issue-ret-refund");
      if (rfBtn) {
        const amtStr = prompt(`Enter refund amount in INR (Max ${rfBtn.dataset.max}):`, rfBtn.dataset.max);
        if (!amtStr) return;
        const manualRef = prompt("If COD order, enter manual payout reference (leave blank for Razorpay/Demo):") || "";
        const res = await fetch("/api/admin/refunds", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            order_id: Number(rfBtn.dataset.orderId),
            return_request_id: Number(rfBtn.dataset.retId),
            amount: Number(amtStr),
            manual_reference: manualRef,
            reason: "Return refund processed by Admin",
          }),
        });
        const d = await res.json();
        window.VeloraUI.toast(res.ok ? d.message : (d.error || "Refund failed."), res.ok ? "success" : "error");
        loadReturns();
      }
    });

    cancBody?.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-rev-cancel");
      if (!btn) return;
      const res = await fetch(`/api/admin/cancellations/${btn.dataset.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision: btn.dataset.dec }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Review failed."), res.ok ? "success" : "error");
      if (res.ok) loadReturns();
    });

    rfBody?.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-confirm-cod-rf");
      if (!btn) return;
      const ref = prompt("Enter bank / UPI manual COD refund reference:");
      if (!ref) return;
      const res = await fetch(`/api/admin/refunds/${btn.dataset.id}/confirm-cod`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manual_reference: ref }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Confirmation failed."), res.ok ? "success" : "error");
      if (res.ok) loadReturns();
    });

    document.getElementById("retApplyFiltersBtn")?.addEventListener("click", loadReturns);
    document.getElementById("adminRefundStatusFilter")?.addEventListener("change", loadReturns);
    document.getElementById("returnPolicyForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/admin/return-policies", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          category_name: document.getElementById("rpCategory").value.trim() || "*",
          return_window_days: Number(document.getElementById("rpWindowDays").value || 7),
          is_returnable: document.getElementById("rpReturnable").checked,
          requires_proof_image: document.getElementById("rpProofRequired").checked,
        }),
      });
      const d = await res.json();
      window.VeloraUI.toast(res.ok ? d.message : (d.error || "Save failed."), res.ok ? "success" : "error");
    });

    loadReturns();
  }

  async function initAdminCustomers() {
    const tbody = document.getElementById("adminCustomersBody");
    if (!tbody) return;

    const modal = document.getElementById("customerDetailModal");
    document.getElementById("closeCustomerModalBtn").addEventListener("click", () => {
      modal.classList.remove("is-open");
    });

    const res = await fetch("/api/admin/customers");
    const data = await res.json();
    const customers = data.customers || [];
    document.getElementById("customerCountBadge").textContent = `${customers.length} total`;

    if (!customers.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="color:var(--muted);">No customers registered yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = customers
      .map(
        (c) => `
      <tr>
        <td><strong>${window.VeloraUI.escapeHtml(c.name)}</strong></td>
        <td>
          <div>${window.VeloraUI.escapeHtml(c.email)}</div>
          <div style="font-size:0.78rem; color:var(--muted);">${window.VeloraUI.escapeHtml(c.mobile_number || "No mobile")} ${c.is_mobile_verified ? '<span class="pill pill--success" style="font-size:0.68rem;">Verified</span>' : ""}</div>
        </td>
        <td>
          <span class="pill ${c.is_active ? "pill--success" : "pill--oos"}">${c.is_active ? "Active" : "Suspended"}</span>
          <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;">SMS: ${c.sms_opt_in ? "Opted In" : "Opted Out"}</div>
        </td>
        <td>${new Date(c.created_at).toLocaleDateString()}</td>
        <td>${c.order_count}</td>
        <td>${fmtAdminMoney(c.total_spent)}</td>
        <td>
          <div style="display:flex; gap:6px; flex-wrap:wrap;">
            <button type="button" class="btn btn--outline btn--sm js-view-customer" data-id="${c.id}">View</button>
            <button type="button" class="btn btn--outline btn--sm js-toggle-cust-active" data-id="${c.id}" data-active="${c.is_active ? "false" : "true"}">${c.is_active ? "Suspend" : "Activate"}</button>
          </div>
        </td>
      </tr>
    `
      )
      .join("");

    tbody.addEventListener("click", async (e) => {
      const toggleBtn = e.target.closest(".js-toggle-cust-active");
      if (toggleBtn) {
        const nextActive = toggleBtn.dataset.active === "true";
        const r = await fetch(`/api/admin/customers/${toggleBtn.dataset.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_active: nextActive }),
        });
        const d = await r.json();
        if (r.ok) {
          window.VeloraUI.toast(nextActive ? "Customer activated." : "Customer suspended.", "success");
          window.location.reload();
        } else {
          window.VeloraUI.toast(d.error || "Update failed.", "error");
        }
        return;
      }
      const btn = e.target.closest(".js-view-customer");
      if (!btn) return;
      const dRes = await fetch(`/api/admin/customers/${btn.dataset.id}`);
      const dData = await dRes.json();
      if (!dRes.ok) return;
      const c = dData.customer;
      const orders = dData.orders || [];
      document.getElementById("customerModalTitle").textContent = c.name;
      document.getElementById("customerModalBody").innerHTML = `
        <div style="background:var(--surface-subtle); padding:14px; border-radius:8px; margin-bottom:16px; font-size:0.88rem;">
          <div><strong>Email:</strong> ${window.VeloraUI.escapeHtml(c.email)}</div>
          <div style="margin-top:4px;"><strong>Loyalty Points:</strong> ${c.loyalty_points} pts &middot; <strong>Total Orders:</strong> ${c.order_count} &middot; <strong>Spend:</strong> ${fmtAdminMoney(c.total_spent)}</div>
        </div>
        <h4 style="margin-bottom:10px;">Order History</h4>
        ${
          orders.length
            ? orders
                .map(
                  (o) => `
              <div style="display:flex; justify-content:space-between; align-items:center; padding:10px 0; border-bottom:1px solid var(--border);">
                <div>
                  <strong>${window.VeloraUI.escapeHtml(o.order_number)}</strong>
                  <div style="font-size:0.78rem; color:var(--muted);">${new Date(o.created_at).toLocaleDateString()}</div>
                </div>
                <div style="display:flex; align-items:center; gap:10px;">
                  <span class="status-badge status-badge--${o.status}">${o.status}</span>
                  <strong>${fmtAdminMoney(o.total_amount)}</strong>
                </div>
              </div>
            `
                )
                .join("")
            : `<p style="color:var(--muted);">No orders yet.</p>`
        }
      `;
      modal.classList.add("is-open");
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const sidebarToggle = document.getElementById("adminSidebarToggle");
    const sidebar = document.getElementById("adminSidebar");
    if (sidebarToggle && sidebar) {
      sidebarToggle.addEventListener("click", () => sidebar.classList.toggle("is-open"));
    }

    const adminLogout = document.getElementById("adminLogoutBtn");
    if (adminLogout) {
      adminLogout.addEventListener("click", async () => {
        await fetch("/api/logout", { method: "POST" });
        window.location.href = "/login";
      });
    }

    initOverview();
    initAdminProducts();
    initAdminOrders();
    initAdminCoupons();
    initAdminReviews();
    initAdminReturns();
    initAdminCustomers();
  });
})();
