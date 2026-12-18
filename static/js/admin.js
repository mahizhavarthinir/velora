(function () {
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
    document.getElementById("kpiRevenue").textContent = `$${s.total_revenue.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    document.getElementById("kpiLowStock").textContent = `${s.low_stock_count} item(s) low on stock`;
    document.getElementById("kpiPendingOrders").textContent = `${s.pending_orders_count} active order(s) in queue`;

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
          <td>$${o.total_amount.toFixed(2)}</td>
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
                <div style="font-weight:700; color:var(--navy);">${window.VeloraUI.escapeHtml(p.name)}</div>
                <div style="font-size:0.78rem; color:var(--muted);">ID #${p.id}</div>
              </div>
            </div>
          </td>
          <td>${window.VeloraUI.escapeHtml(p.category)}</td>
          <td>
            <strong>$${p.price.toFixed(2)}</strong>
            ${p.original_price ? `<div style="font-size:0.76rem; color:var(--muted); text-decoration:line-through;">$${p.original_price.toFixed(2)}</div>` : ""}
          </td>
          <td>
            <div style="display:flex; align-items:center; gap:6px;">
              <input type="number" min="0" value="${p.stock}" class="input js-inline-stock" data-id="${p.id}" style="width:74px; padding:6px 8px;">
            </div>
          </td>
          <td>
            ${p.is_featured ? `<span class="pill pill--new">Featured</span>` : ""}
            ${p.is_new_arrival ? `<span class="pill pill--success">New</span>` : ""}
          </td>
          <td>
            <div style="display:flex; gap:8px;">
              <button type="button" class="btn btn--outline btn--sm js-edit-product" data-id="${p.id}">Edit</button>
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
        document.getElementById("prodCategory").value = product.category;
        document.getElementById("prodStock").value = product.stock;
        document.getElementById("prodPrice").value = product.price;
        document.getElementById("prodOriginalPrice").value = product.original_price ?? "";
        document.getElementById("prodDescription").value = product.description;
        document.getElementById("prodImage").value = product.image;
        document.getElementById("prodFeatured").checked = product.is_featured;
        document.getElementById("prodNewArrival").checked = product.is_new_arrival;
        document.getElementById("prodBestSeller").checked = product.is_best_seller;
      } else {
        document.getElementById("productModalTitle").textContent = "Add New Product";
        document.getElementById("productForm").reset();
        document.getElementById("prodId").value = "";
        document.getElementById("prodImage").value = "/static/images/prod-headphones.jpg";
        document.getElementById("prodNewArrival").checked = true;
      }
      productModal.classList.add("is-open");
    }

    document.getElementById("openAddProductBtn").addEventListener("click", () => openProductModal(null));
    document.getElementById("closeProductModalBtn").addEventListener("click", () => productModal.classList.remove("is-open"));
    document.getElementById("cancelProductModalBtn").addEventListener("click", () => productModal.classList.remove("is-open"));

    document.getElementById("openCategoriesModalBtn").addEventListener("click", () => categoriesModal.classList.add("is-open"));
    document.getElementById("closeCategoriesModalBtn").addEventListener("click", () => categoriesModal.classList.remove("is-open"));

    // Upload image file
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

    // Save Product (Add or Update)
    document.getElementById("productForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("productFormError");
      errEl.textContent = "";

      const id = document.getElementById("prodId").value;
      const payload = {
        name: document.getElementById("prodName").value.trim(),
        category: document.getElementById("prodCategory").value,
        stock: Number(document.getElementById("prodStock").value),
        price: document.getElementById("prodPrice").value,
        original_price: document.getElementById("prodOriginalPrice").value || null,
        description: document.getElementById("prodDescription").value.trim(),
        image: document.getElementById("prodImage").value.trim(),
        is_featured: document.getElementById("prodFeatured").checked,
        is_new_arrival: document.getElementById("prodNewArrival").checked,
        is_best_seller: document.getElementById("prodBestSeller").checked,
      };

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

    // Add Category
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

    await loadCategories();
    await loadProducts();
  }

  async function initAdminOrders() {
    const tbody = document.getElementById("adminOrdersBody");
    if (!tbody) return;

    const searchInput = document.getElementById("adminOrderSearch");
    const statusFilter = document.getElementById("adminOrderStatusFilter");
    const modal = document.getElementById("adminOrderModal");
    const statuses = ["Pending", "Confirmed", "Processing", "Shipped", "Delivered", "Cancelled"];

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
          <td><strong>$${o.total_amount.toFixed(2)}</strong></td>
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
        <div style="background:var(--surface-subtle); padding:14px; border-radius:8px; margin-bottom:16px; font-size:0.88rem;">
          <div><strong>Customer:</strong> ${window.VeloraUI.escapeHtml(o.customer_name)} (${window.VeloraUI.escapeHtml(o.customer_email)})</div>
          <div style="margin-top:4px;"><strong>Phone:</strong> ${window.VeloraUI.escapeHtml(o.customer_phone)}</div>
          <div style="margin-top:4px;"><strong>Shipping:</strong> ${window.VeloraUI.escapeHtml(o.shipping_address)}</div>
        </div>
        <div style="display:flex; flex-direction:column; gap:10px; margin-bottom:16px;">
          ${o.items
            .map(
              (item) => `
            <div style="display:flex; justify-content:space-between; border-bottom:1px solid var(--border); padding-bottom:8px;">
              <span>${window.VeloraUI.escapeHtml(item.product_name)} &times; ${item.quantity}</span>
              <strong>$${item.line_total.toFixed(2)}</strong>
            </div>
          `
            )
            .join("")}
        </div>
        <div class="summary-row summary-row--total"><span>Total</span><span>$${o.total_amount.toFixed(2)}</span></div>
      `;
      modal.classList.add("is-open");
    });

    searchInput.addEventListener("input", loadOrders);
    statusFilter.addEventListener("change", loadOrders);
    loadOrders();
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
        <td>${window.VeloraUI.escapeHtml(c.email)}</td>
        <td>${new Date(c.created_at).toLocaleDateString()}</td>
        <td>${c.order_count}</td>
        <td>$${c.total_spent.toFixed(2)}</td>
        <td><button type="button" class="btn btn--outline btn--sm js-view-customer" data-id="${c.id}">View</button></td>
      </tr>
    `
      )
      .join("");

    tbody.addEventListener("click", async (e) => {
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
          <div style="margin-top:4px;"><strong>Total Orders:</strong> ${c.order_count} &middot; <strong>Lifetime Spend:</strong> $${c.total_spent.toFixed(2)}</div>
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
                  <strong>$${o.total_amount.toFixed(2)}</strong>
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
    initAdminCustomers();
  });
})();
