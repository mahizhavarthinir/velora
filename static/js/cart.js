(function () {
  async function addToCart(productId, quantity = 1, buttonEl = null, variant = null, redirectUrl = null, variantId = null) {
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
          variant_id: variantId != null ? Number(variantId) : undefined,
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
      const fmt = (n) => window.VeloraCurrency ? window.VeloraCurrency.format(n) : `\u20B9${Number(n).toFixed(2)}`;

      document.getElementById("cartSubtotal").textContent = fmt(subtotal);
      document.getElementById("cartShipping").textContent =
        shipping === 0 ? "Free" : fmt(shipping);

      const discRow = document.getElementById("cartDiscountRow");
      if (appliedDiscount > 0) {
        discRow.style.display = "flex";
        document.getElementById("cartDiscount").textContent = `-${fmt(appliedDiscount)}`;
      } else {
        discRow.style.display = "none";
      }
      document.getElementById("cartTotal").textContent = fmt(total);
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

      const fmt = (n) => window.VeloraCurrency ? window.VeloraCurrency.format(n) : `\u20B9${Number(n).toFixed(2)}`;
      const threshold = summary.free_shipping_threshold || 999;
      const pct = Math.min(100, Math.round((summary.subtotal / threshold) * 100));
      const progressBox = document.getElementById("shippingProgressBox");
      if (summary.amount_to_free_shipping <= 0) {
        progressBox.innerHTML = `
          <div><strong style="color:var(--success);">Complimentary express shipping unlocked!</strong></div>
          <div class="shipping-progress__bar"><div class="shipping-progress__fill" style="width:100%;"></div></div>
        `;
      } else {
        progressBox.innerHTML = `
          <div>Add <strong>${fmt(summary.amount_to_free_shipping)}</strong> more for free express shipping.</div>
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
            <div class="cart-item__meta">${window.VeloraUI.escapeHtml(item.selected_variant || "Standard")} &middot; ${fmt(item.price)} each &middot; ${item.stock} in stock</div>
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
            <div class="cart-item__line-total">${fmt(item.line_total)}</div>
          </div>
        </div>
      `
        )
        .join("");
    }

    window.addEventListener("velora:currency-changed", () => {
      if (currentSummary) renderCart(currentSummary);
    });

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
    let quickShippingOverride = null;
    let lastServerQuote = null;

    function recalcCheckoutTotals() {
      if (!cartSummary) return;
      const fmt = (n) => window.VeloraCurrency ? window.VeloraCurrency.format(n) : `\u20B9${Number(n).toFixed(2)}`;
      if (lastServerQuote) {
        document.getElementById("chkSubtotal").textContent = fmt(lastServerQuote.subtotal);
        document.getElementById("chkShipping").textContent =
          lastServerQuote.shipping_cost === 0 ? "Free" : fmt(lastServerQuote.shipping_cost);

        const cRow = document.getElementById("chkCouponRow");
        if (lastServerQuote.discount_amount > 0) {
          cRow.style.display = "flex";
          document.getElementById("chkCouponDisc").textContent = `-${fmt(lastServerQuote.discount_amount)}`;
        } else {
          cRow.style.display = "none";
        }

        const taxRow = document.getElementById("chkTaxableRow");
        const gstRow = document.getElementById("chkGstRow");
        if (taxRow && gstRow) {
          if (lastServerQuote.total_tax_amount > 0) {
            taxRow.style.display = "flex";
            gstRow.style.display = "flex";
            document.getElementById("chkTaxable").textContent = fmt(lastServerQuote.taxable_amount);
            document.getElementById("chkGstLabel").textContent = lastServerQuote.is_intra_state
              ? `GST (CGST ${fmt(lastServerQuote.cgst_amount)} + SGST ${fmt(lastServerQuote.sgst_amount)})`
              : "GST (IGST)";
            document.getElementById("chkGst").textContent = fmt(lastServerQuote.total_tax_amount);
          } else {
            taxRow.style.display = "none";
            gstRow.style.display = "none";
          }
        }

        const lRow = document.getElementById("chkLoyaltyRow");
        if (lastServerQuote.loyalty_discount > 0) {
          lRow.style.display = "flex";
          document.getElementById("chkLoyaltyDisc").textContent = `-${fmt(lastServerQuote.loyalty_discount)}`;
        } else {
          lRow.style.display = "none";
        }

        const gRow = document.getElementById("chkGiftRow");
        if (lastServerQuote.gift_card_amount > 0) {
          gRow.style.display = "flex";
          document.getElementById("chkGiftDisc").textContent = `-${fmt(lastServerQuote.gift_card_amount)}`;
        } else {
          gRow.style.display = "none";
        }

        document.getElementById("chkTotal").textContent = fmt(lastServerQuote.total_amount);
        return;
      }

      const subtotal = cartSummary.subtotal;
      const modeEl = document.getElementById("chkDeliveryMode");
      const shipping =
        modeEl && modeEl.value === "quick" && quickShippingOverride !== null
          ? quickShippingOverride
          : cartSummary.shipping;
      let running = Math.max(0, subtotal + shipping - couponDiscount);

      const useLoyaltyEl = document.getElementById("chkUseLoyalty");
      let loyaltyDisc = 0;
      if (useLoyaltyEl && useLoyaltyEl.checked) {
        const availPts = Number(document.body.dataset.loyaltyPoints || 0);
        const blocks = Math.min(Math.floor(availPts / 100), Math.floor(running / 100));
        loyaltyDisc = blocks * 100;
        running = Math.max(0, running - loyaltyDisc);
      }

      const appliedGift = Math.min(giftCardCredit, running);
      running = Math.max(0, running - appliedGift);

      document.getElementById("chkSubtotal").textContent = fmt(subtotal);
      document.getElementById("chkShipping").textContent =
        shipping === 0 ? "Free" : fmt(shipping);

      const cRow = document.getElementById("chkCouponRow");
      if (couponDiscount > 0) {
        cRow.style.display = "flex";
        document.getElementById("chkCouponDisc").textContent = `-${fmt(couponDiscount)}`;
      } else {
        cRow.style.display = "none";
      }

      const lRow = document.getElementById("chkLoyaltyRow");
      if (loyaltyDisc > 0) {
        lRow.style.display = "flex";
        document.getElementById("chkLoyaltyDisc").textContent = `-${fmt(loyaltyDisc)}`;
      } else {
        lRow.style.display = "none";
      }

      const gRow = document.getElementById("chkGiftRow");
      if (appliedGift > 0) {
        gRow.style.display = "flex";
        document.getElementById("chkGiftDisc").textContent = `-${fmt(appliedGift)}`;
      } else {
        gRow.style.display = "none";
      }

      document.getElementById("chkTotal").textContent = fmt(running);
    }

    async function refreshServerQuote() {
      const postal = (document.getElementById("chkPostal")?.value || "").trim();
      const stateVal = (document.getElementById("chkState")?.value || "").trim();
      const modeVal = document.getElementById("chkDeliveryMode")?.value || "standard";
      const loyaltyToggleEl = document.getElementById("chkUseLoyalty");
      try {
        const res = await fetch("/api/checkout/quote", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            customer_name: (document.getElementById("chkName")?.value || "Customer").trim(),
            customer_email: (document.getElementById("chkEmail")?.value || "guest@velora.com").trim(),
            customer_phone: (document.getElementById("chkPhone")?.value || "9999999999").trim(),
            shipping_address: (document.getElementById("chkAddress")?.value || "Preview").trim(),
            city: (document.getElementById("chkCity")?.value || "Bengaluru").trim(),
            shipping_state: stateVal,
            postal_code: postal || "560001",
            coupon_code: activeCouponCode || document.getElementById("chkCouponCode")?.value.trim().toUpperCase(),
            gift_card_code: activeGiftCardCode || document.getElementById("chkGiftCardCode")?.value.trim().toUpperCase(),
            use_loyalty_points: loyaltyToggleEl ? loyaltyToggleEl.checked : false,
            delivery_mode: modeVal,
          }),
        });
        const qData = await res.json();
        if (res.ok) {
          lastServerQuote = qData;
          recalcCheckoutTotals();
        }
      } catch {}
    }

    // Saved address quick-fill
    document.querySelectorAll(".js-use-saved-addr").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("chkName").value = btn.dataset.name;
        document.getElementById("chkPhone").value = btn.dataset.phone;
        document.getElementById("chkAddress").value = btn.dataset.street;
        document.getElementById("chkCity").value = btn.dataset.city;
        document.getElementById("chkPostal").value = btn.dataset.postal;
        checkQuickCommerceServiceability();
        window.VeloraUI.toast("Delivery address filled.", "success");
      });
    });

    async function checkQuickCommerceServiceability() {
      const box = document.getElementById("chkServiceabilityBox");
      const pinInput = document.getElementById("chkPostal");
      const modeEl = document.getElementById("chkDeliveryMode");
      if (!box || !pinInput || !modeEl) return;

      const pin = pinInput.value.trim();
      const requireQuick = modeEl.value === "quick";
      if (!pin) {
        quickShippingOverride = null;
        box.style.background = "var(--surface-subtle)";
        box.style.color = "var(--muted)";
        box.textContent = "Enter your 6-digit Indian PIN code to check operational delivery availability.";
        recalcCheckoutTotals();
        return;
      }

      try {
        const res = await fetch(
          `/api/quick-commerce/serviceability?pincode=${encodeURIComponent(pin)}&require_quick=${requireQuick ? "1" : "0"}`
        );
        const data = await res.json();
        if (!res.ok || !data.serviceable || (requireQuick && !data.min_order_met)) {
          quickShippingOverride = null;
          box.style.background = "#FFF0F0";
          box.style.color = "var(--danger)";
          box.innerHTML = `<strong>${requireQuick ? "Quick Commerce Unavailable:" : "Zone Notice:"}</strong> ${window.VeloraUI.escapeHtml(data.reason || data.error || "Not serviceable")}`;
        } else {
          quickShippingOverride = requireQuick ? Number(data.delivery_fee || 0) : null;
          box.style.background = "#ECFDF5";
          box.style.color = "#065F46";
          const feeTxt = Number(data.delivery_fee || 0) === 0 ? "Free" : (window.VeloraCurrency ? window.VeloraCurrency.format(data.delivery_fee) : `₹${data.delivery_fee}`);
          box.innerHTML = `<strong>${window.VeloraUI.escapeHtml(data.fulfillment_center.name)}</strong> (${window.VeloraUI.escapeHtml(data.zone.zone_name)}) &middot; ${window.VeloraUI.escapeHtml(data.eta_label)} &middot; Delivery Fee: <strong>${feeTxt}</strong>`;
        }
      } catch {
        quickShippingOverride = null;
      }
      recalcCheckoutTotals();
    }

    const chkPostalEl = document.getElementById("chkPostal");
    const chkModeEl = document.getElementById("chkDeliveryMode");
    const chkStateEl = document.getElementById("chkState");
    if (chkPostalEl) chkPostalEl.addEventListener("change", () => { checkQuickCommerceServiceability(); refreshServerQuote(); });
    if (chkModeEl) chkModeEl.addEventListener("change", () => { checkQuickCommerceServiceability(); refreshServerQuote(); });
    if (chkStateEl) chkStateEl.addEventListener("change", refreshServerQuote);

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
          <strong class="js-price" data-inr="${Number(item.line_total).toFixed(2)}">${(window.VeloraCurrency ? window.VeloraCurrency.format(item.line_total) : "\u20B9" + item.line_total.toFixed(2))}</strong>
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
      checkQuickCommerceServiceability();
      refreshServerQuote();
      window.addEventListener("velora:currency-changed", () => {
        recalcCheckoutTotals();
        window.VeloraCurrency.refreshAllDomPrices();
      });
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
      refreshServerQuote();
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
        statusEl.innerHTML = `<span style="color:var(--success); font-weight:600;">${window.VeloraCurrency.format(giftCardCredit)} gift balance applied!</span>`;
      }
      recalcCheckoutTotals();
      refreshServerQuote();
    });

    window.addEventListener("velora:currency-changed", () => {
      recalcCheckoutTotals();
      window.VeloraCurrency.refreshAllDomPrices();
    });

    const loyaltyToggle = document.getElementById("chkUseLoyalty");
    if (loyaltyToggle) {
      loyaltyToggle.addEventListener("change", () => { recalcCheckoutTotals(); refreshServerQuote(); });
    }

    function getIdempotencyKey() {
      let key = sessionStorage.getItem("velora_rzp_idem_key");
      if (!key) {
        key = "vlr_" + Date.now() + "_" + Math.random().toString(36).slice(2, 10);
        sessionStorage.setItem("velora_rzp_idem_key", key);
      }
      return key;
    }

    const rzpConfigured = form.dataset.razorpayConfigured === "true";
    const paySelect = document.getElementById("chkPaymentMethod");
    const submitBtn = document.getElementById("placeOrderBtn");
    if (paySelect && !rzpConfigured && form.dataset.allowDemo === "true") {
      paySelect.value = "Demo Card";
    }
    if (submitBtn && paySelect) {
      const stepPayEl = document.getElementById("checkoutStepPay");
      const syncBtnLabel = () => {
        submitBtn.textContent = paySelect.value === "Razorpay" ? "Pay Securely with Razorpay" : "Place Order";
      };
      syncBtnLabel();
      paySelect.addEventListener("change", () => {
        syncBtnLabel();
        if (stepPayEl) stepPayEl.classList.add("is-active");
      });
      paySelect.addEventListener("focus", () => {
        if (stepPayEl) stepPayEl.classList.add("is-active");
      });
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
        shipping_state: document.getElementById("chkState") ? document.getElementById("chkState").value.trim() : "",
        postal_code: document.getElementById("chkPostal").value.trim(),
        delivery_date: document.getElementById("chkDeliveryDate").value,
        delivery_slot: document.getElementById("chkDeliverySlot").value,
        delivery_mode: document.getElementById("chkDeliveryMode") ? document.getElementById("chkDeliveryMode").value : "standard",
        idempotency_key: getIdempotencyKey(),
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

      if (payload.payment_method === "Razorpay") {
        btn.disabled = true;
        btn.textContent = "Initializing Razorpay...";
        try {
          payload.idempotency_key = getIdempotencyKey();
          const res = await fetch("/api/payments/razorpay/create-order", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await res.json();
          if (!res.ok) {
            errEl.textContent = data.error || "Unable to initialize Razorpay checkout.";
            btn.disabled = false;
            btn.textContent = "Pay Securely with Razorpay";
            return;
          }

          if (typeof window.Razorpay !== "function") {
            errEl.textContent = "Razorpay Checkout SDK could not be loaded. Check internet connection and try again.";
            btn.disabled = false;
            btn.textContent = "Pay Securely with Razorpay";
            return;
          }

          const options = {
            key: data.key_id,
            amount: data.amount_paise,
            currency: data.currency || "INR",
            name: "VELORA",
            description: `Order ${data.order_number}`,
            order_id: data.razorpay_order_id,
            prefill: data.prefill || {},
            theme: { color: "#FF7657" },
            modal: {
              ondismiss: async () => {
                await fetch("/api/payments/razorpay/failure", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    razorpay_order_id: data.razorpay_order_id,
                    cancelled: true,
                    code: "CHECKOUT_DISMISSED",
                    reason: "Payment cancelled by customer in Razorpay modal.",
                  }),
                });
                sessionStorage.removeItem("velora_rzp_idem_key");
                errEl.textContent = "Payment cancelled. Your cart items are still saved.";
                btn.disabled = false;
                btn.textContent = "Pay Securely with Razorpay";
              },
            },
            handler: async (rzpResponse) => {
              btn.disabled = true;
              btn.textContent = "Verifying Payment...";
              try {
                const vRes = await fetch("/api/payments/razorpay/verify", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    razorpay_order_id: rzpResponse.razorpay_order_id,
                    razorpay_payment_id: rzpResponse.razorpay_payment_id,
                    razorpay_signature: rzpResponse.razorpay_signature,
                  }),
                });
                const vData = await vRes.json();
                if (!vRes.ok) {
                  errEl.textContent = vData.error || "Payment verification failed.";
                  btn.disabled = false;
                  btn.textContent = "Pay Securely with Razorpay";
                  return;
                }
                sessionStorage.removeItem("velora_coupon_code");
                sessionStorage.removeItem("velora_rzp_idem_key");
                window.VeloraUI.updateCartBadge(0);
                window.location.href = `/order-success/${vData.order.id}`;
              } catch {
                errEl.textContent = "Network error while verifying payment.";
                btn.disabled = false;
                btn.textContent = "Pay Securely with Razorpay";
              }
            },
          };

          const rzp = new window.Razorpay(options);
          rzp.on("payment.failed", async (failEv) => {
            const errInfo = (failEv && failEv.error) || {};
            await fetch("/api/payments/razorpay/failure", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                razorpay_order_id: data.razorpay_order_id,
                cancelled: false,
                code: errInfo.code || "PAYMENT_FAILED",
                reason: errInfo.description || errInfo.reason || "Payment declined by gateway.",
              }),
            });
            sessionStorage.removeItem("velora_rzp_idem_key");
            errEl.textContent = errInfo.description || "Payment failed. Please try another payment method.";
            btn.disabled = false;
            btn.textContent = "Pay Securely with Razorpay";
          });
          rzp.open();
          return;
        } catch {
          errEl.textContent = "Network error while connecting to Razorpay.";
          btn.disabled = false;
          btn.textContent = "Pay Securely with Razorpay";
          return;
        }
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
        sessionStorage.removeItem("velora_rzp_idem_key");
        window.VeloraUI.updateCartBadge(0);
        // Redirect to dedicated 3D gift-box & confetti celebration page ONLY after DB commit succeeds
        window.location.href = `/order-success/${data.order.id}`;
      } catch {
        errEl.textContent = "Network error. Please try again.";
      } finally {
        btn.disabled = false;
        btn.textContent = paySelect && paySelect.value === "Razorpay" ? "Pay Securely with Razorpay" : "Place Order";
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initCartPage();
    initCheckoutPage();
  });
})();
