(function () {
  async function addToCart(productId, quantity = 1, buttonEl = null, variant = null, redirectUrl = null) {
    const originalText = buttonEl ? buttonEl.textContent : "";
    if (buttonEl) {
      buttonEl.disabled = true;
      buttonEl.textContent = "Adding...";
    }
    try {
      const res = await fetch("/api/cart", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product_id: Number(productId),
          quantity: Number(quantity),
          variant: variant || undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        window.VeloraUI.toast(data.error || "Could not add item to cart.", "error");
        return null;
      }
      window.VeloraUI.updateCartBadge(data.item_count, true);
      if (redirectUrl) {
        window.location.href = redirectUrl;
        return data;
      }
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

    let currentSummary = null;
    let appliedDiscount = 0;

    function refreshSummaryNumbers() {
      if (!currentSummary) return;
      const subtotal = currentSummary.subtotal;
      const shipping = currentSummary.shipping;
      const total = Math.max(0, subtotal + shipping - appliedDiscount);

      document.getElementById("cartSubtotal").textContent = `$${subtotal.toFixed(2)}`;
      document.getElementById("cartShipping").textContent =
        shipping === 0 ? "Free" : `$${shipping.toFixed(2)}`;

      const discRow = document.getElementById("cartDiscountRow");
      if (appliedDiscount > 0) {
        discRow.style.display = "flex";
        document.getElementById("cartDiscount").textContent = `-$${appliedDiscount.toFixed(2)}`;
      } else {
        discRow.style.display = "none";
      }
      document.getElementById("cartTotal").textContent = `$${total.toFixed(2)}`;
    }

    function renderCart(summary) {
      currentSummary = summary;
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
          <div class="shipping-progress__bar"><div class="shipping-progress__fill" style="width:${pct}%; background:var(--coral);"></div></div>
        `;
      }

      refreshSummaryNumbers();

      listEl.innerHTML = summary.items
        .map(
          (item) => `
        <div class="cart-item" data-product-id="${item.product_id}">
          <a href="/product/${item.product_id}">
            <img src="${window.VeloraUI.escapeHtml(item.image)}" alt="${window.VeloraUI.escapeHtml(item.name)}" class="cart-item__img">
          </a>
          <div>
            <a href="/product/${item.product_id}" class="cart-item__title">${window.VeloraUI.escapeHtml(item.name)}</a>
            <div class="cart-item__meta">${window.VeloraUI.escapeHtml(item.selected_variant || "Standard")} &middot; $${item.price.toFixed(2)} each &middot; ${item.stock} in stock</div>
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

    const couponBtn = document.getElementById("applyCartCouponBtn");
    if (couponBtn) {
      couponBtn.addEventListener("click", async () => {
        const code = document.getElementById("cartCouponInput").value.trim().toUpperCase();
        const msgEl = document.getElementById("cartCouponMessage");
        if (!currentSummary) return;
        const res = await fetch("/api/coupons/validate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code, subtotal: currentSummary.subtotal }),
        });
        const data = await res.json();
        if (!res.ok) {
          appliedDiscount = 0;
          sessionStorage.removeItem("velora_coupon_code");
          msgEl.innerHTML = `<span style="color:var(--danger);">${window.VeloraUI.escapeHtml(data.error)}</span>`;
        } else {
          appliedDiscount = data.discount_amount;
          sessionStorage.setItem("velora_coupon_code", data.code);
          msgEl.innerHTML = `<span style="color:var(--success); font-weight:600;">${window.VeloraUI.escapeHtml(data.message)}</span>`;
        }
        refreshSummaryNumbers();
      });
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

    let cartSummary = null;
    let couponDiscount = 0;
    let activeCouponCode = "";
    let giftCardCredit = 0;
    let activeGiftCardCode = "";

    function recalcCheckoutTotals() {
      if (!cartSummary) return;
      const subtotal = cartSummary.subtotal;
      const shipping = cartSummary.shipping;
      let running = Math.max(0, subtotal + shipping - couponDiscount);

      const useLoyaltyEl = document.getElementById("chkUseLoyalty");
      let loyaltyDisc = 0;
      if (useLoyaltyEl && useLoyaltyEl.checked) {
        const availPts = Number(document.body.dataset.loyaltyPoints || 0);
        const blocks = Math.min(Math.floor(availPts / 100), Math.floor(running / 5));
        loyaltyDisc = blocks * 5;
        running = Math.max(0, running - loyaltyDisc);
      }

      const appliedGift = Math.min(giftCardCredit, running);
      running = Math.max(0, running - appliedGift);

      document.getElementById("chkSubtotal").textContent = `$${subtotal.toFixed(2)}`;
      document.getElementById("chkShipping").textContent =
        shipping === 0 ? "Free" : `$${shipping.toFixed(2)}`;

      const cRow = document.getElementById("chkCouponRow");
      if (couponDiscount > 0) {
        cRow.style.display = "flex";
        document.getElementById("chkCouponDisc").textContent = `-$${couponDiscount.toFixed(2)}`;
      } else {
        cRow.style.display = "none";
      }

      const lRow = document.getElementById("chkLoyaltyRow");
      if (loyaltyDisc > 0) {
        lRow.style.display = "flex";
        document.getElementById("chkLoyaltyDisc").textContent = `-$${loyaltyDisc.toFixed(2)}`;
      } else {
        lRow.style.display = "none";
      }

      const gRow = document.getElementById("chkGiftRow");
      if (appliedGift > 0) {
        gRow.style.display = "flex";
        document.getElementById("chkGiftDisc").textContent = `-$${appliedGift.toFixed(2)}`;
      } else {
        gRow.style.display = "none";
      }

      document.getElementById("chkTotal").textContent = `$${running.toFixed(2)}`;
    }

    // Saved address quick-fill
    document.querySelectorAll(".js-use-saved-addr").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("chkName").value = btn.dataset.name;
        document.getElementById("chkPhone").value = btn.dataset.phone;
        document.getElementById("chkAddress").value = btn.dataset.street;
        document.getElementById("chkCity").value = btn.dataset.city;
        document.getElementById("chkPostal").value = btn.dataset.postal;
        window.VeloraUI.toast("Delivery address filled.", "success");
      });
    });

    try {
      const res = await fetch("/api/cart");
      const summary = await res.json();
      cartSummary = summary;
      loadingEl.style.display = "none";

      if (!summary.items || summary.items.length === 0) {
        emptyEl.style.display = "block";
        return;
      }

      layoutEl.style.display = "grid";
      itemsListEl.innerHTML = summary.items
        .map(
          (item) => `
        <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; padding-bottom:12px; border-bottom:1px solid var(--border);">
          <div style="display:flex; align-items:center; gap:10px;">
            <img src="${window.VeloraUI.escapeHtml(item.image)}" alt="" style="width:48px; height:48px; border-radius:8px; object-fit:cover;">
            <div>
              <div style="font-weight:600; font-size:0.88rem;">${window.VeloraUI.escapeHtml(item.name)}</div>
              <div style="font-size:0.78rem; color:var(--muted);">${window.VeloraUI.escapeHtml(item.selected_variant || "Standard")} &middot; Qty: ${item.quantity}</div>
            </div>
          </div>
          <strong>$${item.line_total.toFixed(2)}</strong>
        </div>
      `
        )
        .join("");

      const savedCoupon = sessionStorage.getItem("velora_coupon_code");
      if (savedCoupon) {
        document.getElementById("chkCouponCode").value = savedCoupon;
        const cRes = await fetch("/api/coupons/validate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: savedCoupon, subtotal: cartSummary.subtotal }),
        });
        const cData = await cRes.json();
        if (cRes.ok) {
          couponDiscount = cData.discount_amount;
          activeCouponCode = cData.code;
          document.getElementById("chkCouponStatus").innerHTML = `<span style="color:var(--success); font-weight:600;">${window.VeloraUI.escapeHtml(cData.message)}</span>`;
        }
      }
      recalcCheckoutTotals();
    } catch {
      loadingEl.style.display = "none";
      window.VeloraUI.toast("Could not load checkout.", "error");
      return;
    }

    document.getElementById("chkApplyCouponBtn").addEventListener("click", async () => {
      const code = document.getElementById("chkCouponCode").value.trim().toUpperCase();
      const statusEl = document.getElementById("chkCouponStatus");
      const res = await fetch("/api/coupons/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, subtotal: cartSummary.subtotal }),
      });
      const data = await res.json();
      if (!res.ok) {
        couponDiscount = 0;
        activeCouponCode = "";
        statusEl.innerHTML = `<span style="color:var(--danger);">${window.VeloraUI.escapeHtml(data.error)}</span>`;
      } else {
        couponDiscount = data.discount_amount;
        activeCouponCode = data.code;
        statusEl.innerHTML = `<span style="color:var(--success); font-weight:600;">${window.VeloraUI.escapeHtml(data.message)}</span>`;
      }
      recalcCheckoutTotals();
    });

    document.getElementById("chkApplyGiftBtn").addEventListener("click", async () => {
      const code = document.getElementById("chkGiftCardCode").value.trim().toUpperCase();
      const statusEl = document.getElementById("chkGiftStatus");
      const res = await fetch("/api/gift-cards/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      });
      const data = await res.json();
      if (!res.ok) {
        giftCardCredit = 0;
        activeGiftCardCode = "";
        statusEl.innerHTML = `<span style="color:var(--danger);">${window.VeloraUI.escapeHtml(data.error)}</span>`;
      } else {
        giftCardCredit = data.gift_card.balance;
        activeGiftCardCode = data.gift_card.code;
        statusEl.innerHTML = `<span style="color:var(--success); font-weight:600;">$${giftCardCredit.toFixed(2)} gift balance applied!</span>`;
      }
      recalcCheckoutTotals();
    });

    const loyaltyToggle = document.getElementById("chkUseLoyalty");
    if (loyaltyToggle) {
      loyaltyToggle.addEventListener("change", recalcCheckoutTotals);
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
        delivery_date: document.getElementById("chkDeliveryDate").value,
        delivery_slot: document.getElementById("chkDeliverySlot").value,
        payment_method: document.getElementById("chkPaymentMethod").value,
        coupon_code: activeCouponCode || document.getElementById("chkCouponCode").value.trim().toUpperCase(),
        gift_card_code: activeGiftCardCode || document.getElementById("chkGiftCardCode").value.trim().toUpperCase(),
        use_loyalty_points: loyaltyToggle ? loyaltyToggle.checked : false,
      };

      if (
        !payload.customer_name ||
        !payload.customer_email ||
        !payload.customer_phone ||
        !payload.shipping_address ||
        !payload.city ||
        !payload.postal_code
      ) {
        errEl.textContent = "Please complete all delivery fields.";
        return;
      }

      btn.disabled = true;
      btn.textContent = "Confirming Order...";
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
        sessionStorage.removeItem("velora_coupon_code");
        window.VeloraUI.updateCartBadge(0);
        // Redirect to dedicated 3D gift-box & confetti celebration page ONLY after DB commit succeeds
        window.location.href = `/order-success/${data.order.id}`;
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
