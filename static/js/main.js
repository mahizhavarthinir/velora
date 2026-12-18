(function () {
  const WISHLIST_KEY = "velora_wishlist_v1";

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(message, type = "default") {
    const stack = document.getElementById("toastStack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast ${type === "success" ? "toast--success" : type === "error" ? "toast--error" : ""}`;
    el.innerHTML = `<span>${escapeHtml(message)}</span>`;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(6px)";
      el.style.transition = "all 0.2s ease";
      setTimeout(() => el.remove(), 220);
    }, 3200);
  }

  function updateCartBadge(count) {
    const badge = document.getElementById("cartBadge");
    if (!badge) return;
    const num = Number(count) || 0;
    badge.textContent = String(num);
    badge.classList.toggle("is-empty", num <= 0);
  }

  function getWishlist() {
    try {
      const raw = localStorage.getItem(WISHLIST_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveWishlist(items) {
    try {
      localStorage.setItem(WISHLIST_KEY, JSON.stringify(items));
    } catch {
      // Ignore storage quota issues
    }
  }

  function syncWishlistUI() {
    const items = getWishlist();
    const ids = new Set(items.map((item) => Number(item.id)));

    const badge = document.getElementById("wishlistBadge");
    if (badge) {
      badge.textContent = String(items.length);
      badge.classList.toggle("is-empty", items.length === 0);
    }

    document.querySelectorAll("[data-wishlist-id]").forEach((btn) => {
      const id = Number(btn.dataset.wishlistId);
      const isSaved = ids.has(id);
      btn.classList.toggle("is-saved", isSaved);
      if (btn.classList.contains("wishlist-toggle-btn")) {
        btn.textContent = isSaved ? "Saved" : "Save";
      }
    });

    const drawerBody = document.getElementById("wishlistDrawerBody");
    if (drawerBody) {
      if (items.length === 0) {
        drawerBody.innerHTML = `
          <div style="text-align:center; padding:48px 12px; color:var(--muted);">
            <p style="margin:0 0 14px;">Your wishlist is empty.</p>
            <a href="/shop" class="btn btn--outline btn--sm">Browse Collection</a>
          </div>
        `;
      } else {
        drawerBody.innerHTML = items
          .map(
            (item) => `
          <div style="display:flex; gap:12px; align-items:center; padding:12px 0; border-bottom:1px solid var(--border);">
            <img src="${escapeHtml(item.image)}" alt="" style="width:58px; height:58px; border-radius:8px; object-fit:cover; background:var(--surface-subtle);">
            <div style="flex:1; min-width:0;">
              <a href="/product/${item.id}" style="font-weight:600; font-size:0.9rem; color:var(--navy); display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${escapeHtml(item.name)}</a>
              <div style="font-size:0.84rem; color:var(--muted); margin:2px 0 6px;">$${Number(item.price).toFixed(2)}</div>
              <div style="display:flex; gap:8px;">
                <button type="button" class="btn btn--primary btn--sm js-add-to-cart" data-product-id="${item.id}">Add to Cart</button>
                <button type="button" class="btn btn--ghost btn--sm js-remove-wishlist" data-id="${item.id}">Remove</button>
              </div>
            </div>
          </div>
        `
          )
          .join("");
      }
    }
  }

  function renderProductCard(product) {
    const outOfStock = Number(product.stock) <= 0;
    const discountHtml =
      !outOfStock && product.discount_percent > 0
        ? `<span class="pill pill--discount">${product.discount_percent}% OFF</span>`
        : "";
    const oosHtml = outOfStock ? `<span class="pill pill--oos">Out of Stock</span>` : "";
    const newHtml = product.is_new_arrival ? `<span class="pill pill--new">New</span>` : "";
    const originalPriceHtml = product.original_price
      ? `<span class="price-original">$${Number(product.original_price).toFixed(2)}</span>`
      : "";

    return `
      <article class="product-card" data-product-id="${product.id}">
        <div class="product-card__media">
          <div class="product-card__badges">
            ${oosHtml}${discountHtml}${newHtml}
          </div>
          <button
            type="button"
            class="wishlist-toggle"
            aria-label="Save ${escapeHtml(product.name)} to wishlist"
            data-wishlist-id="${product.id}"
            data-wishlist-name="${escapeHtml(product.name)}"
            data-wishlist-price="${Number(product.price).toFixed(2)}"
            data-wishlist-image="${escapeHtml(product.image)}"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>
          </button>
          <a href="/product/${product.id}">
            <img src="${escapeHtml(product.image)}" alt="${escapeHtml(product.name)}" class="product-card__image" loading="lazy">
          </a>
        </div>
        <div class="product-card__body">
          <div class="product-card__category">${escapeHtml(product.category)}</div>
          <h3 class="product-card__title">
            <a href="/product/${product.id}">${escapeHtml(product.name)}</a>
          </h3>
          <div class="product-card__rating">
            <span class="star-icon">&#9733;</span>
            <span>${Number(product.rating || 4.8).toFixed(1)}</span>
            <span>(${Number(product.review_count || 0)})</span>
          </div>
          <div class="product-card__footer">
            <div class="price-block">
              <span class="price-current">$${Number(product.price).toFixed(2)}</span>
              ${originalPriceHtml}
            </div>
            <button
              type="button"
              class="btn btn--primary btn--sm js-add-to-cart"
              data-product-id="${product.id}"
              ${outOfStock ? "disabled" : ""}
            >
              ${outOfStock ? "Sold Out" : "Add to Cart"}
            </button>
          </div>
        </div>
      </article>
    `;
  }

  window.VeloraUI = {
    escapeHtml,
    toast,
    updateCartBadge,
    syncWishlistUI,
    renderProductCard,
  };

  document.addEventListener("DOMContentLoaded", () => {
    // Search drawer toggle
    const searchBtn = document.getElementById("searchToggleBtn");
    const searchDrawer = document.getElementById("searchDrawer");
    if (searchBtn && searchDrawer) {
      searchBtn.addEventListener("click", () => {
        searchDrawer.classList.toggle("is-open");
        const input = searchDrawer.querySelector("input");
        if (searchDrawer.classList.contains("is-open") && input) {
          input.focus();
        }
      });
    }

    // Mobile navigation toggle
    const mobileBtn = document.getElementById("mobileMenuBtn");
    const mobileNav = document.getElementById("mobileNav");
    if (mobileBtn && mobileNav) {
      mobileBtn.addEventListener("click", () => {
        mobileNav.classList.toggle("is-open");
      });
    }

    // Account dropdown
    const accountBtn = document.getElementById("accountMenuBtn");
    const accountDropdown = document.getElementById("accountDropdown");
    if (accountBtn && accountDropdown) {
      accountBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const open = accountDropdown.classList.toggle("is-open");
        accountBtn.setAttribute("aria-expanded", String(open));
      });
      document.addEventListener("click", (e) => {
        if (!accountDropdown.contains(e.target) && e.target !== accountBtn) {
          accountDropdown.classList.remove("is-open");
          accountBtn.setAttribute("aria-expanded", "false");
        }
      });
    }

    // Logout action
    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async () => {
        await fetch("/api/logout", { method: "POST" });
        window.location.href = "/";
      });
    }

    // Wishlist drawer & buttons
    const wishlistDrawer = document.getElementById("wishlistDrawer");
    const wishlistOpenBtn = document.getElementById("wishlistOpenBtn");
    const wishlistCloseBtn = document.getElementById("wishlistCloseBtn");
    if (wishlistOpenBtn && wishlistDrawer) {
      wishlistOpenBtn.addEventListener("click", () => {
        syncWishlistUI();
        wishlistDrawer.classList.add("is-open");
      });
    }
    if (wishlistCloseBtn && wishlistDrawer) {
      wishlistCloseBtn.addEventListener("click", () => wishlistDrawer.classList.remove("is-open"));
      wishlistDrawer.addEventListener("click", (e) => {
        if (e.target === wishlistDrawer) wishlistDrawer.classList.remove("is-open");
      });
    }

    document.addEventListener("click", (e) => {
      const wishBtn = e.target.closest("[data-wishlist-id]");
      if (wishBtn) {
        const id = Number(wishBtn.dataset.wishlistId);
        const items = getWishlist();
        const idx = items.findIndex((i) => Number(i.id) === id);
        if (idx >= 0) {
          items.splice(idx, 1);
          toast("Removed from wishlist.");
        } else {
          items.push({
            id,
            name: wishBtn.dataset.wishlistName,
            price: Number(wishBtn.dataset.wishlistPrice),
            image: wishBtn.dataset.wishlistImage,
          });
          toast("Saved to wishlist.", "success");
        }
        saveWishlist(items);
        syncWishlistUI();
        return;
      }

      const removeWishBtn = e.target.closest(".js-remove-wishlist");
      if (removeWishBtn) {
        const id = Number(removeWishBtn.dataset.id);
        const items = getWishlist().filter((i) => Number(i.id) !== id);
        saveWishlist(items);
        syncWishlistUI();
      }
    });

    syncWishlistUI();
  });
})();
