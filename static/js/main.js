(function () {
  const WISHLIST_KEY = "velora_wishlist_v1";
  const COMPARE_KEY = "velora_compare_v1";
  let serverWishlist = [];

  function isAuthenticated() {
    return document.body.dataset.authenticated === "true";
  }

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

  function updateCartBadge(count, bounce = false) {
    const badge = document.getElementById("cartBadge");
    if (!badge) return;
    const num = Number(count) || 0;
    badge.textContent = String(num);
    badge.classList.toggle("is-empty", num <= 0);
    if (bounce) {
      const btn = document.getElementById("headerCartBtn");
      if (btn) {
        btn.classList.remove("is-bouncing");
        void btn.offsetWidth;
        btn.classList.add("is-bouncing");
      }
    }
  }

  function getLocalWishlist() {
    try {
      const raw = localStorage.getItem(WISHLIST_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveLocalWishlist(items) {
    try {
      localStorage.setItem(WISHLIST_KEY, JSON.stringify(items));
    } catch {
      // Ignore storage quota errors
    }
  }

  function getWishlistItems() {
    return isAuthenticated() ? serverWishlist : getLocalWishlist();
  }

  async function refreshWishlistFromServer() {
    if (!isAuthenticated()) {
      syncWishlistUI();
      return;
    }
    try {
      const localItems = getLocalWishlist();
      if (localItems.length > 0) {
        const syncRes = await fetch("/api/wishlist/sync", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product_ids: localItems.map((i) => i.id) }),
        });
        if (syncRes.ok) {
          const syncData = await syncRes.json();
          serverWishlist = syncData.items || [];
          localStorage.removeItem(WISHLIST_KEY);
          syncWishlistUI();
          return;
        }
      }
      const res = await fetch("/api/wishlist");
      if (res.ok) {
        const data = await res.json();
        serverWishlist = data.items || [];
      }
    } catch {
      // Keep fallback
    }
    syncWishlistUI();
  }

  function syncWishlistUI() {
    const items = getWishlistItems();
    const ids = new Set(items.map((item) => Number(item.product_id || item.id)));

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
          .map((item) => {
            const pid = item.product_id || item.id;
            return `
              <div style="display:flex; gap:12px; align-items:center; padding:12px 0; border-bottom:1px solid var(--border);">
                <img src="${escapeHtml(item.image)}" alt="" style="width:58px; height:58px; border-radius:8px; object-fit:cover; background:var(--surface-subtle);">
                <div style="flex:1; min-width:0;">
                  <a href="/product/${pid}" style="font-weight:600; font-size:0.9rem; color:var(--charcoal); display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${escapeHtml(item.name)}</a>
                  <div style="font-size:0.84rem; color:var(--muted); margin:2px 0 6px;">$${Number(item.price).toFixed(2)}</div>
                  <div style="display:flex; gap:8px;">
                    <button type="button" class="btn btn--primary btn--sm js-add-to-cart" data-product-id="${pid}">Quick Add</button>
                    <button type="button" class="btn btn--ghost btn--sm js-remove-wishlist" data-id="${pid}">Remove</button>
                  </div>
                </div>
              </div>
            `;
          })
          .join("");
      }
    }
  }

  // Product Compare Helpers
  function getCompareIds() {
    try {
      const parsed = JSON.parse(localStorage.getItem(COMPARE_KEY) || "[]");
      return Array.isArray(parsed) ? parsed.map(Number) : [];
    } catch {
      return [];
    }
  }

  function syncCompareUI() {
    const ids = getCompareIds();
    const idSet = new Set(ids);
    document.querySelectorAll("[data-compare-id]").forEach((btn) => {
      btn.classList.toggle("is-compared", idSet.has(Number(btn.dataset.compareId)));
    });
    const bar = document.getElementById("compareBar");
    const txt = document.getElementById("compareBarText");
    if (bar && txt) {
      bar.classList.toggle("is-visible", ids.length > 0);
      txt.textContent = `${ids.length} item${ids.length === 1 ? "" : "s"} selected to compare (max 3)`;
    }
  }

  function bindVoiceSearch(buttonEl, inputEl, onResult) {
    if (!buttonEl || !inputEl) return;
    buttonEl.addEventListener("click", () => {
      const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SpeechRecognition) {
        toast("Voice search is supported in Chrome / Edge browsers.", "error");
        return;
      }
      const recognition = new SpeechRecognition();
      recognition.lang = "en-US";
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;
      buttonEl.classList.add("is-listening");
      toast("Listening... speak a product name.");

      recognition.onresult = (event) => {
        const transcript = event.results[0][0].transcript;
        inputEl.value = transcript;
        if (onResult) onResult(transcript);
      };
      recognition.onerror = () => {
        toast("Could not capture voice input. Try typing instead.", "error");
      };
      recognition.onend = () => {
        buttonEl.classList.remove("is-listening");
      };
      recognition.start();
    });
  }

  function renderProductCard(product) {
    const outOfStock = Number(product.stock) <= 0;
    const flashHtml = !outOfStock && product.is_flash_sale ? `<span class="pill pill--flash">Flash Sale</span>` : "";
    const discountHtml =
      !outOfStock && product.discount_percent > 0
        ? `<span class="pill pill--discount">${product.discount_percent}% OFF</span>`
        : "";
    const oosHtml = outOfStock ? `<span class="pill pill--oos">Out of Stock</span>` : "";
    const newHtml = product.is_new_arrival ? `<span class="pill pill--new">New</span>` : "";
    const comparePrice = product.is_flash_sale ? product.base_price : product.original_price;
    const originalPriceHtml =
      comparePrice && Number(comparePrice) > Number(product.price)
        ? `<span class="price-original">$${Number(comparePrice).toFixed(2)}</span>`
        : "";

    return `
      <article class="product-card" data-product-id="${product.id}">
        <div class="product-card__media">
          <div class="product-card__badges">
            ${oosHtml}${flashHtml}${discountHtml}${newHtml}
          </div>
          <div class="card-float-actions">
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
            <button
              type="button"
              class="compare-toggle"
              title="Compare product"
              aria-label="Compare ${escapeHtml(product.name)}"
              data-compare-id="${product.id}"
              data-compare-name="${escapeHtml(product.name)}"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/></svg>
            </button>
          </div>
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
              ${outOfStock ? "Sold Out" : "Quick Add"}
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
    syncCompareUI,
    bindVoiceSearch,
    renderProductCard,
  };

  document.addEventListener("DOMContentLoaded", () => {
    // Search drawer & Autocomplete
    const searchBtn = document.getElementById("searchToggleBtn");
    const searchDrawer = document.getElementById("searchDrawer");
    const globalSearchInput = document.getElementById("globalSearchInput");
    const autoBox = document.getElementById("searchAutocomplete");

    if (searchBtn && searchDrawer) {
      searchBtn.addEventListener("click", () => {
        searchDrawer.classList.toggle("is-open");
        if (searchDrawer.classList.contains("is-open") && globalSearchInput) {
          globalSearchInput.focus();
        }
      });
    }

    let acTimer = null;
    if (globalSearchInput && autoBox) {
      globalSearchInput.addEventListener("input", () => {
        clearTimeout(acTimer);
        const q = globalSearchInput.value.trim();
        if (q.length < 2) {
          autoBox.classList.remove("is-open");
          autoBox.innerHTML = "";
          return;
        }
        acTimer = setTimeout(async () => {
          try {
            const res = await fetch(`/api/products/autocomplete?q=${encodeURIComponent(q)}`);
            const data = await res.json();
            const items = data.suggestions || [];
            const cats = data.categories || [];
            if (!items.length && !cats.length) {
              autoBox.classList.remove("is-open");
              return;
            }
            autoBox.innerHTML =
              cats
                .map(
                  (c) => `
                <a href="/shop?category=${encodeURIComponent(c)}" class="autocomplete-item">
                  <span class="pill pill--new">Category</span>
                  <strong>${escapeHtml(c)}</strong>
                </a>
              `
                )
                .join("") +
              items
                .map(
                  (item) => `
                <a href="/product/${item.id}" class="autocomplete-item">
                  <img src="${escapeHtml(item.image)}" alt="">
                  <div style="flex:1;">
                    <div style="font-weight:700; font-size:0.9rem;">${escapeHtml(item.name)}</div>
                    <div style="font-size:0.78rem; color:var(--muted);">${escapeHtml(item.category)}</div>
                  </div>
                  <strong style="color:var(--coral);">$${Number(item.price).toFixed(2)}</strong>
                </a>
              `
                )
                .join("");
            autoBox.classList.add("is-open");
          } catch {
            autoBox.classList.remove("is-open");
          }
        }, 200);
      });

      document.addEventListener("click", (e) => {
        if (!autoBox.contains(e.target) && e.target !== globalSearchInput) {
          autoBox.classList.remove("is-open");
        }
      });
    }

    // Global Voice Search
    const voiceBtn = document.getElementById("voiceSearchBtn");
    bindVoiceSearch(voiceBtn, globalSearchInput, (transcript) => {
      window.location.href = `/shop?search=${encodeURIComponent(transcript)}`;
    });

    // Flash Sale Countdown Timer
    const countdownEl = document.getElementById("flashCountdown");
    if (countdownEl && countdownEl.dataset.end) {
      const endMs = Date.parse(countdownEl.dataset.end);
      if (!Number.isNaN(endMs)) {
        const updateTimer = () => {
          const diff = Math.max(0, endMs - Date.now());
          const hrs = Math.floor(diff / 3600000);
          const mins = Math.floor((diff % 3600000) / 60000);
          const secs = Math.floor((diff % 60000) / 1000);
          const hEl = document.getElementById("cdHours");
          const mEl = document.getElementById("cdMins");
          const sEl = document.getElementById("cdSecs");
          if (hEl) hEl.textContent = String(hrs).padStart(2, "0");
          if (mEl) mEl.textContent = String(mins).padStart(2, "0");
          if (sEl) sEl.textContent = String(secs).padStart(2, "0");
        };
        updateTimer();
        setInterval(updateTimer, 1000);
      }
    }

    // Mobile navigation toggle
    const mobileBtn = document.getElementById("mobileMenuBtn");
    const mobileNav = document.getElementById("mobileNav");
    if (mobileBtn && mobileNav) {
      mobileBtn.addEventListener("click", () => {
        mobileNav.classList.toggle("is-open");
      });
    }

    // Account & Notification Dropdowns
    const accountBtn = document.getElementById("accountMenuBtn");
    const accountDropdown = document.getElementById("accountDropdown");
    const notifBtn = document.getElementById("notifMenuBtn");
    const notifDropdown = document.getElementById("notifDropdown");

    if (accountBtn && accountDropdown) {
      accountBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (notifDropdown) notifDropdown.classList.remove("is-open");
        const open = accountDropdown.classList.toggle("is-open");
        accountBtn.setAttribute("aria-expanded", String(open));
      });
    }

    if (notifBtn && notifDropdown) {
      notifBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        if (accountDropdown) accountDropdown.classList.remove("is-open");
        const open = notifDropdown.classList.toggle("is-open");
        if (open && isAuthenticated()) {
          const res = await fetch("/api/notifications");
          const data = await res.json();
          const body = document.getElementById("notifListBody");
          const list = data.notifications || [];
          body.innerHTML = list.length
            ? list
                .map(
                  (n) => `
              <a href="${escapeHtml(n.link)}" style="display:block; padding:8px; border-radius:8px; margin-bottom:6px; background:${n.is_read ? "transparent" : "var(--peach-soft)"};">
                <strong style="display:block; color:var(--charcoal); font-size:0.84rem;">${escapeHtml(n.title)}</strong>
                <span style="font-size:0.78rem; color:var(--muted);">${escapeHtml(n.message)}</span>
              </a>
            `
                )
                .join("")
            : `<p style="margin:8px 0;">No notifications yet.</p>`;
        }
      });

      const markReadBtn = document.getElementById("markNotifsReadBtn");
      if (markReadBtn) {
        markReadBtn.addEventListener("click", async () => {
          await fetch("/api/notifications/read", { method: "POST" });
          const badge = document.getElementById("notifBadge");
          if (badge) {
            badge.textContent = "0";
            badge.classList.add("is-empty");
          }
          toast("Notifications marked as read.");
        });
      }
    }

    document.addEventListener("click", (e) => {
      if (accountDropdown && !accountDropdown.contains(e.target) && e.target !== accountBtn) {
        accountDropdown.classList.remove("is-open");
      }
      if (notifDropdown && !notifDropdown.contains(e.target) && e.target !== notifBtn) {
        notifDropdown.classList.remove("is-open");
      }
    });

    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async () => {
        await fetch("/api/logout", { method: "POST" });
        window.location.href = "/";
      });
    }

    // Wishlist drawer & click delegation
    const wishlistDrawer = document.getElementById("wishlistDrawer");
    const wishlistOpenBtn = document.getElementById("wishlistOpenBtn");
    const wishlistCloseBtn = document.getElementById("wishlistCloseBtn");
    if (wishlistOpenBtn && wishlistDrawer) {
      wishlistOpenBtn.addEventListener("click", () => {
        refreshWishlistFromServer();
        wishlistDrawer.classList.add("is-open");
      });
    }
    if (wishlistCloseBtn && wishlistDrawer) {
      wishlistCloseBtn.addEventListener("click", () => wishlistDrawer.classList.remove("is-open"));
      wishlistDrawer.addEventListener("click", (e) => {
        if (e.target === wishlistDrawer) wishlistDrawer.classList.remove("is-open");
      });
    }

    // Compare Clear
    const compareClearBtn = document.getElementById("compareClearBtn");
    if (compareClearBtn) {
      compareClearBtn.addEventListener("click", () => {
        localStorage.removeItem(COMPARE_KEY);
        syncCompareUI();
      });
    }

    document.addEventListener("click", async (e) => {
      const wishBtn = e.target.closest("[data-wishlist-id]");
      if (wishBtn) {
        const id = Number(wishBtn.dataset.wishlistId);
        if (isAuthenticated()) {
          const res = await fetch("/api/wishlist", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ product_id: id }),
          });
          const data = await res.json();
          if (res.ok) {
            serverWishlist = data.items || [];
            toast(data.saved ? "Saved to your wishlist." : "Removed from wishlist.", data.saved ? "success" : "default");
            syncWishlistUI();
          }
        } else {
          const items = getLocalWishlist();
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
          saveLocalWishlist(items);
          syncWishlistUI();
        }
        return;
      }

      const removeWishBtn = e.target.closest(".js-remove-wishlist");
      if (removeWishBtn) {
        const id = Number(removeWishBtn.dataset.id);
        if (isAuthenticated()) {
          const res = await fetch(`/api/wishlist/${id}`, { method: "DELETE" });
          if (res.ok) {
            const data = await res.json();
            serverWishlist = data.items || [];
          }
        } else {
          saveLocalWishlist(getLocalWishlist().filter((i) => Number(i.id) !== id));
        }
        syncWishlistUI();
        return;
      }

      const cmpBtn = e.target.closest("[data-compare-id]");
      if (cmpBtn) {
        const id = Number(cmpBtn.dataset.compareId);
        let ids = getCompareIds();
        if (ids.includes(id)) {
          ids = ids.filter((x) => x !== id);
        } else {
          if (ids.length >= 3) {
            toast("You can compare up to 3 products at once.", "error");
            return;
          }
          ids.push(id);
          toast("Added to comparison bar.", "success");
        }
        localStorage.setItem(COMPARE_KEY, JSON.stringify(ids));
        syncCompareUI();
      }
    });

    refreshWishlistFromServer();
    syncCompareUI();
  });
})();
