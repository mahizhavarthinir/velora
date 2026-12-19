(function () {
  // Attach session CSRF token automatically to same-origin mutating fetch() requests
  const _origFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const opts = init ? { ...init } : {};
    const method = String(opts.method || "GET").toUpperCase();
    const urlStr = typeof input === "string" ? input : (input && input.url) || "";
    const isSameOrigin = !/^https?:\/\//i.test(urlStr) || urlStr.startsWith(window.location.origin);
    if (isSameOrigin && !["GET", "HEAD", "OPTIONS", "TRACE"].includes(method)) {
      const csrfMeta = document.querySelector('meta[name="csrf-token"]');
      if (csrfMeta && csrfMeta.content) {
        const headers = new Headers(opts.headers || {});
        if (!headers.has("X-CSRF-Token")) {
          headers.set("X-CSRF-Token", csrfMeta.content);
        }
        opts.headers = headers;
      }
    }
    return _origFetch(input, opts);
  };

  const WISHLIST_KEY = "velora_wishlist_v1";
  const COMPARE_KEY = "velora_compare_v1";
  const CURRENCY_KEY = "velora_currency_pref";
  let serverWishlist = [];

  function getCurrency() {
    return (document.body.dataset.currency || "INR").toUpperCase() === "USD" ? "USD" : "INR";
  }

  function getFxRate() {
    const r = Number(document.body.dataset.fxUsd || 0.011);
    return Number.isFinite(r) && r > 0 ? r : 0.011;
  }

  function formatCurrency(inrAmount, signed = false) {
    const raw = Number(inrAmount) || 0;
    const absInr = Math.abs(raw);
    const prefix = raw < 0 ? "-" : (signed && raw > 0 ? "+" : "");
    if (getCurrency() === "USD") {
      const usdVal = Math.round((absInr * getFxRate() + Number.EPSILON) * 100) / 100;
      return `${prefix}$${usdVal.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }
    const roundedInr = Math.round((absInr + Number.EPSILON) * 100) / 100;
    const hasCents = Math.abs(roundedInr - Math.round(roundedInr)) > 0.001;
    const formatted = roundedInr.toLocaleString("en-IN", {
      minimumFractionDigits: hasCents ? 2 : 0,
      maximumFractionDigits: hasCents ? 2 : 0,
    });
    return `${prefix}\u20B9${formatted}`;
  }

  function refreshAllDomPrices() {
    document.querySelectorAll(".js-price[data-inr]").forEach((el) => {
      el.textContent = formatCurrency(Number(el.dataset.inr));
    });
    const sym = getCurrency() === "USD" ? "$" : "\u20B9";
    document.querySelectorAll(".js-currency-symbol").forEach((el) => {
      el.textContent = sym;
    });
  }

  async function setCurrency(code) {
    const res = await fetch("/api/currency", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ currency: code }),
    });
    const data = await res.json();
    if (!res.ok) {
      toast(data.error || "Unable to update currency.", "error");
      return;
    }
    document.body.dataset.currency = data.currency;
    document.body.dataset.fxUsd = String(data.rate || getFxRate());
    try { localStorage.setItem(CURRENCY_KEY, data.currency); } catch {}
    refreshAllDomPrices();
    syncWishlistUI();
    window.dispatchEvent(new CustomEvent("velora:currency-changed", { detail: data }));
    toast(`Currency switched to ${data.currency} (${data.source || "Live FX"}).`, "success");
  }

  window.VeloraCurrency = {
    getCurrency,
    getRate: getFxRate,
    format: formatCurrency,
    refreshAllDomPrices,
    setCurrency,
  };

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
                  <div style="font-size:0.84rem; color:var(--muted); margin:2px 0 6px;">${formatCurrency(item.price)}</div>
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
    const stockNum = Number(product.stock || 0);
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
        ? `<span class="price-original js-price" data-inr="${Number(comparePrice).toFixed(2)}">${formatCurrency(comparePrice)}</span>`
        : "";
    const ratingHtml =
      (product.is_rating_verified || Number(product.review_count || 0) > 0) && product.rating != null
        ? `<span class="star-icon">&#9733;</span><span>${Number(product.rating).toFixed(1)}</span><span>(${Number(product.review_count || 0)})</span>`
        : `<span style="color:var(--muted);">No reviews yet</span>`;
    const stockHtml = outOfStock
      ? `<span style="font-weight:600; color:var(--danger);">Sold Out</span>`
      : stockNum <= 5
        ? `<span style="font-weight:600; color:#D97706;">${stockNum} left</span>`
        : `<span style="font-weight:600; color:var(--success);">In Stock</span>`;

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
            <button
              type="button"
              class="quickview-toggle js-quick-view"
              title="Quick View"
              aria-label="Quick View ${escapeHtml(product.name)}"
              data-product-id="${product.id}"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
            </button>
          </div>
          <a href="/product/${product.id}">
            <img src="${escapeHtml(product.image)}" alt="${escapeHtml(product.name)}" class="product-card__image" loading="lazy" onerror="this.onerror=null;this.src='/static/images/prod-headphones.jpg';">
          </a>
        </div>
        <div class="product-card__body">
          <div class="product-card__category"><strong style="color:var(--charcoal);">${escapeHtml(product.brand || "VELORA")}</strong> &middot; ${escapeHtml(product.category)}</div>
          <h3 class="product-card__title">
            <a href="/product/${product.id}">${escapeHtml(product.name)}</a>
          </h3>
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:10px; font-size:0.8rem;">
            <div class="product-card__rating" style="margin:0;">${ratingHtml}</div>
            ${stockHtml}
          </div>
          <div class="product-card__footer">
            <div class="price-block">
              <span class="price-current js-price" data-inr="${Number(product.price).toFixed(2)}">${formatCurrency(product.price)}</span>
              ${originalPriceHtml}
            </div>
            <div style="display:flex; gap:6px;">
              <button type="button" class="btn btn--outline btn--sm js-quick-view" data-product-id="${product.id}">View</button>
              <button
                type="button"
                class="btn btn--primary btn--sm js-add-to-cart"
                data-product-id="${product.id}"
                ${outOfStock ? "disabled" : ""}
              >
                ${outOfStock ? "Sold Out" : "Add"}
              </button>
            </div>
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
    const currencySelect = document.getElementById("currencySelect");
    if (currencySelect) {
      currencySelect.value = getCurrency();
      currencySelect.addEventListener("change", () => setCurrency(currencySelect.value));
    }

    // Search drawer & Autocomplete & Recent Searches
    const RECENT_SEARCH_KEY = "velora_recent_searches_v1";
    const searchBtn = document.getElementById("searchToggleBtn");
    const searchDrawer = document.getElementById("searchDrawer");
    const globalSearchInput = document.getElementById("globalSearchInput");
    const globalSearchForm = document.getElementById("globalSearchForm");
    const autoBox = document.getElementById("searchAutocomplete");

    function getRecentSearches() {
      try {
        const parsed = JSON.parse(localStorage.getItem(RECENT_SEARCH_KEY) || "[]");
        return Array.isArray(parsed) ? parsed : [];
      } catch {
        return [];
      }
    }

    function saveRecentSearch(term) {
      const clean = String(term || "").trim();
      if (clean.length < 2) return;
      const list = [clean, ...getRecentSearches().filter((t) => t.toLowerCase() !== clean.toLowerCase())].slice(0, 6);
      try {
        localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(list));
      } catch {}
    }
    window.VeloraUI.saveRecentSearch = saveRecentSearch;

    function renderRecentSearches() {
      if (!autoBox) return;
      const recents = getRecentSearches();
      const popular = ["Smartwatch", "Skincare", "Headphones", "Grocery", "Laptop", "Fragrances"];
      let html = "";
      if (recents.length) {
        html += `<div class="autocomplete-section-label">Recent Searches</div>` +
          recents
            .map(
              (term) => `
            <a href="/shop?search=${encodeURIComponent(term)}" class="autocomplete-item">
              <span class="pill pill--new">Recent</span>
              <strong>${escapeHtml(term)}</strong>
            </a>`
            )
            .join("");
      }
      html += `<div class="autocomplete-section-label">Popular Searches</div>` +
        popular
          .slice(0, 4)
          .map(
            (term) => `
          <a href="/shop?search=${encodeURIComponent(term)}" class="autocomplete-item">
            <span class="pill pill--flash">Trending</span>
            <strong>${escapeHtml(term)}</strong>
          </a>`
          )
          .join("");
      autoBox.innerHTML = html;
      autoBox.classList.add("is-open");
    }

    if (searchBtn && searchDrawer) {
      searchBtn.addEventListener("click", () => {
        if (window.innerWidth >= 900 && globalSearchInput) {
          globalSearchInput.focus();
          renderRecentSearches();
          return;
        }
        searchDrawer.classList.toggle("is-open");
        if (searchDrawer.classList.contains("is-open") && globalSearchInput) {
          globalSearchInput.focus();
          renderRecentSearches();
        }
      });
    }

    if (globalSearchForm && globalSearchInput) {
      globalSearchForm.addEventListener("submit", () => {
        saveRecentSearch(globalSearchInput.value);
      });
      globalSearchInput.addEventListener("focus", () => {
        if (globalSearchInput.value.trim().length < 2) {
          renderRecentSearches();
        }
      });
    }

    let acTimer = null;
    if (globalSearchInput && autoBox) {
      globalSearchInput.addEventListener("input", () => {
        clearTimeout(acTimer);
        const q = globalSearchInput.value.trim();
        if (q.length < 2) {
          renderRecentSearches();
          return;
        }
        acTimer = setTimeout(async () => {
          try {
            const res = await fetch(`/api/products/autocomplete?q=${encodeURIComponent(q)}`);
            const data = await res.json();
            const items = data.suggestions || [];
            const cats = data.categories || [];
            const brands = data.brands || [];
            if (!items.length && !cats.length && !brands.length) {
              autoBox.innerHTML = `<div class="autocomplete-item" style="color:var(--muted);">No quick matches for "${escapeHtml(q)}" &mdash; press Enter to search full catalogue</div>`;
              autoBox.classList.add("is-open");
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
              brands
                .map(
                  (b) => `
                <a href="/shop?brand=${encodeURIComponent(b)}" class="autocomplete-item">
                  <span class="pill pill--flash">Brand</span>
                  <strong>${escapeHtml(b)}</strong>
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
                    <div style="font-size:0.78rem; color:var(--muted);">${escapeHtml(item.brand || "VELORA")} &middot; ${escapeHtml(item.category)}</div>
                  </div>
                  <strong style="color:var(--coral);">${formatCurrency(item.price)}</strong>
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

    // Phase 10B: Header Delivery PIN-code Selector
    const pinWrap = document.getElementById("headerPinWrap");
    const pinBtn = document.getElementById("headerPinBtn");
    const pinPopover = document.getElementById("headerPinPopover");
    const pinForm = document.getElementById("headerPinForm");
    const pinInput = document.getElementById("headerPinInput");
    const pinLabel = document.getElementById("headerPinLabel");
    const pinErr = document.getElementById("headerPinError");

    if (pinBtn && pinPopover && pinForm) {
      pinBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const open = pinPopover.classList.toggle("is-open");
        pinBtn.setAttribute("aria-expanded", String(open));
        if (open && pinInput) pinInput.focus();
      });

      document.addEventListener("click", (e) => {
        if (pinWrap && !pinWrap.contains(e.target)) {
          pinPopover.classList.remove("is-open");
          pinBtn.setAttribute("aria-expanded", "false");
        }
      });

      pinForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (pinErr) {
          pinErr.style.display = "none";
          pinErr.textContent = "";
        }
        const raw = pinInput ? pinInput.value.trim() : "";
        if (raw && !/^[1-9]\d{5}$/.test(raw)) {
          if (pinErr) {
            pinErr.textContent = "Enter a valid 6-digit Indian PIN (starts with 1-9, e.g. 560001).";
            pinErr.style.display = "block";
          }
          return;
        }
        try {
          const res = await fetch("/api/location/pincode", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ pincode: raw }),
          });
          const data = await res.json();
          if (!res.ok) {
            if (pinErr) {
              pinErr.textContent = data.error || "Invalid PIN code.";
              pinErr.style.display = "block";
            }
            return;
          }
          const saved = data.pincode || "";
          if (pinLabel) pinLabel.textContent = saved ? `Deliver to ${saved}` : "Set Delivery PIN";
          pinPopover.classList.remove("is-open");
          pinBtn.setAttribute("aria-expanded", "false");
          const suffix = saved ? (data.serviceable ? ` (${data.eta_label || "Serviceable"})` : ` — ${data.reason || "No zone configured"}`) : "";
          toast((data.message || "Delivery PIN saved.") + suffix, saved && !data.serviceable ? "default" : "success");
        } catch {
          if (pinErr) {
            pinErr.textContent = "Unable to save PIN right now.";
            pinErr.style.display = "block";
          }
        }
      });
    }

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

    // Phase 10C: Newsletter Subscription
    const nlForm = document.getElementById("newsletterForm");
    if (nlForm) {
      nlForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const emailInput = document.getElementById("newsletterEmail");
        const statusEl = document.getElementById("newsletterStatus");
        const btn = document.getElementById("newsletterSubmitBtn");
        if (statusEl) statusEl.textContent = "";
        const email = emailInput ? emailInput.value.trim() : "";
        if (!email) return;
        if (btn) btn.disabled = true;
        try {
          const res = await fetch("/api/newsletter/subscribe", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, source: "homepage" }),
          });
          const data = await res.json();
          if (statusEl) {
            statusEl.innerHTML = `<span style="color:${res.ok ? "var(--success)" : "var(--danger)"}; font-weight:600;">${escapeHtml(data.message || data.error || "")}</span>`;
          }
          if (res.ok && emailInput) emailInput.value = "";
        } catch {
          if (statusEl) statusEl.innerHTML = `<span style="color:var(--danger);">Unable to subscribe right now.</span>`;
        } finally {
          if (btn) btn.disabled = false;
        }
      });
    }

    // Mobile navigation toggle
    const mobileBtn = document.getElementById("mobileMenuBtn");
    const mobileNav = document.getElementById("mobileNav");
    if (mobileBtn && mobileNav) {
      mobileBtn.addEventListener("click", () => {
        const isOpen = mobileNav.classList.toggle("is-open");
        mobileBtn.setAttribute("aria-expanded", String(isOpen));
      });
    }

    // Universal safe Back button with same-origin referrer check and fallback URL
    document.querySelectorAll(".js-safe-back").forEach((btn) => {
      btn.addEventListener("click", () => {
        const fallback = btn.dataset.fallback || "/";
        try {
          if (window.history.length > 1 && document.referrer) {
            const ref = new URL(document.referrer);
            if (ref.origin === window.location.origin && ref.href !== window.location.href) {
              window.history.back();
              return;
            }
          }
        } catch (err) {
          // Safe fallback handled below
        }
        window.location.href = fallback;
      });
    });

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
              <a href="${escapeHtml(n.link)}" class="js-header-notif-link" data-id="${n.id}" style="display:block; padding:8px; border-radius:8px; margin-bottom:6px; background:${n.is_read ? "transparent" : "var(--peach-soft)"};">
                <strong style="display:block; color:var(--charcoal); font-size:0.84rem;">${escapeHtml(n.title)}</strong>
                <span style="display:block; font-size:0.78rem; color:var(--muted);">${escapeHtml(n.message)}</span>
                ${n.created_at ? `<span style="display:block; font-size:0.7rem; color:var(--muted); margin-top:2px;">${escapeHtml(new Date(n.created_at).toLocaleString())}</span>` : ""}
              </a>
            `
                )
                .join("")
            : `<p style="margin:8px 0;">No notifications yet.</p>`;
          body.querySelectorAll(".js-header-notif-link").forEach((el) => {
            el.addEventListener("click", async (evt) => {
              evt.preventDefault();
              try {
                await fetch(`/api/notifications/${el.dataset.id}/read`, { method: "POST" });
              } catch (_) {}
              window.location.href = el.getAttribute("href") || "/orders";
            });
          });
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

    // Quick View Modal logic
    const qvModal = document.getElementById("quickViewModal");
    const qvClose = document.getElementById("closeQuickViewBtn");
    function closeQuickView() {
      if (!qvModal) return;
      qvModal.classList.remove("is-open");
      qvModal.setAttribute("aria-hidden", "true");
    }
    if (qvClose && qvModal) {
      qvClose.addEventListener("click", closeQuickView);
      qvModal.addEventListener("click", (e) => {
        if (e.target === qvModal) closeQuickView();
      });
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && qvModal.classList.contains("is-open")) {
          closeQuickView();
        }
      });
    }

    document.addEventListener("click", async (e) => {
      const qvBtn = e.target.closest(".js-quick-view");
      if (qvBtn && qvModal) {
        const pid = Number(qvBtn.dataset.productId);
        const body = document.getElementById("quickViewBody");
        document.getElementById("qvTitle").textContent = "Loading...";
        body.innerHTML = `<div class="loader-wrap"><span class="spinner"></span><span>Loading details...</span></div>`;
        qvModal.classList.add("is-open");
        qvModal.setAttribute("aria-hidden", "false");
        try {
          const res = await fetch(`/api/products/${pid}`);
          const data = await res.json();
          if (!res.ok) {
            body.innerHTML = `<p style="color:var(--danger);">Could not load product.</p>`;
            return;
          }
          const p = data.product;
          document.getElementById("qvBrandCat").textContent = `${p.brand || "VELORA"} · ${p.category} · SKU: ${p.sku}`;
          document.getElementById("qvTitle").textContent = p.name;
          const specs = Object.entries(p.specifications || {}).slice(0, 4);
          body.innerHTML = `
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:18px; align-items:start;">
              <div>
                <img src="${escapeHtml(p.image)}" alt="${escapeHtml(p.name)}" id="qvMainImg" style="width:100%; aspect-ratio:1/1; object-fit:cover; border-radius:var(--radius-md); border:1px solid var(--border); background:var(--surface-subtle);">
                ${(p.gallery_images || []).length > 1 ? `
                  <div style="display:flex; gap:6px; margin-top:8px; overflow-x:auto;">
                    ${p.gallery_images.map((g, gi) => `<img src="${escapeHtml(g)}" onclick="document.getElementById('qvMainImg').src=this.src" style="width:48px; height:48px; border-radius:6px; object-fit:cover; cursor:pointer; border:1px solid var(--border);" alt="Angle ${gi + 1}">`).join("")}
                  </div>
                ` : ""}
              </div>
              <div>
                <div style="display:flex; align-items:baseline; gap:10px; margin-bottom:10px;">
                  <strong style="font-size:1.5rem; color:var(--charcoal);">${formatCurrency(p.price)}</strong>
                  ${p.original_price && p.original_price > p.price ? `<span class="price-original">${formatCurrency(p.original_price)}</span>` : ""}
                  ${p.discount_percent > 0 ? `<span class="pill pill--discount">${p.discount_percent}% OFF</span>` : ""}
                </div>
                <p style="font-size:0.88rem; color:var(--muted); margin:0 0 12px;">${escapeHtml(p.description)}</p>
                <div style="font-size:0.82rem; margin-bottom:10px; font-weight:600; color:${p.stock > 0 ? "var(--success)" : "var(--danger)"};">
                  ${p.stock > 0 ? `In Stock (${p.stock} available)` : "Out of Stock"}
                </div>
                ${specs.length ? `
                  <div style="background:var(--surface-subtle); padding:10px; border-radius:8px; font-size:0.8rem; margin-bottom:14px;">
                    ${specs.map(([k, v]) => `<div><span style="color:var(--muted);">${escapeHtml(k)}:</span> <strong>${escapeHtml(v)}</strong></div>`).join("")}
                  </div>
                ` : ""}
                <div style="display:flex; gap:10px; flex-wrap:wrap;">
                  <button type="button" class="btn btn--primary js-add-to-cart" data-product-id="${p.id}" ${p.stock <= 0 ? "disabled" : ""}>Add to Cart</button>
                  <a href="/product/${p.id}" class="btn btn--outline">View Full Details &rarr;</a>
                </div>
              </div>
            </div>
          `;
        } catch {
          body.innerHTML = `<p style="color:var(--danger);">Network error loading product.</p>`;
        }
        return;
      }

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
