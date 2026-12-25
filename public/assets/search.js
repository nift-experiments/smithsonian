(() => {
  "use strict";
  const form = document.getElementById("search-form");
  const qInput = document.getElementById("q");
  const results = document.getElementById("results");
  const facetsEl = document.getElementById("facets");
  const params = new URLSearchParams(location.search);
  const state = {
    q: params.get("q") || "",
    unit: params.get("unit") || "",
    type: params.get("type") || "",
    ot: params.get("ot") || "",
    coll: params.get("coll") || "",
    place: params.get("place") || "",
    topic: params.get("topic") || "",
    page: Math.max(1, parseInt(params.get("page") || "1", 10) || 1),
    per_page: 20,
  };
  const facetDefs = [
    ["unit", "Institution"],
    ["type", "Record type"],
    ["ot", "Object type"],
    ["coll", "Collection"],
    ["place", "Place"],
    ["topic", "Topic"],
  ];
  let controller = null;
  if (!form || !results || !facetsEl) return;
  qInput.value = state.q;

  function setUrl() {
    const p = new URLSearchParams();
    for (const k of ["q", "unit", "type", "ot", "coll", "place", "topic", "page"]) {
      const v = state[k];
      if (k === "page" && v === 1) continue;
      if (v !== "" && v !== null && v !== undefined) p.set(k, String(v));
    }
    const s = p.toString();
    history.replaceState(null, "", s ? "/search?" + s : "/search");
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function setParam(k, v) {
    state[k] = v;
    state.page = 1;
    setUrl();
    run();
  }
  function linkFor(k, v) {
    const p = new URLSearchParams();
    for (const key of ["q", "unit", "type", "ot", "coll", "place", "topic"]) {
      const val = key === k ? v : state[key];
      if (val) p.set(key, val);
    }
    const qs = p.toString();
    const a = el("a", state[k] === v ? "active" : "", v);
    a.href = qs ? "/search?" + qs : "/search";
    a.addEventListener("click", (e) => {
      e.preventDefault();
      setParam(k, state[k] === v ? "" : v);
    });
    return a;
  }
  function renderFacets(facets) {
    clear(facetsEl);
    const active = document.createElement("div");
    const activeItems = facetDefs.filter(([k]) => state[k]);
    if (activeItems.length) {
      const h = el("section");
      h.appendChild(el("h2", "", "Active filters"));
      const p = el("p", "result-summary");
      for (const [k] of activeItems) {
        const b = el("button", "", "Clear " + k);
        b.type = "button";
        b.addEventListener("click", () => setParam(k, ""));
        p.appendChild(b);
        p.appendChild(document.createTextNode(" "));
      }
      h.appendChild(p);
      active.appendChild(h);
    }
    facetsEl.appendChild(active);
    for (const [kind, label] of facetDefs) {
      const vals = (facets && facets[kind]) || [];
      if (!vals.length) continue;
      const sec = el("section");
      sec.appendChild(el("h2", "", label));
      const ul = el("ul");
      for (const f of vals.slice(0, 10)) {
        const li = el("li");
        const a = linkFor(kind, f.value);
        const count = el("strong", "", f.count);
        a.innerText = "";
        a.appendChild(el("span", "", f.value));
        a.appendChild(count);
        li.appendChild(a);
        ul.appendChild(li);
      }
      sec.appendChild(ul);
      facetsEl.appendChild(sec);
    }
  }
  function renderResults(data) {
    clear(results);
    if (!data.ok) {
      results.appendChild(el("p", "search-hint", data.error || "Search failed."));
      return;
    }
    const total = data.total || 0;
    results.appendChild(el("p", "result-summary", total.toLocaleString() + " record" + (total === 1 ? "" : "s") + (data.q ? " for “" + data.q + "”" : "")));
    if (!data.results || !data.results.length) {
      results.appendChild(el("p", "search-hint", "No records matched. Try a broader term or clear a filter."));
      return;
    }
    for (const r of data.results) {
      const card = el("article", "result-card");
      const h = el("h2");
      const a = el("a", "", r.title || r.id);
      a.href = r.url;
      h.appendChild(a);
      card.appendChild(h);
      const meta = el("p", "result-meta");
      const bits = [];
      if (r.unit) bits.push(r.unit);
      if (r.type) bits.push(r.type);
      if (r.unit_name) bits.push(r.unit_name);
      meta.textContent = bits.join(" · ");
      card.appendChild(meta);
      if (r.names || r.sci) card.appendChild(el("p", "result-snippet", [r.names, r.sci].filter(Boolean).join(" · ")));
      if (r.ot || r.set) card.appendChild(el("p", "result-snippet", [r.ot, r.set].filter(Boolean).join(" · ")));
      results.appendChild(card);
    }
    if (total > state.per_page) {
      const pages = Math.ceil(total / state.per_page);
      const pager = el("nav", "pager");
      pager.setAttribute("aria-label", "Search results pages");
      const prev = el("button", "", "← Previous");
      prev.type = "button";
      prev.disabled = state.page <= 1;
      prev.addEventListener("click", () => { state.page = Math.max(1, state.page - 1); setUrl(); run(); });
      const next = el("button", "", "Next →");
      next.type = "button";
      next.disabled = state.page >= pages;
      next.addEventListener("click", () => { state.page = Math.min(pages, state.page + 1); setUrl(); run(); });
      pager.appendChild(prev);
      pager.appendChild(el("span", "", "Page " + state.page + " of " + pages));
      pager.appendChild(next);
      results.appendChild(pager);
    }
  }
  async function run() {
    if (controller) controller.abort();
    controller = new AbortController();
    const p = new URLSearchParams();
    for (const k of ["q", "unit", "type", "ot", "coll", "place", "topic"]) {
      if (state[k]) p.set(k, state[k]);
    }
    p.set("page", String(state.page));
    p.set("per_page", String(state.per_page));
    results.setAttribute("aria-busy", "true");
    clear(results);
    results.appendChild(el("p", "search-hint", "Searching…"));
    try {
      const res = await fetch("/api/search?" + p.toString(), { signal: controller.signal, headers: { Accept: "application/json" } });
      const data = await res.json();
      if (!res.ok) data.ok = false;
      renderFacets(data.facets || {});
      renderResults(data);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      clear(results);
      results.appendChild(el("p", "search-hint", "Search is temporarily unavailable. Static record pages remain browsable."));
    } finally {
      results.removeAttribute("aria-busy");
    }
  }
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    state.q = qInput.value.trim();
    state.page = 1;
    setUrl();
    run();
  });
  if (state.q || state.unit || state.type || state.ot || state.coll || state.place || state.topic) run();
})();
