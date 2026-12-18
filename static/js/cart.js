(function () {
  async function addToCart(productId, quantity = 1, buttonEl = null) {
    const originalText = buttonEl ? buttonEl.textContent : "";
    if (buttonEl) {
      buttonEl.disabled = true;
      buttonEl.textContent = "Adding...";
    }
    try {
      const res = await fetch("/api/cart", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: Number(productId), quantity: Number(quantity) }),
      });
      const data = await res.json();
      if (!res.ok) {
        window.VeloraUI.toast(data.error || "Could not add item to cart.", "error");
        return null;
      }
      window.VeloraUI.updateCartBadge(data.item_count);
      window.VeloraUI.toast("Added to your shopping cart.", "success");
      return data;
    } catch {
      window.VeloraUI.toast("Network error while updating cart.", "error");
      return null;
    } finally {
      if (buttonEl) {
        buttonEl.disabled = false;
        buttonEl.textContent = originalText;
      }
    }
  }

  window.VeloraCart = { addToCart };

  // Global delegated Add-to-Cart listener for cards and wishlist drawer
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".js-add-to-cart");
    if (!btn) return;
    const productId = btn.dataset.productId;
    if (!productId) return;
    addToCart(productId, 1, btn);
  });

  // Cart Page Controller
  async function initCartPage() {
    const loadingEl = document.getElementById("cartLoading");
    const emptyEl = document.getElementById("cartEmptyState");
    const contentEl = document.getElementById("cartContent");
    const listEl = document.getElementById("cartItemsList");
    if (!listEl) return;

    function renderCart(summary) {
      loadingEl.style.display = "none";
      window.VeloraUI.updateCartBadge(summary.item_count);

      if (!summary.items || summary.items.length === 0) {
        contentEl.style.display = "none";
        emptyEl.style.display = "block";
        return;
      }

      emptyEl.style.display = "none";
      contentEl.style.display = "grid";

      const threshold = summary.free_shipping_threshold || 150;
      const pct = Math.min(100, Math.round((summary.subtotal / threshold) * 100));
      const progressBox = document.getElementById("shippingProgressBox");
      if (summary.amount_to_free_shipping <= 0) {
        progressBox.innerHTML = `
          <div><strong style="color:var(--success);">Complimentary express shipping unlocked!</strong></div>
          <div class="shipping-progress__bar"><div class="shipping-progress__fill" style="width:100%;"></div></div>
        `;
      } else {
        progressBox.innerHTML = `
          <div>Add <strong>$${summary.amount_to_free_shipping.toFixed(2)}</strong> more for free express shipping.</div>
          <div class="shipping-progress__bar"><div class="shipping-progress__fill" style="width:${pct}%; background:var(--accent);"></div></div>
        `;
      }

      document.getElementById("cartSubtotal").textContent = `$${summary.subtotal.toFixed(2)}`;
      document.getElementById("cartShipping").textContent =
        summary.shipping === 0 ? "Free" : `$${summary.shipping.toFixed(2)}`;
      document.getElementById("cartTotal").textContent = `$${summary.total.toFixed(2)}`;

      listEl.innerHTML = summary.items
        .map(
          (item) => `
        <div class="cart-item" data-product-id="${item.product_id}">
          <a href="/product/${item.product_id}">
            <img src="${window.VeloraUI.escapeHtml(item.image)}" alt="${window.VeloraUI.escapeHtml(item.name)}" class="cart-item__img">
          </a>
          <div>
            <a href="/product/${item.product_id}" class="cart-item__title">${window.VeloraUI.escapeHtml(item.name)}</a>
            <div class="cart-item__meta">${window.VeloraUI.escapeHtml(item.category)} &middot; $${item.price.toFixed(2)} each &middot; ${item.stock} in stock</div>
            <div class="cart-item__actions">
              <div class="qty-control">
                <button type="button" class="js-cart-dec" data-id="${item.product_id}" data-qty="${item.quantity - 1}" aria-label="Decrease quantity">&minus;</button>
                <input type="number" value="${item.quantity}" min="1" max="${item.stock}" class="js-cart-qty-input" data-id="${item.product_id}" aria-label="Item quantity">
                <button type="button" class="js-cart-inc" data-id="${item.product_id}" data-qty="${item.quantity + 1}" ${item.quantity >= item.stock ? "disabled" : ""} aria-label="Increase quantity">+</button>
              </div>
              <button type="button" class="btn btn--ghost btn--sm js-cart-remove" data-id="${item.product_id}" style="color:var(--danger);">Remove</button>
            </div>
          </div>
          <div class="cart-item__price">
            <div class="cart-item__line-total">$${item.line_total.toFixed(2)}</div>
          </div>
        </div>
      `
        )
        .join("");
    }

    async function updateQty(productId, qty) {
      const res = await fetch(`/api/cart/${productId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quantity: qty }),
      });
      const data = await res.json();
      if (!res.ok) {
        window.VeloraUI.toast(data.error || "Could not update quantity.", "error");
        return;
      }
      renderCart(data);
    }

    async function removeItem(productId) {
      const res = await fetch(`/api/cart/${productId}`, { method: "DELETE" });
      const data = await res.json();
      if (res.ok) {
        renderCart(data);
        window.VeloraUI.toast("Item removed from cart.");
      }
    }

    listEl.addEventListener("click", (e) => {
      const dec = e.target.closest(".js-cart-dec");
      if (dec) {
        const nextQty = Number(dec.dataset.qty);
        if (nextQty <= 0) removeItem(dec.dataset.id);
        else updateQty(dec.dataset.id, nextQty);
        return;
      }
      const inc = e.target.closest(".js-cart-inc");
      if (inc) {
        updateQty(inc.dataset.id, Number(inc.dataset.qty));
        return;
      }
      const rem = e.target.closest(".js-cart-remove");
      if (rem) {
        removeItem(rem.dataset.id);
      }
    });

    listEl.addEventListener("change", (e) => {
      const input = e.target.closest(".js-cart-qty-input");
      if (!input) return;
      const qty = Math.max(1, Number(input.value) || 1);
      updateQty(input.dataset.id, qty);
    });

    try {
      const res = await fetch("/api/cart");
      const data = await res.json();
      renderCart(data);
    } catch {
      loadingEl.style.display = "none";
      window.VeloraUI.toast("Unable to load cart.", "error");
    }
  }

  // Checkout Page Controller
  async function initCheckoutPage() {
    const form = document.getElementById("checkoutForm");
    if (!form) return;

    const loadingEl = document.getElementById("checkoutLoading");
    const emptyEl = document.getElementById("checkoutEmptyState");
    const layoutEl = document.getElementById("checkoutLayout");
    const itemsListEl = document.getElementById("checkoutItemsList");
    const confirmPanel = document.getElementById("orderConfirmationPanel");

    try {
      const res = await fetch("/api/cart");
      const summary = await res.json();
      loadingEl.style.display = "none";

      if (!summary.items || summary.items.length === 0) {
        emptyEl.style.display = "block";
        return;
      }

      layoutEl.style.display = "grid";
      document.getElementById("chkSubtotal").textContent = `$${summary.subtotal.toFixed(2)}`;
      document.getElementById("chkShipping").textContent =
        summary.shipping === 0 ? "Free" : `$${summary.shipping.toFixed(2)}`;
      document.getElementById("chkTotal").textContent = `$${summary.total.toFixed(2)}`;

      itemsListEl.innerHTML = summary.items
        .map(
          (item) => `
        <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; padding-bottom:12px; border-bottom:1px solid var(--border);">
          <div style="display:flex; align-items:center; gap:10px;">
            <img src="${window.VeloraUI.escapeHtml(item.image)}" alt="" style="width:48px; height:48px; border-radius:8px; object-fit:cover;">
            <div>
              <div style="font-weight:600; font-size:0.88rem; color:var(--navy);">${window.VeloraUI.escapeHtml(item.name)}</div>
              <div style="font-size:0.8rem; color:var(--muted);">Qty: ${item.quantity}</div>
            </div>
          </div>
          <strong>$${item.line_total.toFixed(2)}</strong>
        </div>
      `
        )
        .join("");
    } catch {
      loadingEl.style.display = "none";
      window.VeloraUI.toast("Could not load checkout.", "error");
      return;
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("checkoutError");
      const btn = document.getElementById("placeOrderBtn");
      errEl.textContent = "";

      const payload = {
        customer_name: document.getElementById("chkName").value.trim(),
        customer_email: document.getElementById("chkEmail").value.trim(),
        customer_phone: document.getElementById("chkPhone").value.trim(),
        shipping_address: document.getElementById("chkAddress").value.trim(),
        city: document.getElementById("chkCity").value.trim(),
        postal_code: document.getElementById("chkPostal").value.trim(),
      };

      if (Object.values(payload).some((val) => !val)) {
        errEl.textContent = "Please complete all delivery fields.";
        return;
      }

      btn.disabled = true;
      btn.textContent = "Placing Order...";
      try {
        const res = await fetch("/api/orders", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          errEl.textContent = data.error || "Unable to place order.";
          return;
        }
        window.VeloraUI.updateCartBadge(0);
        layoutEl.style.display = "none";
        confirmPanel.style.display = "block";
        document.getElementById("confirmedOrderNumber").textContent = data.order.order_number;
        document.getElementById("confirmedOrderMeta").innerHTML = `
          <div><strong>Deliver To:</strong> ${window.VeloraUI.escapeHtml(data.order.customer_name)} &mdash; ${window.VeloraUI.escapeHtml(data.order.shipping_address)}</div>
          <div style="margin-top:6px;"><strong>Status:</strong> ${window.VeloraUI.escapeHtml(data.order.status)}</div>
          <div style="margin-top:6px;"><strong>Total Amount:</strong> $${data.order.total_amount.toFixed(2)}</div>
        `;
        window.VeloraUI.toast("Order placed successfully!", "success");
      } catch {
        errEl.textContent = "Network error. Please try again.";
      } finally {
        btn.disabled = false;
        btn.textContent = "Place Order";
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initCartPage();
    initCheckoutPage();
  });
})();
