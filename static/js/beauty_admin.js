(() => {
  if ((document.body.dataset.adminTab || "") !== "beauty") return;
  const esc = (s) => (window.VeloraUI ? window.VeloraUI.escapeHtml(s) : String(s ?? ""));
  const toast = (m, t = "success") => window.VeloraUI && window.VeloraUI.toast(m, t);

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, data };
  }

  async function loadBrands() {
    const body = document.getElementById("adminBrandsBody");
    const { ok, data } = await apiJson("/api/admin/brands");
    if (!ok || !body) return;
    const rows = data.brands || [];
    body.innerHTML = rows.slice(0, 60).map((b) => `
      <tr>
        <td><strong>${esc(b.name)}</strong><div style="font-size:0.78rem; color:var(--muted);">${esc(b.manufacturer)}</div></td>
        <td><a href="/brands/${esc(b.slug)}" target="_blank">/brands/${esc(b.slug)}</a></td>
        <td>${b.product_count ?? 0}</td>
        <td>${b.is_featured ? '<span class="pill pill--flash">Featured</span>' : "—"}</td>
        <td><button type="button" class="btn btn--outline btn--sm js-toggle-brand" data-id="${b.id}" data-active="${b.is_active ? "1" : "0"}">${b.is_active ? "Active" : "Inactive"}</button></td>
      </tr>`).join("");
  }

  document.getElementById("brandAdminForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const { ok, data } = await apiJson("/api/admin/brands", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("brName").value.trim(),
        manufacturer: document.getElementById("brManufacturer").value.trim(),
        logo_url: document.getElementById("brLogo").value.trim(),
        banner_url: document.getElementById("brBanner").value.trim(),
        description: document.getElementById("brDesc").value.trim(),
        is_featured: document.getElementById("brFeatured").checked,
        is_active: document.getElementById("brActive").checked,
      }),
    });
    toast(ok ? data.message : (data.error || "Failed to save brand."), ok ? "success" : "error");
    if (ok) { e.target.reset(); loadBrands(); }
  });

  document.getElementById("adminBrandsBody")?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".js-toggle-brand");
    if (!btn) return;
    const { ok, data } = await apiJson(`/api/admin/brands/${btn.dataset.id}`, {
      method: "PUT",
      body: JSON.stringify({ is_active: btn.dataset.active !== "1" }),
    });
    toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
    if (ok) loadBrands();
  });

  document.getElementById("collectionAdminForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const { ok, data } = await apiJson("/api/admin/beauty-collections", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("colName").value.trim(),
        subtitle: document.getElementById("colSubtitle").value.trim(),
        target_subcategory: document.getElementById("colSubcat").value.trim(),
        banner_url: document.getElementById("colBanner").value.trim(),
      }),
    });
    toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
    if (ok) e.target.reset();
  });

  document.getElementById("bannerAdminForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const { ok, data } = await apiJson("/api/admin/banners", {
      method: "POST",
      body: JSON.stringify({
        title: document.getElementById("bnTitle").value.trim(),
        image_url: document.getElementById("bnImg").value.trim(),
        target_url: document.getElementById("bnTarget").value.trim() || "/beauty",
        placement: "beauty",
      }),
    });
    toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
    if (ok) e.target.reset();
  });

  document.getElementById("productBeautyForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pid = document.getElementById("pbId").value;
    const { ok, data } = await apiJson(`/api/admin/products/${pid}/beauty-details`, {
      method: "PUT",
      body: JSON.stringify({
        skin_type: document.getElementById("pbSkin").value.trim(),
        hair_type: document.getElementById("pbHair").value.trim(),
        ingredients: document.getElementById("pbIngredients").value.trim(),
        benefits: document.getElementById("pbBenefits").value.trim(),
        how_to_use: document.getElementById("pbHowToUse").value.trim(),
      }),
    });
    toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
  });

  document.getElementById("variantAdminForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pid = document.getElementById("vrProductId").value;
    const { ok, data } = await apiJson(`/api/admin/products/${pid}/variants`, {
      method: "POST",
      body: JSON.stringify({
        shade: document.getElementById("vrShade").value.trim(),
        volume: document.getElementById("vrVolume").value.trim(),
        sku: document.getElementById("vrSku").value.trim(),
        stock: Number(document.getElementById("vrStock").value || 0),
        price_delta: Number(document.getElementById("vrDelta").value || 0),
      }),
    });
    toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
  });

  document.getElementById("fbtAdminForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pid = document.getElementById("fbtProdId").value;
    const { ok, data } = await apiJson(`/api/admin/products/${pid}/fbt`, {
      method: "POST",
      body: JSON.stringify({
        associated_product_id: Number(document.getElementById("fbtAssocId").value),
      }),
    });
    toast(ok ? data.message : (data.error || "Failed."), ok ? "success" : "error");
    if (ok) e.target.reset();
  });

  loadBrands();
})();
