(function () {
  function initShopCatalogue() {
    const gridEl = document.getElementById("shopGrid");
    if (!gridEl) return;

    const loadingEl = document.getElementById("shopLoading");
    const emptyEl = document.getElementById("shopEmptyState");
    const countEl = document.getElementById("resultsCount");
    const paginationEl = document.getElementById("shopPagination");
    const paginationTopEl = document.getElementById("shopPaginationTop");
    const paginationSummaryEl = document.getElementById("shopPaginationSummary");
    const paginationSummaryTopEl = document.getElementById("shopPaginationSummaryTop");
    const catSidebarSearch = document.getElementById("categorySidebarSearch");
    const brandSidebarSearch = document.getElementById("brandSidebarSearch");
    const searchInput = document.getElementById("shopSearchInput");
    const sortSelect = document.getElementById("sortSelect");
    const perPageSelect = document.getElementById("perPageSelect");
    const loadMoreBtn = document.getElementById("loadMoreCatalogBtn");
    const minPriceInput = document.getElementById("minPriceInput");
    const maxPriceInput = document.getElementById("maxPriceInput");
    const inStockCheckbox = document.getElementById("inStockCheckbox");
    const newArrivalCheckbox = document.getElementById("newArrivalCheckbox");
    const flashSaleCheckbox = document.getElementById("flashSaleCheckbox");
    const catButtons = document.querySelectorAll("#categoryFilterList .filter-chip");
    const brandButtons = document.querySelectorAll("#brandFilterList .filter-chip");
    const ratingButtons = document.querySelectorAll("#ratingFilterList .filter-chip");
    const discountButtons = document.querySelectorAll("#discountFilterList .filter-chip");
    const viewGridBtn = document.getElementById("viewGridBtn");
    const viewListBtn = document.getElementById("viewListBtn");
    const didYouMeanEl = document.getElementById("shopDidYouMean");

    function applyShopViewMode(mode) {
      const isList = mode === "list";
      gridEl.classList.toggle("product-grid--list", isList);
      if (viewGridBtn && viewListBtn) {
        viewGridBtn.className = `btn btn--sm ${!isList ? "btn--primary" : "btn--outline"}`;
        viewListBtn.className = `btn btn--sm ${isList ? "btn--primary" : "btn--outline"}`;
        viewGridBtn.setAttribute("aria-pressed", String(!isList));
        viewListBtn.setAttribute("aria-pressed", String(isList));
      }
      try { localStorage.setItem("velora_shop_view_mode", isList ? "list" : "grid"); } catch {}
    }
    try {
      applyShopViewMode(localStorage.getItem("velora_shop_view_mode") || "grid");
    } catch {}
    if (viewGridBtn) viewGridBtn.addEventListener("click", () => applyShopViewMode("grid"));
    if (viewListBtn) viewListBtn.addEventListener("click", () => applyShopViewMode("list"));

    const params = new URLSearchParams(window.location.search);
    const initialPerPage = params.get("per_page") === "all" ? "all" : (Number(params.get("per_page")) || 25);
    const state = {
      search: params.get("search") || "",
      category: params.get("category") || "",
      subcategory: params.get("subcategory") || "",
      brand: params.get("brand") || "",
      min_price: params.get("min_price") || "",
      max_price: params.get("max_price") || "",
      min_rating: params.get("min_rating") || "",
      min_discount: params.get("min_discount") || "",
      sort: params.get("sort") || "newest",
      in_stock: params.get("in_stock") === "true",
      new_arrival: params.get("new_arrival") === "true",
      flash_sale: params.get("flash_sale") === "true",
      page: Number(params.get("page")) || 1,
      per_page: initialPerPage,
    };

    searchInput.value = state.search;
    sortSelect.value = state.sort;
    if (perPageSelect) perPageSelect.value = String(state.per_page);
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
    brandButtons.forEach((btn) => {
      btn.classList.toggle(
        "is-active",
        (btn.dataset.brand || "").toLowerCase() === state.brand.toLowerCase()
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

    async function loadProducts(appendMode = false) {
      if (!appendMode) {
        loadingEl.style.display = "grid";
        gridEl.style.display = "none";
      }
      emptyEl.style.display = "none";

      const query = new URLSearchParams();
      if (state.search) query.set("search", state.search);
      if (state.category) query.set("category", state.category);
      if (state.subcategory) query.set("subcategory", state.subcategory);
      if (state.brand) query.set("brand", state.brand);
      if (state.min_price) query.set("min_price", state.min_price);
      if (state.max_price) query.set("max_price", state.max_price);
      if (state.min_price || state.max_price) {
        query.set("price_currency", window.VeloraCurrency ? window.VeloraCurrency.getCurrency() : "INR");
      }
      if (state.min_rating) query.set("min_rating", state.min_rating);
      if (state.min_discount) query.set("min_discount", state.min_discount);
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
        const pg = data.pagination || { page: 1, pages: 1, total: 0, per_page: 25 };
        const total = data.total_products ?? pg.total ?? 0;
        const totalPages = data.total_pages ?? pg.pages ?? 1;
        const curPage = data.current_page ?? pg.page ?? 1;
        const perPage = data.per_page ?? pg.per_page ?? 25;

        countEl.textContent = `${total} product${total === 1 ? "" : "s"} found`;

        if (didYouMeanEl) {
          if (data.did_you_mean) {
            didYouMeanEl.innerHTML = `Showing closest matches for "<strong>${window.VeloraUI.escapeHtml(data.did_you_mean)}</strong>".`;
            didYouMeanEl.style.display = "block";
          } else {
            didYouMeanEl.style.display = "none";
          }
        }

        if (products.length === 0 && !appendMode) {
          emptyEl.style.display = "block";
          paginationEl.innerHTML = "";
          if (paginationTopEl) paginationTopEl.innerHTML = "";
          if (paginationSummaryEl) paginationSummaryEl.textContent = "";
          if (paginationSummaryTopEl) paginationSummaryTopEl.textContent = "";
          if (loadMoreBtn) loadMoreBtn.style.display = "none";
          return;
        }

        const startIdx = appendMode ? 1 : (curPage - 1) * perPage + 1;
        const renderedSoFar = appendMode ? (curPage - 1) * perPage + products.length : Math.min(total, startIdx + products.length - 1);
        const summaryMsg = `Showing ${startIdx}\u2013${renderedSoFar} of ${total} products (Page ${curPage} of ${totalPages})`;
        if (paginationSummaryEl) paginationSummaryEl.textContent = summaryMsg;
        if (paginationSummaryTopEl) paginationSummaryTopEl.textContent = summaryMsg;

        gridEl.style.display = "grid";
        const htmlCards = products.map((p) => window.VeloraUI.renderProductCard(p)).join("");
        if (appendMode) {
          gridEl.insertAdjacentHTML("beforeend", htmlCards);
        } else {
          gridEl.innerHTML = htmlCards;
        }
        window.VeloraUI.syncWishlistUI();
        window.VeloraUI.syncCompareUI();
        renderPagination({
          page: curPage,
          pages: totalPages,
          has_prev: curPage > 1,
          has_next: curPage < totalPages,
        });
        if (loadMoreBtn) {
          loadMoreBtn.style.display = curPage < totalPages ? "inline-flex" : "none";
        }
      } catch {
        loadingEl.style.display = "none";
        window.VeloraUI.toast("Unable to load catalogue.", "error");
      }
    }

    function renderPagination(pg) {
      if (pg.pages <= 1) {
        paginationEl.innerHTML = "";
        if (paginationTopEl) paginationTopEl.innerHTML = "";
        return;
      }

      const current = pg.page;
      const totalPages = pg.pages;
      const parts = [];

      parts.push(`<button type="button" class="btn btn--outline btn--sm" data-page="1" ${!pg.has_prev ? "disabled" : ""}>First</button>`);
      parts.push(`<button type="button" class="btn btn--outline btn--sm" data-page="${current - 1}" ${!pg.has_prev ? "disabled" : ""}>Previous</button>`);

      const windowSet = new Set([1, totalPages]);
      for (let i = Math.max(1, current - 2); i <= Math.min(totalPages, current + 2); i++) {
        windowSet.add(i);
      }
      const sortedPages = Array.from(windowSet).sort((a, b) => a - b);

      let prevNum = 0;
      for (const num of sortedPages) {
        if (prevNum && num - prevNum > 1) {
          parts.push(`<span class="pagination-ellipsis">&hellip;</span>`);
        }
        parts.push(
          `<button type="button" class="btn btn--sm ${num === current ? "btn--primary" : "btn--outline"}" data-page="${num}" ${num === current ? 'aria-current="page"' : ""}>${num}</button>`
        );
        prevNum = num;
      }

      parts.push(`<button type="button" class="btn btn--outline btn--sm" data-page="${current + 1}" ${!pg.has_next ? "disabled" : ""}>Next</button>`);
      parts.push(`<button type="button" class="btn btn--outline btn--sm" data-page="${totalPages}" ${!pg.has_next ? "disabled" : ""}>Last</button>`);
      const html = parts.join("");
      paginationEl.innerHTML = html;
      if (paginationTopEl) paginationTopEl.innerHTML = html;
    }

    if (catSidebarSearch) {
      catSidebarSearch.addEventListener("input", () => {
        const q = catSidebarSearch.value.trim().toLowerCase();
        catButtons.forEach((btn) => {
          const catName = (btn.dataset.category || "All Categories").toLowerCase();
          btn.style.display = !q || catName === "" || catName.includes(q) ? "flex" : "none";
        });
      });
    }

    if (brandSidebarSearch) {
      brandSidebarSearch.addEventListener("input", () => {
        const q = brandSidebarSearch.value.trim().toLowerCase();
        brandButtons.forEach((btn) => {
          const bName = (btn.dataset.brand || "All Brands").toLowerCase();
          btn.style.display = !q || btn.dataset.brand === "" || bName.includes(q) ? "flex" : "none";
        });
      });
    }

    function resetAllFilters() {
      state.search = "";
      state.category = "";
      state.subcategory = "";
      state.brand = "";
      state.min_price = "";
      state.max_price = "";
      state.min_rating = "";
      state.min_discount = "";
      state.sort = "newest";
      state.in_stock = false;
      state.new_arrival = false;
      state.flash_sale = false;
      state.page = 1;
      state.per_page = 25;

      searchInput.value = "";
      sortSelect.value = "newest";
      if (perPageSelect) perPageSelect.value = "25";
      minPriceInput.value = "";
      maxPriceInput.value = "";
      inStockCheckbox.checked = false;
      newArrivalCheckbox.checked = false;
      if (flashSaleCheckbox) flashSaleCheckbox.checked = false;
      catButtons.forEach((btn) => btn.classList.toggle("is-active", btn.dataset.category === ""));
      brandButtons.forEach((btn) => btn.classList.toggle("is-active", btn.dataset.brand === ""));
      ratingButtons.forEach((btn) => btn.classList.toggle("is-active", btn.dataset.rating === ""));
      discountButtons.forEach((btn) => btn.classList.toggle("is-active", btn.dataset.discount === ""));
      loadProducts();
    }

    discountButtons.forEach((btn) => {
      btn.classList.toggle("is-active", (btn.dataset.discount || "") === state.min_discount);
      btn.addEventListener("click", () => {
        discountButtons.forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        state.min_discount = btn.dataset.discount || "";
        state.page = 1;
        loadProducts();
      });
    });

    ratingButtons.forEach((btn) => {
      btn.classList.toggle("is-active", (btn.dataset.rating || "") === state.min_rating);
      btn.addEventListener("click", () => {
        ratingButtons.forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        state.min_rating = btn.dataset.rating || "";
        state.page = 1;
        loadProducts();
      });
    });

    document.querySelectorAll(".js-empty-suggest-cat").forEach((btn) => {
      btn.addEventListener("click", () => {
        resetAllFilters();
        const cat = btn.dataset.category || "";
        state.category = cat;
        catButtons.forEach((b) => b.classList.toggle("is-active", (b.dataset.category || "") === cat));
        loadProducts();
      });
    });

    brandButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        brandButtons.forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        state.brand = btn.dataset.brand || "";
        state.page = 1;
        loadProducts();
      });
    });

    if (perPageSelect) {
      perPageSelect.addEventListener("change", () => {
        state.per_page = perPageSelect.value === "all" ? "all" : Number(perPageSelect.value);
        state.page = 1;
        loadProducts();
      });
    }

    if (loadMoreBtn) {
      loadMoreBtn.addEventListener("click", () => {
        state.page += 1;
        loadProducts(true);
      });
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
      if (state.search && window.VeloraUI.saveRecentSearch) {
        window.VeloraUI.saveRecentSearch(state.search);
      }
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

    function handlePaginationClick(e) {
      const btn = e.target.closest("[data-page]");
      if (!btn || btn.disabled) return;
      state.page = Number(btn.dataset.page);
      loadProducts();
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    paginationEl.addEventListener("click", handlePaginationClick);
    if (paginationTopEl) paginationTopEl.addEventListener("click", handlePaginationClick);

    window.addEventListener("velora:currency-changed", () => {
      if (state.min_price || state.max_price) {
        loadProducts();
      } else if (window.VeloraCurrency) {
        window.VeloraCurrency.refreshAllDomPrices();
      }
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

    // Variant Selection (Structured SKU/Stock variants vs simple color/size chips)
    const structGroup = document.getElementById("structuredVariantGroup");
    let selectedVariantId = null;
    let selectedVariantName = "";
    let activeMaxStock = maxStock;

    if (structGroup) {
      document.querySelectorAll("#structuredVariantChips .js-struct-variant").forEach((chip) => {
        chip.addEventListener("click", () => {
          document.querySelectorAll("#structuredVariantChips .js-struct-variant").forEach((c) => c.classList.remove("is-selected"));
          chip.classList.add("is-selected");
          selectedVariantId = Number(chip.dataset.variantId);
          selectedVariantName = chip.dataset.variantName || "";
          const vStock = Number(chip.dataset.variantStock || 0);
          activeMaxStock = Math.min(maxStock > 0 ? maxStock : vStock, vStock);
          const lbl = document.getElementById("selectedVariantLabel");
          if (lbl) lbl.textContent = selectedVariantName;
          const skuLbl = document.getElementById("detailSkuLabel");
          if (skuLbl && chip.dataset.variantSku) skuLbl.textContent = chip.dataset.variantSku;
          const stockEl = document.getElementById("detailStockStatus");
          if (stockEl) {
            stockEl.className = vStock > 5 ? "stock-status stock-status--in" : vStock > 0 ? "stock-status stock-status--low" : "stock-status stock-status--out";
            stockEl.textContent = vStock > 0 ? `In Stock · ${vStock} left for ${selectedVariantName}` : `Out of Stock (${selectedVariantName})`;
          }
          const priceEl = document.getElementById("detailMainPrice");
          if (priceEl) {
            const base = Number(priceEl.dataset.baseInr || 0);
            const nextInr = Math.max(0, base + Number(chip.dataset.priceDelta || 0));
            priceEl.dataset.inr = nextInr.toFixed(2);
            if (window.VeloraCurrency) priceEl.textContent = window.VeloraCurrency.format(nextInr);
          }
          if (mainImg && chip.dataset.variantImg) mainImg.src = chip.dataset.variantImg;
          addBtn.disabled = vStock <= 0;
          if (buyNowBtn) buyNowBtn.disabled = vStock <= 0;
          qtyInput.max = String(Math.max(1, vStock));
          qtyInput.value = String(clampQty(qtyInput.value));
        });
      });
    }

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
      return selectedVariantName || `${selectedColor} / ${selectedSize}`;
    }

    function ensureVariantSelected() {
      if (structGroup && selectedVariantId === null) {
        window.VeloraUI.toast("Please choose a shade, size, or colour option first.", "error");
        return false;
      }
      return true;
    }

    function clampQty(val) {
      if (activeMaxStock <= 0) return 1;
      return Math.max(1, Math.min(activeMaxStock, Number(val) || 1));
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
      if (!ensureVariantSelected()) return;
      if (activeMaxStock <= 0) {
        window.VeloraUI.toast("This product option is currently out of stock.", "error");
        return;
      }
      await window.VeloraCart.addToCart(addBtn.dataset.productId, clampQty(qtyInput.value), addBtn, getVariantString(), null, selectedVariantId);
    });

    if (buyNowBtn) {
      buyNowBtn.addEventListener("click", async () => {
        if (!ensureVariantSelected()) return;
        if (activeMaxStock <= 0) {
          window.VeloraUI.toast("This product option is currently out of stock.", "error");
          return;
        }
        await window.VeloraCart.addToCart(
          buyNowBtn.dataset.productId,
          clampQty(qtyInput.value),
          buyNowBtn,
          getVariantString(),
          "/checkout",
          selectedVariantId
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
        const res = await fetch(`/api/delivery/check?pincode=${encodeURIComponent(pin)}&product_id=${encodeURIComponent(addBtn.dataset.productId)}`);
        const data = await res.json();
        if (!res.ok || !data.serviceable) {
          pinResult.innerHTML = `<span style="color:var(--danger); font-weight:600;">&#10007; ${window.VeloraUI.escapeHtml(data.error || data.message || "Unavailable at this PIN.")}</span>`;
          return;
        }
        pinResult.innerHTML = `<span style="color:var(--success); font-weight:600;">&#10003; ${window.VeloraUI.escapeHtml(data.message)}</span>`;
      });
    }

    // Frequently Bought Together Bundle (Interactive Checkboxes + Server Pricing)
    const bundleBtn = document.getElementById("addBundleBtn");
    const fbtCard = document.getElementById("fbtCard");
    if (bundleBtn && fbtCard) {
      const fbtChecks = fbtCard.querySelectorAll(".js-fbt-checkbox");
      const getSelectedBundleIds = () =>
        Array.from(fbtChecks)
          .filter((cb) => cb.checked)
          .map((cb) => Number(cb.value));

      async function refreshBundleQuote() {
        const ids = getSelectedBundleIds();
        const countEl = document.getElementById("fbtSelectedCount");
        const priceEl = document.getElementById("fbtBundlePrice");
        if (countEl) countEl.textContent = String(ids.length);
        bundleBtn.disabled = ids.length === 0;
        if (!ids.length) {
          if (priceEl && window.VeloraCurrency) priceEl.textContent = window.VeloraCurrency.format(0);
          return;
        }
        const anchorId = Number(fbtCard.dataset.anchorId);
        const res = await fetch(`/api/products/${anchorId}/bundle-quote`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product_ids: ids }),
        });
        const data = await res.json();
        if (res.ok && priceEl) {
          priceEl.dataset.inr = Number(data.total || 0).toFixed(2);
          if (window.VeloraCurrency) priceEl.textContent = window.VeloraCurrency.format(data.total || 0);
        }
      }

      fbtChecks.forEach((cb) => cb.addEventListener("change", refreshBundleQuote));

      bundleBtn.addEventListener("click", async () => {
        const ids = getSelectedBundleIds();
        if (!ids.length) return;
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
        window.VeloraUI.toast("Selected bundle added to your cart!", "success");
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
