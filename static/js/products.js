(function () {
  function initShopCatalogue() {
    const gridEl = document.getElementById("shopGrid");
    if (!gridEl) return;

    const loadingEl = document.getElementById("shopLoading");
    const emptyEl = document.getElementById("shopEmptyState");
    const countEl = document.getElementById("resultsCount");
    const paginationEl = document.getElementById("shopPagination");
    const searchInput = document.getElementById("shopSearchInput");
    const sortSelect = document.getElementById("sortSelect");
    const minPriceInput = document.getElementById("minPriceInput");
    const maxPriceInput = document.getElementById("maxPriceInput");
    const inStockCheckbox = document.getElementById("inStockCheckbox");
    const newArrivalCheckbox = document.getElementById("newArrivalCheckbox");
    const flashSaleCheckbox = document.getElementById("flashSaleCheckbox");
    const catButtons = document.querySelectorAll("#categoryFilterList .filter-chip");

    const params = new URLSearchParams(window.location.search);
    const state = {
      search: params.get("search") || "",
      category: params.get("category") || "",
      subcategory: params.get("subcategory") || "",
      min_price: params.get("min_price") || "",
      max_price: params.get("max_price") || "",
      sort: params.get("sort") || "newest",
      in_stock: params.get("in_stock") === "true",
      new_arrival: params.get("new_arrival") === "true",
      flash_sale: params.get("flash_sale") === "true",
      page: Number(params.get("page")) || 1,
      per_page: 9,
    };

    searchInput.value = state.search;
    sortSelect.value = state.sort;
    minPriceInput.value = state.min_price;
    maxPriceInput.value = state.max_price;
    inStockCheckbox.checked = state.in_stock;
    newArrivalCheckbox.checked = state.new_arrival;
    if (flashSaleCheckbox) flashSaleCheckbox.checked = state.flash_sale;
    catButtons.forEach((btn) => {
      btn.classList.toggle(
        "is-active",
        (btn.dataset.category || "").toLowerCase() === state.category.toLowerCase()
      );
    });

    const shopVoiceBtn = document.getElementById("shopVoiceBtn");
    if (shopVoiceBtn && window.VeloraUI.bindVoiceSearch) {
      window.VeloraUI.bindVoiceSearch(shopVoiceBtn, searchInput, (text) => {
        state.search = text.trim();
        state.page = 1;
        loadProducts();
      });
    }

    async function loadProducts() {
      loadingEl.style.display = "grid";
      gridEl.style.display = "none";
      emptyEl.style.display = "none";

      const query = new URLSearchParams();
      if (state.search) query.set("search", state.search);
      if (state.category) query.set("category", state.category);
      if (state.subcategory) query.set("subcategory", state.subcategory);
      if (state.min_price) query.set("min_price", state.min_price);
      if (state.max_price) query.set("max_price", state.max_price);
      if (state.sort) query.set("sort", state.sort);
      if (state.in_stock) query.set("in_stock", "true");
      if (state.new_arrival) query.set("new_arrival", "true");
      if (state.flash_sale) query.set("flash_sale", "true");
      query.set("page", String(state.page));
      query.set("per_page", String(state.per_page));

      window.history.replaceState(null, "", `${window.location.pathname}?${query.toString()}`);

      try {
        const res = await fetch(`/api/products?${query.toString()}`);
        const data = await res.json();
        loadingEl.style.display = "none";

        const products = data.products || [];
        const pg = data.pagination || { page: 1, pages: 1, total: 0 };
        countEl.textContent = `${pg.total} product${pg.total === 1 ? "" : "s"} found`;

        if (products.length === 0) {
          emptyEl.style.display = "block";
          paginationEl.innerHTML = "";
          return;
        }

        gridEl.style.display = "grid";
        gridEl.innerHTML = products.map((p) => window.VeloraUI.renderProductCard(p)).join("");
        window.VeloraUI.syncWishlistUI();
        window.VeloraUI.syncCompareUI();
        renderPagination(pg);
      } catch {
        loadingEl.style.display = "none";
        window.VeloraUI.toast("Unable to load catalogue.", "error");
      }
    }

    function renderPagination(pg) {
      if (pg.pages <= 1) {
        paginationEl.innerHTML = "";
        return;
      }
      let html = `<button type="button" class="btn btn--outline btn--sm" data-page="${pg.page - 1}" ${!pg.has_prev ? "disabled" : ""}>Previous</button>`;
      for (let i = 1; i <= pg.pages; i++) {
        html += `<button type="button" class="btn btn--sm ${i === pg.page ? "btn--primary" : "btn--outline"}" data-page="${i}">${i}</button>`;
      }
      html += `<button type="button" class="btn btn--outline btn--sm" data-page="${pg.page + 1}" ${!pg.has_next ? "disabled" : ""}>Next</button>`;
      paginationEl.innerHTML = html;
    }

    function resetAllFilters() {
      state.search = "";
      state.category = "";
      state.subcategory = "";
      state.min_price = "";
      state.max_price = "";
      state.sort = "newest";
      state.in_stock = false;
      state.new_arrival = false;
      state.flash_sale = false;
      state.page = 1;

      searchInput.value = "";
      sortSelect.value = "newest";
      minPriceInput.value = "";
      maxPriceInput.value = "";
      inStockCheckbox.checked = false;
      newArrivalCheckbox.checked = false;
      if (flashSaleCheckbox) flashSaleCheckbox.checked = false;
      catButtons.forEach((btn) => btn.classList.toggle("is-active", btn.dataset.category === ""));
      loadProducts();
    }

    catButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        catButtons.forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        state.category = btn.dataset.category || "";
        state.subcategory = "";
        state.page = 1;
        loadProducts();
      });
    });

    document.getElementById("shopSearchForm").addEventListener("submit", (e) => {
      e.preventDefault();
      state.search = searchInput.value.trim();
      state.page = 1;
      loadProducts();
    });

    sortSelect.addEventListener("change", () => {
      state.sort = sortSelect.value;
      state.page = 1;
      loadProducts();
    });

    document.getElementById("applyPriceBtn").addEventListener("click", () => {
      state.min_price = minPriceInput.value.trim();
      state.max_price = maxPriceInput.value.trim();
      state.page = 1;
      loadProducts();
    });

    inStockCheckbox.addEventListener("change", () => {
      state.in_stock = inStockCheckbox.checked;
      state.page = 1;
      loadProducts();
    });

    newArrivalCheckbox.addEventListener("change", () => {
      state.new_arrival = newArrivalCheckbox.checked;
      state.page = 1;
      loadProducts();
    });

    if (flashSaleCheckbox) {
      flashSaleCheckbox.addEventListener("change", () => {
        state.flash_sale = flashSaleCheckbox.checked;
        state.page = 1;
        loadProducts();
      });
    }

    document.getElementById("resetFiltersBtn").addEventListener("click", resetAllFilters);
    document.getElementById("emptyResetBtn").addEventListener("click", resetAllFilters);

    paginationEl.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-page]");
      if (!btn || btn.disabled) return;
      state.page = Number(btn.dataset.page);
      loadProducts();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    loadProducts();
  }

  function initProductDetails() {
    const addBtn = document.getElementById("detailAddToCartBtn");
    if (!addBtn) return;

    const buyNowBtn = document.getElementById("detailBuyNowBtn");
    const qtyInput = document.getElementById("detailQtyInput");
    const minusBtn = document.getElementById("detailQtyMinus");
    const plusBtn = document.getElementById("detailQtyPlus");
    const maxStock = Number(addBtn.dataset.maxStock || 0);

    // Gallery Thumbnails & Interactive Zoom
    const mainImg = document.getElementById("mainGalleryImage");
    const zoomBox = document.getElementById("zoomContainer");
    document.querySelectorAll(".gallery-thumb").forEach((thumb) => {
      thumb.addEventListener("click", () => {
        document.querySelectorAll(".gallery-thumb").forEach((t) => t.classList.remove("is-active"));
        thumb.classList.add("is-active");
        if (mainImg) mainImg.src = thumb.dataset.img;
      });
    });

    if (zoomBox && mainImg) {
      zoomBox.addEventListener("mousemove", (e) => {
        const rect = zoomBox.getBoundingClientRect();
        const x = ((e.clientX - rect.left) / rect.width) * 100;
        const y = ((e.clientY - rect.top) / rect.height) * 100;
        mainImg.style.transformOrigin = `${x}% ${y}%`;
        mainImg.style.transform = "scale(1.65)";
      });
      zoomBox.addEventListener("mouseleave", () => {
        mainImg.style.transformOrigin = "center center";
        mainImg.style.transform = "scale(1)";
      });
    }

    // Color & Size Variant Selection
    let selectedColor = document.getElementById("selectedColorLabel")?.textContent || "Signature";
    let selectedSize = document.getElementById("selectedSizeLabel")?.textContent || "Standard";

    document.querySelectorAll("#colorChips .variant-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.querySelectorAll("#colorChips .variant-chip").forEach((c) => c.classList.remove("is-selected"));
        chip.classList.add("is-selected");
        selectedColor = chip.dataset.color;
        document.getElementById("selectedColorLabel").textContent = selectedColor;
      });
    });

    document.querySelectorAll("#sizeChips .variant-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.querySelectorAll("#sizeChips .variant-chip").forEach((c) => c.classList.remove("is-selected"));
        chip.classList.add("is-selected");
        selectedSize = chip.dataset.size;
        document.getElementById("selectedSizeLabel").textContent = selectedSize;
      });
    });

    function getVariantString() {
      return `${selectedColor} / ${selectedSize}`;
    }

    function clampQty(val) {
      if (maxStock <= 0) return 1;
      return Math.max(1, Math.min(maxStock, Number(val) || 1));
    }

    minusBtn.addEventListener("click", () => {
      qtyInput.value = String(clampQty(Number(qtyInput.value) - 1));
    });
    plusBtn.addEventListener("click", () => {
      qtyInput.value = String(clampQty(Number(qtyInput.value) + 1));
    });
    qtyInput.addEventListener("change", () => {
      qtyInput.value = String(clampQty(qtyInput.value));
    });

    addBtn.addEventListener("click", async () => {
      if (maxStock <= 0) {
        window.VeloraUI.toast("This product is currently out of stock.", "error");
        return;
      }
      await window.VeloraCart.addToCart(addBtn.dataset.productId, clampQty(qtyInput.value), addBtn, getVariantString());
    });

    if (buyNowBtn) {
      buyNowBtn.addEventListener("click", async () => {
        if (maxStock <= 0) {
          window.VeloraUI.toast("This product is currently out of stock.", "error");
          return;
        }
        await window.VeloraCart.addToCart(
          buyNowBtn.dataset.productId,
          clampQty(qtyInput.value),
          buyNowBtn,
          getVariantString(),
          "/checkout"
        );
      });
    }

    // PIN Code Delivery Checker
    const pinBtn = document.getElementById("checkPincodeBtn");
    const pinInput = document.getElementById("pincodeInput");
    const pinResult = document.getElementById("pincodeResult");
    if (pinBtn && pinInput && pinResult) {
      pinBtn.addEventListener("click", async () => {
        const pin = pinInput.value.trim();
        const res = await fetch(`/api/delivery/check?pincode=${encodeURIComponent(pin)}`);
        const data = await res.json();
        if (!res.ok) {
          pinResult.innerHTML = `<span style="color:var(--danger);">${window.VeloraUI.escapeHtml(data.error)}</span>`;
          return;
        }
        pinResult.innerHTML = `<span style="color:var(--success); font-weight:600;">&#10003; ${window.VeloraUI.escapeHtml(data.message)}</span>`;
      });
    }

    // Frequently Bought Together Bundle
    const bundleBtn = document.getElementById("addBundleBtn");
    if (bundleBtn) {
      bundleBtn.addEventListener("click", async () => {
        const ids = bundleBtn.dataset.bundleIds.split(",").map(Number);
        const res = await fetch("/api/cart/bundle", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product_ids: ids }),
        });
        const data = await res.json();
        if (!res.ok) {
          window.VeloraUI.toast(data.error || "Unable to add bundle.", "error");
          return;
        }
        window.VeloraUI.updateCartBadge(data.item_count, true);
        window.VeloraUI.toast("Complete bundle added to your cart!", "success");
      });
    }

    // Customer Review Form
    const reviewForm = document.getElementById("reviewForm");
    if (reviewForm) {
      reviewForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const errEl = document.getElementById("reviewFormError");
        errEl.textContent = "";
        const pid = reviewForm.dataset.productId;
        const res = await fetch(`/api/products/${pid}/reviews`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            rating: Number(document.getElementById("revRating").value),
            title: document.getElementById("revTitle").value.trim(),
            comment: document.getElementById("revComment").value.trim(),
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          errEl.textContent = data.error || "Could not submit review.";
          return;
        }
        window.VeloraUI.toast("Thank you! Your review is live.", "success");
        window.location.reload();
      });
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    initShopCatalogue();
    initProductDetails();
  });
})();
