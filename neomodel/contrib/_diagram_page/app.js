/* The page around the diagram: tabs, selection, search, side panel, zoom. */
{
  const $ = (i) => document.getElementById(i),
    { esc, top, leaf, SMALL } = Schema;
  let GROUPS = [];
  const slug = (g) =>
    g
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "");
  const view = {
    type: "overview",
    g: "",
    set: [],
    level: "logical",
    hubs: false,
    props: false,
    areas: true,
    open: new Set(),
  };
  let D,
    elk,
    sel = [],
    T = { x: 0, y: 0, k: 1 },
    last,
    run = 0,
    G = [];
  const vp = $("vp"),
    svg = $("svg");

  async function draw(keep) {
    tabs();
    const me = ++run,
      box = $("stage").getBoundingClientRect(),
      t = performance.now();
    let r;
    try {
      r = await Schema.layout(elk, D, view, box.width, box.height);
    } catch (e) {
      $("msg").textContent = "This view could not be laid out. " + e.message;
      return;
    }
    if (me !== run) return;
    const ms = Math.round(performance.now() - t);
    vp.innerHTML = r.svg;
    last = r;
    $("msg").textContent = "";
    $("stat").textContent =
      `${r.cards} cards, ${r.lines} lines, laid out in ${ms} ms` +
      (r.folded ? `. ${r.folded} hub links folded` : "") +
      (r.cross ? `, ${r.cross} links cross groups` : "");
    if (!keep) fit();
    mark();
  }
  function apply() {
    vp.setAttribute("transform", `translate(${T.x} ${T.y}) scale(${T.k})`);
    svg.classList.toggle("far", T.k < 0.3);
  }
  function fit() {
    const b = $("stage").getBoundingClientRect(),
      k = Math.min((b.width - 40) / last.w, (b.height - 110) / last.h, 1.25);
    T = { k, x: (b.width - last.w * k) / 2, y: 54 + (b.height - 110 - last.h * k) / 2 };
    apply();
  }
  function zoom(f, cx, cy) {
    const b = svg.getBoundingClientRect();
    cx ??= b.width / 2;
    cy ??= b.height / 2;
    const k = Math.min(3, Math.max(0.03, T.k * f));
    f = k / T.k;
    T = { k, x: cx - (cx - T.x) * f, y: cy - (cy - T.y) * f };
    apply();
  }

  function go(type, g = "", set = []) {
    Object.assign(view, { type, g, set });
    if (type !== "focus") {
      sel = [];
      view.open.clear();
    }
    const h = type === "group" ? slug(g) : type === "all" ? "everything" : type;
    if (location.hash.slice(1) !== h) history.replaceState(null, "", "#" + h);
    draw();
    info();
  }
  function route() {
    const h = location.hash.slice(1),
      g = [...GROUPS, ...G].find((x) => slug(x) === h);
    if (g) go("group", g);
    else go(h === "everything" || (h !== "overview" && small()) ? "all" : "overview");
  }
  const small = () => Object.keys(D.entities).length <= SMALL || G.length < 2;
  function tabs() {
    const cur = view.type === "group" ? top(view.g) : "",
      b = (t, c, on, k = "") =>
        `<button class="${k}" data-go="${esc(c)}" aria-current="${on}">${esc(t)}</button>`;
    if (G.length < 2 && view.type !== "focus") {
      $("tabs").hidden = true;
      return;
    }
    $("tabs").hidden = false;
    $("tabs").innerHTML =
      b("Overview", "overview", view.type === "overview") +
      GROUPS.map((g) => b(g, "g:" + g, cur === g)).join("") +
      b("Everything", "all", view.type === "all") +
      (view.type === "focus" ? b("Focus: " + view.set.join(", "), "f", true) : "") +
      (cur && !G.includes(cur)
        ? "<i></i>" +
          b("All of " + cur, "g:" + cur, view.g === cur, "sub") +
          G.filter((g) => top(g) === cur)
            .map((g) => b(leaf(g), "g:" + g, view.g === g, "sub"))
            .join("")
        : "");
  }
  $("tabs").onclick = (e) => {
    const c = e.target.closest("[data-go]")?.dataset.go;
    if (!c || c === "f") return;
    c.startsWith("g:") ? go("group", c.slice(2)) : go(c);
  };

  function mark() {
    const on = new Set(sel);
    svg.classList.toggle("focus", on.size > 0);
    for (const n of vp.querySelectorAll(".ent")) n.classList.toggle("on", on.has(n.dataset.n));
    for (const n of vp.querySelectorAll("[data-a]"))
      n.classList.toggle("hot", on.has(n.dataset.a) || on.has(n.dataset.b));
    for (const b of $("list").querySelectorAll("button"))
      b.classList.toggle("on", on.has(b.dataset.n));
    $("selbar").innerHTML = sel.length
      ? `<button data-s="focus">Focus on ${sel.length > 1 ? sel.length + " objects" : esc(sel[0])}</button><button data-s="zoom">Zoom to selection</button><button data-s="clear">Clear</button>`
      : "";
  }
  function pick(n, multi) {
    if (!D.entities[n]) return;
    if (multi) sel = sel.includes(n) ? sel.filter((x) => x !== n) : [...sel, n];
    else sel = [n];
    mark();
    info();
  }
  function zoomSel() {
    let x0 = 1e9,
      y0 = 1e9,
      x1 = -1e9,
      y1 = -1e9;
    for (const n of vp.querySelectorAll(".ent"))
      if (sel.includes(n.dataset.n)) {
        const b = n.getBBox();
        x0 = Math.min(x0, b.x);
        y0 = Math.min(y0, b.y);
        x1 = Math.max(x1, b.x + b.width);
        y1 = Math.max(y1, b.y + b.height);
      }
    if (x1 < x0) return;
    const b = svg.getBoundingClientRect(),
      k = Math.min(1.1, (b.width - 120) / (x1 - x0), (b.height - 160) / (y1 - y0));
    T = { k, x: b.width / 2 - ((x0 + x1) / 2) * k, y: b.height / 2 - ((y0 + y1) / 2) * k };
    apply();
  }
  $("selbar").onclick = (e) => {
    const s = e.target.dataset.s;
    if (s === "focus") go("focus", "", [...sel]);
    if (s === "zoom") zoomSel();
    if (s === "clear") {
      sel = [];
      mark();
      info();
    }
  };

  function list() {
    const q = $("q").value.trim().toLowerCase(),
      hit = (n) =>
        !q ||
        n.toLowerCase().includes(q) ||
        D.entities[n].members.some(
          (m) =>
            m.toLowerCase().includes(q) ||
            Object.keys(D.entities[n].props[m]).some((p) => p.includes(q)),
        );
    $("list").innerHTML =
      G.map((g) => {
        const ns = Object.keys(D.entities)
          .filter((n) => D.entities[n].g === g && hit(n))
          .sort();
        return ns.length
          ? `<h3>${esc(g.replace("/", " › "))}</h3>` +
              ns.map((n) => `<button data-n="${esc(n)}">${esc(n)}</button>`).join("")
          : "";
      }).join("") || "<p>Nothing matches. Try part of a class or property name.</p>";
  }
  $("q").oninput = () => {
    list();
    mark();
  };
  function open(n) {
    const inV = [...vp.querySelectorAll(".ent")].some((x) => x.dataset.n === n);
    if (!inV || view.type === "overview") {
      go("group", D.entities[n].g);
      setTimeout(() => {
        pick(n);
      }, 400);
    } else {
      pick(n);
      zoomSel();
    }
  }
  $("list").onclick = (e) => {
    const n = e.target.dataset.n;
    if (n) open(n);
  };

  function info() {
    const S = D.stats;
    if (!sel.length) {
      $("info").innerHTML =
        `<h2>${esc(view.type === "group" ? view.g.replace("/", " › ") : view.type === "all" ? "Everything" : view.type === "focus" ? "Focus" : "Overview")}</h2><p>${view.type === "overview" ? "Open a group by selecting it. Numbers on the lines count the links between two groups." : "Select an object to see its links. Shift-select several, then focus on them. " + (view.type === "group" && G.includes(view.g) ? "Rounded dashed shapes stand for other groups; select one to go there." : view.type === "focus" ? "" : "Select a group title to open it.")}</p>
<h3>In numbers</h3><dl><dt>${S.classes}</dt><dd>node classes</dd>${S.merged ? `<dt>${S.entities}</dt><dd>objects after merging</dd>` : ""}<dt>${S.declared.toLocaleString("en")}</dt><dd>relationship declarations</dd><dt>${S.physical}</dt><dd>distinct relationships</dd>${S.merged ? `<dt>${S.pairs}</dt><dd>linked pairs of objects</dd>` : ""}${S.hubs.length ? `<dt>${S.pairsNoHub}</dt><dd>pairs left when ${S.hubs.length} hubs are folded</dd>` : ""}</dl>
<h3>Reading the diagram</h3><ul class="key"><li>A blue area holds a class and its subclasses. Dashed violet means the parent is abstract.</li>${S.merged ? '<li>A stacked card is one object made of several classes. <span class="v">v</span> marks a link to one version of it.</li>' : ""}<li>Numbers at a line's end say how many nodes can be there; a grey * means it is not declared.</li><li>A line without an arrow has no direction. <b>{xor}</b> links with a violet dot exclude each other.</li>${S.hubs.length ? "<li>Orange rows are links to a hub: " + esc(S.hubs.join(", ")) + ".</li>" : ""}<li>! required, UQ unique, IX indexed.</li></ul>`;
      return;
    }
    const n = sel[sel.length - 1],
      e = D.entities[n],
      many = e.members.length > 1,
      out = [];
    for (const x of D.edges)
      if (x.a === n || x.b === n)
        for (const t in x.t)
          for (const [a, b, s, en, m, pa, pb, xor, und] of x.t[t])
            out.push(
              x.a === n
                ? [und ? "–" : "→", t, x.b, en, pb, b, a, m, xor]
                : [und ? "–" : "←", t, x.a, s, pa, a, b, m, xor],
            );
    out.sort((a, b) => (a[0] < b[0] ? 1 : a[0] > b[0] ? -1 : a[1].localeCompare(b[1])));
    $("info").innerHTML =
      `<h2>${esc(n)}</h2><p>${esc(e.g.replace("/", " › "))}${e.ext.length ? ". Extends " + esc(e.ext.join(", ")) : ""}${e.base.length ? ". Shared base: " + esc(e.base.join(", ")) : ""}</p>${e.doc ? `<p>${esc(e.doc)}</p>` : ""}<div class="bt"><button data-i="focus">Focus with neighbours</button>${many && view.level === "logical" ? `<button data-i="open">${view.open.has(n) ? "Merge again" : "Show the " + e.members.length + " classes"}</button>` : ""}</div>
<h3>${many ? "Merged from" : "Labels"}</h3><ul>${e.members.map((m) => `<li><b>${esc(m)}</b><br><code>${esc(e.labels[m].map((l) => ":" + l).join(""))}</code></li>`).join("")}${e.optional.length ? `<li>Optional: <code>${esc(e.optional.map((o) => ":" + o).join(" "))}</code></li>` : ""}</ul>
${e.int.length ? `<h3>Links hidden by the merge</h3><p><code>${[...new Set(e.int.map((i) => esc(i[1])))].join(", ")}</code></p>` : ""}
<h3>Links (${out.length})</h3><ul>${
        out
          .map(
            ([d, t, o, m, p, c, , model, xor]) =>
              `<li class="r"><button data-o="${esc(o)}">${d} ${esc(o)}</button><span>${esc(m || "*")} ${p === "v" ? '<b class="v">v</b>' : ""}</span><code>${esc(t)}${c !== o ? " (" + esc(c) + ")" : ""}${xor ? " {xor}" : ""}</code>${
                model
                  ? `<small>${esc(model)}: ${esc(
                      Object.entries(D.models[model] || {})
                        .map(([k, q]) => k + " " + q[0])
                        .join(", "),
                    )}</small>`
                  : ""
              }</li>`,
          )
          .join("") || "<li>None declared on this class.</li>"
      }</ul>
<h3>Properties</h3><ul>${e.members.flatMap((m) => Object.entries(e.props[m]).map(([p, t]) => `<li><code>${esc(p)}: ${esc(t[0])}</code>${t[1] ? " <small>" + esc(t[1]) + "</small>" : ""}${many ? " <small>" + esc(m) + "</small>" : ""}</li>`)).join("") || "<li>None of its own.</li>"}</ul>${e.inh ? `<p>Plus ${e.inh} inherited.</p>` : ""}`;
  }
  $("info").onclick = (ev) => {
    const o = ev.target.dataset.o,
      i = ev.target.dataset.i,
      n = sel[sel.length - 1];
    if (o) open(o);
    if (i === "focus") go("focus", "", [n]);
    if (i === "open") {
      view.open.has(n) ? view.open.delete(n) : view.open.add(n);
      draw(true).then(() => {
        zoomSel();
        info();
      });
    }
  };

  /* pan, pinch, wheel, select */
  const P = new Map();
  let moved = 0,
    down;
  svg.onpointerdown = (e) => {
    P.set(e.pointerId, [e.clientX, e.clientY]);
    moved = 0;
    down = e.target;
    svg.setPointerCapture(e.pointerId);
  };
  svg.onpointermove = (e) => {
    const p = P.get(e.pointerId);
    if (!p) return;
    const dx = e.clientX - p[0],
      dy = e.clientY - p[1];
    moved += Math.abs(dx) + Math.abs(dy);
    if (P.size === 2) {
      const o = [...P].find(([i]) => i !== e.pointerId)[1],
        b = svg.getBoundingClientRect(),
        f =
          Math.hypot(e.clientX - o[0], e.clientY - o[1]) /
          (Math.hypot(p[0] - o[0], p[1] - o[1]) || 1);
      zoom(f, (e.clientX + o[0]) / 2 - b.left, (e.clientY + o[1]) / 2 - b.top);
    } else if (moved > 4) {
      T.x += dx;
      T.y += dy;
      svg.classList.add("drag");
      apply();
    }
    p[0] = e.clientX;
    p[1] = e.clientY;
  };
  svg.onpointercancel = (e) => {
    P.delete(e.pointerId);
    svg.classList.remove("drag");
  };
  svg.onpointerup = (e) => {
    P.delete(e.pointerId);
    svg.classList.remove("drag");
    if (moved > 4) return;
    act(down, e.shiftKey || e.metaKey || e.ctrlKey);
  };
  function act(t, multi) {
    const n = t.closest(".ent, .area, .openbox"),
      g = t.closest("[data-g]");
    if (n) pick(n.dataset.n, multi);
    else if (g && g.dataset.g !== view.g) go("group", g.dataset.g);
    else if (sel.length) {
      sel = [];
      mark();
      info();
    }
  }
  svg.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      act(e.target, e.shiftKey);
    }
  };
  svg.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const b = svg.getBoundingClientRect();
      zoom(
        Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018)),
        e.clientX - b.left,
        e.clientY - b.top,
      );
    },
    { passive: false },
  );
  $("zi").onclick = () => zoom(1.35);
  $("zo").onclick = () => zoom(1 / 1.35);
  $("fit").onclick = fit;
  for (const l of ["logical", "physical"])
    $(l).onclick = () => {
      view.level = l;
      for (const k of ["logical", "physical"]) $(k).setAttribute("aria-pressed", k === l);
      if (view.type === "overview" && l === "physical") go("all");
      else draw().then(info);
    };
  for (const k of ["props", "hubs", "areas"])
    $(k).onclick = () => {
      view[k] = !view[k];
      $(k).setAttribute("aria-pressed", view[k]);
      draw();
    };
  addEventListener("hashchange", route);
  addEventListener("resize", () => last && fit());

  (async () => {
    try {
      D = Schema.fromDocument(JSON.parse($("data").textContent));
      elk = new ELK();
      Schema.use(D);
      GROUPS = Schema.tops();
      view.props = Object.keys(D.entities).length <= Schema.FEW;
      $("props").setAttribute("aria-pressed", view.props);
      $("hubs").hidden = !D.stats.hubs.length;
      $("lv").hidden = !D.stats.merged;
      $("areas").hidden = !Object.values(D.entities).some((e) => e.ext.length);
      $("note").textContent = D.note;
      await document.fonts?.ready;
    } catch (e) {
      $("msg").textContent = "The schema could not be loaded. Reload the page to try again.";
      return;
    }
    G = D.groups;
    list();
    route();
  })();
}
