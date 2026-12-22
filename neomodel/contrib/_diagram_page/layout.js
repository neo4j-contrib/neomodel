/* Diagram data (neomodel.contrib.diagram) -> ELK graph -> SVG string. No state, no DOM changes. */
(function (G) {
  const esc = (s) =>
    String(s).replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const ROW = 18,
    SMALL = 40,
    FEW = 25;
  /* Text widths come from the fonts the reader really has; the constants are for running without a browser. */
  const ctx =
    typeof document === "undefined" ? null : document.createElement("canvas").getContext("2d");
  const seen = new Map();
  const wide = (s, size, kind) => {
    if (!ctx) return s.length * size * (kind === "d" ? 0.58 : 0.605);
    const k = kind + size + s;
    if (seen.has(k)) return seen.get(k);
    const css = getComputedStyle(document.documentElement);
    ctx.font = `${kind === "d" || kind === "mb" ? 700 : 400} ${size}px ${css.getPropertyValue(kind === "d" ? "--d" : "--m")}`;
    const w = ctx.measureText(s).width * 1.02;
    seen.set(k, w);
    return w;
  };
  const top = (g) => g.split("/")[0],
    leaf = (g) => g.split("/").pop();
  let TOPS = [],
    LEAVES = new Set();
  const use = (D) => {
    TOPS = [...new Set(D.groups.map(top))];
    LEAVES = new Set(D.groups);
  };
  const hue = (g) => "h" + (Math.max(0, TOPS.indexOf(top(g))) % 8);
  const clip = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

  /* The document describes objects, classes and links separately; drawing needs them joined per object. */
  function fromDocument(doc) {
    const flags = (p) =>
      ["required", "unique", "index", "fulltext_index", "vector_index"]
        .filter((f) => p[f])
        .map((f) => f.replace("_index", ""))
        .join(" ");
    const describe = (props) =>
      Object.fromEntries(Object.entries(props).map(([name, p]) => [name, [p.type, flags(p)]]));
    const entities = {},
      hubs = new Set();
    for (const [name, o] of Object.entries(doc.objects)) {
      const classes = o.classes.map((id) => [id, doc.classes[id]]),
        per = (f) => Object.fromEntries(classes.map(([id, c]) => [id, f(c)]));
      if (o.hub) hubs.add(name);
      entities[name] = {
        n: name,
        g: o.group,
        members: o.classes,
        abstract: o.abstract,
        hub: o.hub,
        ext: o.extends,
        base: o.shared_bases,
        int: o.internal.map((r) => [r.from, r.type, r.to, r.from_count, r.to_count]),
        props: per((c) => describe(c.properties)),
        labels: per((c) => c.labels),
        inh: classes.reduce((sum, [, c]) => sum + c.inherited_properties, 0),
        optional: [...new Set(classes.flatMap(([, c]) => c.optional_labels))].sort(),
        doc: (classes.map(([, c]) => c.description).find(Boolean) || "").split("\n")[0],
      };
    }
    const edges = doc.links.map((l) => {
      const t = {};
      for (const r of l.relationships)
        (t[r.type] ??= []).push([
          r.from,
          r.to,
          r.from_count,
          r.to_count,
          r.model,
          r.from_version ? "v" : "",
          r.to_version ? "v" : "",
          r.exclusion_group && r.exclusion_group.class + ":" + r.exclusion_group.name,
          !r.directed,
        ]);
      return { a: l.from, b: l.to, t };
    });
    const n = doc.stats;
    return {
      title: doc.title,
      note: doc.note,
      groups: doc.groups,
      entities,
      edges,
      models: Object.fromEntries(
        Object.entries(doc.relationship_models).map(([name, props]) => [name, describe(props)]),
      ),
      stats: {
        classes: n.classes,
        declared: n.declared_relationships,
        physical: n.distinct_relationships,
        pairs: n.links,
        hubs: [...hubs],
        merged: Object.values(entities).filter((e) => e.members.length > 1).length,
        entities: n.objects,
        pairsNoHub: edges.filter((e) => !hubs.has(e.a) && !hubs.has(e.b)).length,
      },
    };
  }

  function neighbours(D) {
    if (D._nb) return D._nb;
    const nb = {};
    for (const n in D.entities) nb[n] = new Set();
    for (const e of D.edges)
      if (e.a !== e.b) {
        nb[e.a].add(e.b);
        nb[e.b].add(e.a);
      }
    return (D._nb = nb);
  }

  /* v: {type:'overview'|'group'|'focus'|'all', g, set, level:'logical'|'physical', hubs, props, open:Set} */
  function build(D, v) {
    const E = D.entities,
      hubs = new Set(D.stats.hubs),
      nb = neighbours(D);
    const V = new Set(),
      S = new Set(v.set || []);
    if (v.type === "focus") {
      for (const s of S) {
        V.add(s);
        for (const o of nb[s]) if (!hubs.has(o) || v.hubs) V.add(o);
      }
    } else
      for (const n in E) if (v.type === "all" || E[n].g === v.g || top(E[n].g) === v.g) V.add(n);
    const isOpen = (n) =>
      E[n].members.length > 1 && (v.level === "physical" || (v.open && v.open.has(n)));
    const rows = {},
      edges = new Map(),
      stubs = {};
    let folded = 0;
    const id = (n, c) => (isOpen(n) ? "c:" + c : "e:" + n);
    const add = (a, b, t, s, e, pa, pb, ea, eb, more) => {
      const k = a + ">" + b;
      let x = edges.get(k);
      if (!x) edges.set(k, (x = { a, b, t: [], ea, eb }));
      if (!x.t.some((q) => q.t === t)) x.t.push({ t, s, e, pa, pb, ...more });
    };
    for (const { a, b, t } of D.edges) {
      const ia = V.has(a),
        ib = V.has(b);
      if (!ia && !ib) continue;
      if (v.type === "focus" && !S.has(a) && !S.has(b)) continue;
      const fold =
        !v.hubs &&
        a !== b &&
        (hubs.has(a) || hubs.has(b)) &&
        !S.has(a) &&
        !S.has(b) &&
        E[a].g !== E[b].g;
      for (const ty in t)
        for (const [ca, cb, s, e, model, pa, pb, xor, und] of t[ty]) {
          const more = { model, und, xor, xorEnd: xor && xor.startsWith(ca + ":") ? "a" : "b" };
          if (fold) {
            folded++;
            if (ia && !hubs.has(a)) (rows[id(a, ca)] ??= []).push(["↗", ty, b]);
            if (ib && !hubs.has(b)) (rows[id(b, cb)] ??= []).push(["↙", ty, a]);
            continue;
          }
          if (ia && ib) add(id(a, ca), id(b, cb), ty, s, e, pa, pb, a, b, more);
          else if (v.type === "group" && LEAVES.has(v.g)) {
            const o = ia ? b : a,
              sg = "s:" + E[o].g;
            (stubs[E[o].g] ??= new Set()).add(o);
            if (ia) add(id(a, ca), sg, ty, s, e, pa, pb, a, "", more);
            else add(sg, id(b, cb), ty, s, e, pa, pb, "", b, more);
          }
        }
    }
    const conts = {},
      roots = [];
    const grouped = !(v.type === "group" && LEAVES.has(v.g)) && D.groups.length > 1;
    const group = (n) => {
      if (!grouped) return roots;
      const g = E[n].g,
        title = v.type === "group" ? leaf(g) : g.replace("/", " › ");
      if (!conts[g])
        roots.push(
          (conts[g] = {
            id: "g:" + g,
            kind: "group",
            g,
            title,
            children: [],
            layoutOptions: { ...pad(46, 18), ...least(wide(title, 19, "d") + 40) },
          }),
        );
      return conts[g].children;
    };
    /* Inheritance: a class is nested in its parent's area when both are visible in the same logical group. */
    const parent = (n) =>
        v.areas === false
          ? undefined
          : E[n].ext.find((p) => V.has(p) && E[p].g === E[n].g && p !== n),
      area = {},
      kids = {};
    for (const n of V) {
      const p = parent(n);
      if (p) (kids[p] ??= []).push(n);
    }
    const node = (n) => {
      const e = E[n],
        ext = e.ext.filter((p) => p !== parent(n)),
        kin = { ...e, ext };
      if (!isOpen(n)) return card("e:" + n, n, kin, rows["e:" + n], v, e.members, S.has(n));
      for (const [a, t, b, s, en] of e.int) add("c:" + a, "c:" + b, t, s, en, "", "", n, n);
      return {
        id: "x:" + n,
        kind: "open",
        n,
        title: n,
        children: e.members.map((m) => card("c:" + m, m, kin, rows["c:" + m], v, [m], S.has(n))),
        layoutOptions: { ...pad(34, 12), ...least(wide(n, 14, "d") + 30) },
      };
    };
    /* parents before children, so an area exists before something is put in it */
    const done = new Set(),
      visit = (n) => {
        if (done.has(n)) return;
        done.add(n);
        const p = parent(n);
        if (p) visit(p);
        place1(n);
      };
    const place1 = (n) => {
      const p = parent(n),
        into = p ? area[p].children : group(n);
      const e = E[n];
      if (!kids[n]) {
        into.push(node(n));
        return;
      }
      const title = e.abstract
        ? "abstract " + n
        : e.members.length > 1
          ? n + " and its subclasses"
          : ":" + (e.labels[e.members[0]].slice(-1)[0] || n);
      area[n] = {
        id: "a:" + n,
        kind: "area",
        n,
        abstract: e.abstract,
        title,
        children: [node(n)],
        layoutOptions: { ...pad(32, 12), ...least(wide(title, 13, "d") + 30) },
      };
      into.push(area[n]);
    };
    for (const n of V) visit(n);
    for (const g in stubs)
      roots.push({
        id: "s:" + g,
        kind: "stub",
        g,
        title: leaf(g),
        sub:
          stubs[g].size +
          (stubs[g].size > 1 ? " objects" : " object") +
          (top(g) === g ? "" : " in " + top(g)),
        width: Math.max(wide(leaf(g), 14.5, "d"), 130) + 36,
        height: 46,
      });
    const big = count(roots) > SMALL && v.type !== "focus";
    /* In a small view, every relationship gets its own line. Otherwise those between the same two cards share one. */
    const split = !big && count(roots) <= FEW;
    const ed = [...edges.values()]
      .flatMap((x) => (split && x.t.length <= 4 ? x.t.map((t) => ({ ...x, t: [t] })) : [x]))
      .map((x, i) => {
        const one = x.t.length === 1 ? x.t[0] : null,
          model = one?.model && Object.entries(D.models[one.model] || {});
        const names = model?.map((p) => p[0]) || [],
          brief =
            names.length && !v.props
              ? ` {${names.slice(0, 2).join(", ")}${names.length > 2 ? ", …" : ""}}`
              : "";
        const txt = clip(one ? one.t : x.t[0].t, 34) + (one ? brief : " +" + (x.t.length - 1)),
          rowsM = v.props
            ? (model || [])
                .slice(0, 5)
                .map(([p, t]) => [p, t[0] + (t[1].includes("required") ? " !" : "")])
            : [];
        x.und = one?.und;
        x.xor = one?.xor;
        x.xorEnd = one?.xorEnd;
        const lw = Math.max(
          wide(txt, 10.5, "mb") + 14,
          ...rowsM.map((r) => wide(r[0] + r[1], 10.5, "m") + 32),
        );
        const labels = big
          ? []
          : [
              {
                kind: "t",
                text: txt,
                rows: rowsM,
                width: lw,
                height: 18 + (rowsM.length ? rowsM.length * 15 + 5 : 0),
                layoutOptions: {
                  "elk.edgeLabels.inline": "true",
                  "elk.edgeLabels.placement": "CENTER",
                },
              },
            ];
        if (one && !big)
          for (const [m, p, pl] of [
            [one.s, one.pa, "TAIL"],
            [one.e, one.pb, "HEAD"],
          ]) {
            const tx = m || "*";
            labels.push({
              kind: "m",
              text: tx,
              pin: p === "v",
              und: !m,
              width: tx.length * 7 + (p === "v" ? 16 : 4),
              height: 14,
              layoutOptions: { "elk.edgeLabels.placement": pl },
            });
          }
        return { id: "r" + i, sources: [x.a], targets: [x.b], labels, x };
      });
    return {
      graph: { id: "root", layoutOptions: opts(big), children: roots, edges: ed },
      folded,
      cards: count(roots),
      lines: ed.length,
    };
  }
  const count = (a) => a.reduce((n, c) => n + (c.children ? count(c.children) : 1), 0);
  const pad = (t, o) => ({ "elk.padding": `[top=${t},left=${o},bottom=${o},right=${o}]` });
  const least = (w) => ({
    "elk.nodeSize.constraints": "MINIMUM_SIZE",
    "elk.nodeSize.minimum": `(${Math.round(w)},40)`,
  });
  const opts = (big) => ({
    "elk.algorithm": "layered",
    "elk.direction": "RIGHT",
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.hierarchyHandling": "INCLUDE_CHILDREN",
    "elk.layered.spacing.nodeNodeBetweenLayers": big ? "44" : "24",
    "elk.spacing.nodeNode": "22",
    "elk.spacing.edgeNode": "14",
    "elk.spacing.edgeEdge": "9",
    "elk.layered.spacing.edgeNodeBetweenLayers": "14",
    "elk.layered.spacing.edgeEdgeBetweenLayers": "9",
    "elk.spacing.edgeLabel": "3",
    "elk.aspectRatio": "1.6",
    "elk.separateConnectedComponents": "true",
    "elk.spacing.componentComponent": "26",
    "elk.layered.nodePlacement.strategy": "BRANDES_KOEPF",
    "elk.layered.nodePlacement.bk.fixedAlignment": "BALANCED",
  });

  /* required, unique and indexed properties carry a short mark */
  const mark = (f) =>
    (f.includes("required") ? " !" : "") +
    (f.includes("unique") ? " UQ" : "") +
    (/index|fulltext|vector/.test(f) ? " IX" : "");

  function card(id, name, e, hubRows, v, members, sel) {
    const r = [],
      single = members.length === 1;
    if (v.props) {
      const all = [];
      for (const m of members)
        for (const p in e.props[m]) if (!all.some((q) => q[0] === p)) all.push([p, e.props[m][p]]);
      for (const p of all.slice(0, 7)) r.push(["p", p[0], p[1][0], p[1][1]]);
      if (all.length > 7) r.push(["n", "+ " + (all.length - 7) + " more properties"]);
    }
    const hr = {};
    for (const [d, t, h] of hubRows || []) (hr[d + h] ??= [d, h, []])[2].push(t);
    for (const k in hr) {
      const [d, h, t] = hr[k];
      r.push(["h", d, h, clip(t[0], 24) + (t.length > 1 ? " +" + (t.length - 1) : "")]);
    }
    const own = e.labels[members[0]].slice(-1)[0] || "";
    const sub = e.abstract
      ? "abstract"
      : single
        ? ":" + own + e.optional.map((o) => " :" + o + "?").join("")
        : members.length === 2
          ? members.map((m) => (m.startsWith(name) ? m.slice(name.length) || m : m)).join(" + ")
          : members.length + " classes merged";
    const ext =
      single && members[0] !== name
        ? ""
        : e.ext.length
          ? "extends " + e.ext.slice(0, 2).join(", ") + (e.ext.length > 2 ? ", …" : "")
          : "";
    const bare = single && !e.abstract && !e.optional.length && own === name,
      HH = bare ? 34 : 54;
    let w = Math.max(
      wide(name, 14.5, "d") + (e.hub ? 56 : 26),
      bare ? 0 : wide(sub, 10.5, "mb") + 40,
      wide(ext, 11, "m") + 24,
      120,
    );
    for (const x of r)
      w = Math.max(
        w,
        x[0] === "h"
          ? wide(x[1] + " " + x[2] + x[3], 11, "mb") + 44
          : x[0] === "p"
            ? wide(x[1], 11.5, "m") + wide(x[2] + mark(x[3]), 11, "m") + 44
            : wide(x[1], 11, "m") + 26,
      );
    return {
      id,
      kind: "card",
      name,
      n: Object.keys(e).length && e.n,
      g: e.g,
      sub,
      ext,
      rows: r,
      hub: e.hub,
      abstract: e.abstract,
      stack: !single,
      sel,
      width: Math.round(w),
      bare,
      HH,
      height: HH + (ext ? 15 : 0) + (r.length ? 8 + r.length * ROW : 0),
    };
  }

  /* Overview: groups are placed on rows, then rows, groups and subgroups are swapped while that shortens the links. */
  function arrange(D, weight) {
    const PER = Math.max(
        Math.min(4, D.groups.length),
        Math.min(6, Math.ceil(Math.sqrt(D.groups.length * 1.6))),
      ),
      nested = D.groups.some((g) => g.includes("/"));
    const blocks = nested
      ? TOPS.map((t) => ({ t, subs: D.groups.filter((g) => top(g) === t) }))
      : [{ t: "", subs: [...D.groups] }];
    let rows = [];
    for (const b of [...blocks].sort((a, z) => z.subs.length - a.subs.length)) {
      const n = Math.min(b.subs.length, PER),
        r = rows.find((r) => r.used + n <= PER && b.subs.length <= PER && r.lines === 1);
      if (r) {
        r.b.push(b);
        r.used += n;
      } else rows.push({ b: [b], used: n, lines: Math.ceil(b.subs.length / PER) });
    }
    const cost = () => {
      const at = {};
      let y = 0,
        c = 0;
      for (const r of rows) {
        const unit = PER / r.used;
        let x = 0;
        for (const b of r.b) {
          const cols = Math.min(b.subs.length, PER);
          b.subs.forEach(
            (g, i) => (at[g] = [(x + (i % PER) + 0.5) * unit, y + Math.floor(i / PER) * 1.3]),
          );
          x += cols;
        }
        y += r.lines * 1.3 + 0.5;
      }
      for (const [a, b, w] of weight) {
        const dy = Math.abs(at[a][1] - at[b][1]),
          dx = Math.abs(at[a][0] - at[b][0]);
        c += w * (dx + dy * 1.5 + (dy > 2.2 ? 3 : 0) + (dy < 0.1 && dx > 1.5 ? 1 : 0));
      }
      return c;
    };
    let best = cost(),
      again = true;
    const lists = [rows, ...rows.map((r) => r.b), ...blocks.map((b) => b.subs)];
    for (let pass = 0; again && pass < 30; pass++) {
      again = false;
      for (const l of lists)
        for (let i = 0; i < l.length; i++)
          for (let j = i + 1; j < l.length; j++) {
            [l[i], l[j]] = [l[j], l[i]];
            const c = cost();
            if (c < best - 1e-9) {
              best = c;
              again = true;
            } else [l[i], l[j]] = [l[j], l[i]];
          }
    }
    return { rows, PER, nested };
  }
  function overview(D, v) {
    const E = D.entities,
      hubs = new Set(D.stats.hubs),
      nb = neighbours(D),
      sg = {},
      W8 = {};
    for (const n in E) (sg[E[n].g] ??= []).push(n);
    for (const e of D.edges) {
      const a = E[e.a].g,
        b = E[e.b].g;
      if (a !== b && (v.hubs || (!hubs.has(e.a) && !hubs.has(e.b)))) {
        const k = [a, b].sort().join("|");
        W8[k] = (W8[k] || 0) + 1;
      }
    }
    const { rows, PER, nested } = arrange(
      D,
      Object.entries(W8).map(([k, w]) => [...k.split("|"), Math.sqrt(w)]),
    );
    const CW = 226,
      GX = 26,
      CH = 156,
      HEAD = nested ? 46 : 0,
      PADX = nested ? 18 : 0,
      GAP = 118,
      IN = 70,
      box = {},
      total = PER * CW + (PER - 1) * GX + 2 * PADX;
    let boxes = "",
      cards = "",
      y = 0,
      n = 0;
    for (const row of rows) {
      const cnt = row.used,
        cw = Math.min(CW * 1.5, (total - 2 * PADX * row.b.length - (cnt - 1) * GX) / cnt),
        bh = HEAD + row.lines * CH + (row.lines - 1) * IN + (nested ? 18 : 0);
      let x = 0;
      for (const b of row.b) {
        const cols = Math.min(b.subs.length, PER),
          bw = cols * cw + (cols - 1) * GX + 2 * PADX;
        if (nested)
          boxes += box_({ kind: "group", g: b.t, title: b.t, width: bw, height: bh }, x, y);
        b.subs.forEach((g, i) => {
          const list = sg[g].sort((p, q) => nb[q].size - nb[p].size),
            cls = list.reduce((s, m) => s + E[m].members.length, 0),
            cx = x + PADX + (i % PER) * (cw + GX),
            cy = y + HEAD + Math.floor(i / PER) * (CH + IN);
          const fitW = (s) => {
            while (wide(s, 11.5, "m") > cw - 24) s = s.slice(0, -2) + "…";
            return s;
          };
          const r = list.slice(0, 4).map((m) => ["l", fitW(m)]);
          if (list.length > 4) r.push(["n", "+ " + (list.length - 4) + " more"]);
          box["d:" + g] = [cx, cy, cw, CH];
          n++;
          cards += draw(
            {
              kind: "domain",
              id: "d:" + g,
              g,
              title: leaf(g),
              sub:
                list.length +
                (list.length > 1 ? " objects" : " object") +
                (cls > list.length ? ", " + cls + " classes" : ""),
              rows: r,
              width: cw,
              height: CH,
            },
            cx,
            cy,
          );
        });
        x += bw + GX;
      }
      y += bh + GAP;
    }
    const P = {};
    let folded = 0,
      lines = "",
      labs = "";
    for (const e of D.edges) {
      const a = E[e.a].g,
        b = E[e.b].g;
      if (a === b) continue;
      if (!v.hubs && (hubs.has(e.a) || hubs.has(e.b))) {
        folded++;
        continue;
      }
      const k = [a, b].sort().join("|"),
        x = (P[k] ??= { f: {}, n: 0 });
      x.f[a + "|" + b] = (x.f[a + "|" + b] || 0) + 1;
      x.n++;
    }
    const taken = [];
    for (const p of Object.values(P).sort((a, b) => a.n - b.n)) {
      const [a, b] = Object.entries(p.f)
          .sort((x, y) => y[1] - x[1])[0][0]
          .split("|"),
        q = box["d:" + a],
        z = box["d:" + b],
        w = 1 + Math.sqrt(p.n) * 0.9,
        at = `data-a="${esc(a)}" data-b="${esc(b)}"`,
        same = q[1] === z[1];
      let mx, my;
      if (same) {
        const x1 = q[0] + q[2] / 2,
          x2 = z[0] + z[2] / 2,
          yb = q[1] + q[3],
          d = 34 + Math.abs(x2 - x1) * 0.1;
        mx = (x1 + x2) / 2;
        my = yb + d * 0.75;
        lines +=
          `<path class="edge ov" ${at} style="stroke-width:${w.toFixed(1)}" d="M${x1} ${yb}C${x1} ${yb + d},${x2} ${yb + d},${x2} ${yb}"/>` +
          head([x2, yb + 20], [x2, yb], at);
      } else {
        const dn = z[1] > q[1],
          x1 = q[0] + q[2] / 2 + (z[0] - q[0]) * 0.06,
          y1 = dn ? q[1] + q[3] : q[1],
          x2 = z[0] + z[2] / 2 + (q[0] - z[0]) * 0.06,
          y2 = dn ? z[1] : z[1] + z[3],
          m = (y1 + y2) / 2;
        mx = (x1 + x2) / 2;
        my = m;
        lines +=
          `<path class="edge ov" ${at} style="stroke-width:${w.toFixed(1)}" d="M${x1} ${y1}C${x1} ${m},${x2} ${m},${x2} ${y2}"/>` +
          head([x2, y2 + (dn ? -20 : 20)], [x2, y2], at);
        if (Math.abs(y2 - y1) > 320) {
          mx = x1 * 0.84 + x2 * 0.16;
          my = y1 + (dn ? 62 : -62);
        }
      }
      if (p.n >= 3) {
        while (taken.some((t) => Math.abs(t[0] - mx) < 28 && Math.abs(t[1] - my) < 20)) mx += 30;
        taken.push([mx, my]);
        const t = String(p.n),
          lw = t.length * 7 + 14;
        labs += `<g class="rt" ${at}><rect x="${mx - lw / 2}" y="${my - 9}" width="${lw}" height="18" rx="3"/><text x="${mx}" y="${my + 4}" text-anchor="middle">${t}</text></g>`;
      }
    }
    return {
      svg: boxes + lines + cards + labs,
      w: total,
      h: y - GAP + 62,
      cards: n,
      lines: Object.keys(P).length,
      folded,
      box,
    };
  }

  function render(r) {
    const pos = {},
      box = {},
      boxes = [],
      cards = [],
      lines = [],
      labs = [];
    (function walk(ns, ox, oy) {
      for (const n of ns) {
        const x = ox + n.x,
          y = oy + n.y,
          inner = n.children || n.fixed;
        pos[n.id] = [x, y];
        box[n.id] = [x, y, n.width, n.height];
        if (inner) {
          if (n.kind !== "grid") boxes.push(box_(n, x, y));
          walk(inner, x, y);
        } else cards.push(draw(n, x, y));
      }
    })(r.children, 0, 0);
    const xors = {};
    for (const e of r.edges) {
      const [ox, oy] = pos[e.container] || [0, 0],
        x = e.x,
        w = x.n ? 1 + Math.log2(x.n) : 1.4,
        at = `data-a="${esc(x.ea || x.a)}" data-b="${esc(x.eb || x.b)}"`;
      for (const s of e.sections || []) {
        const p = [s.startPoint, ...(s.bendPoints || []), s.endPoint].map((q) => [
          q.x + ox,
          q.y + oy,
        ]);
        lines.push(
          `<path class="edge" ${at} style="stroke-width:${w.toFixed(1)}" d="M${p.map((q) => q.map((z) => z.toFixed(1)).join(" ")).join("L")}"/>` +
            (x.und ? "" : head(p[p.length - 2], p[p.length - 1], at)),
        );
        if (x.xor) {
          const q = x.xorEnd === "a" ? p : [...p].reverse(),
            d = Math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]) || 1,
            m = Math.min(23, d * 0.6) / d;
          (xors[x.xor] ??= []).push([
            q[0][0] + (q[1][0] - q[0][0]) * m,
            q[0][1] + (q[1][1] - q[0][1]) * m,
            at,
          ]);
        }
      }
      for (const l of e.labels || []) {
        const lx = l.x + ox,
          ly = l.y + oy;
        if (l.kind === "t")
          labs.push(
            `<g class="rt" ${at}><rect x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" width="${l.width.toFixed(1)}" height="${l.height}" rx="3"/><text x="${(lx + l.width / 2).toFixed(1)}" y="${(ly + 13).toFixed(1)}" text-anchor="middle">${esc(l.text)}</text>${l.rows?.length ? `<line x1="${lx.toFixed(1)}" x2="${(lx + l.width).toFixed(1)}" y1="${(ly + 18).toFixed(1)}" y2="${(ly + 18).toFixed(1)}"/>` : ""}${(l.rows || []).map((q, i) => `<text class="rp" x="${(lx + 7).toFixed(1)}" y="${(ly + 31 + i * 15).toFixed(1)}">${esc(q[0])}</text><text class="rp t" x="${(lx + l.width - 7).toFixed(1)}" y="${(ly + 31 + i * 15).toFixed(1)}" text-anchor="end">${esc(q[1])}</text>`).join("")}</g>`,
          );
        else
          labs.push(
            `<g class="ml" ${at}><text class="mult${l.und ? " und" : ""}" x="${(lx + 1).toFixed(1)}" y="${(ly + 11).toFixed(1)}">${esc(l.text)}</text>${l.pin ? `<rect class="pin" x="${(lx + l.width - 12).toFixed(1)}" y="${(ly + 1).toFixed(1)}" width="12" height="12" rx="3"/><text class="pint" x="${(lx + l.width - 6).toFixed(1)}" y="${(ly + 10).toFixed(1)}" text-anchor="middle">v</text>` : ""}</g>`,
          );
      }
    }
    /* {xor}: a dashed bracket across the ends that exclude each other */
    for (const q of Object.values(xors))
      if (q.length > 1) {
        q.sort((a, b) => a[1] - b[1] || a[0] - b[0]);
        const last = q[q.length - 1],
          up = Math.abs(last[1] - q[0][1]) > Math.abs(last[0] - q[0][0]),
          z = up ? q[0] : last;
        labs.push(
          `<g class="xor"><path d="M${q.map((p) => p[0].toFixed(1) + " " + p[1].toFixed(1)).join("L")}"/>${q.map((p) => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="3.6"/>`).join("")}<text x="${(z[0] + (up ? -16 : 8)).toFixed(1)}" y="${(z[1] + (up ? -8 : 4)).toFixed(1)}">{xor}</text></g>`,
        );
      }
    return {
      svg: boxes.join("") + lines.join("") + cards.join("") + labs.join(""),
      w: r.width,
      h: r.height,
      box,
    };
  }
  function head([ax, ay], [bx, by], at) {
    const d = Math.hypot(bx - ax, by - ay) || 1,
      ux = (bx - ax) / d,
      uy = (by - ay) / d,
      X = bx - ux * 9,
      Y = by - uy * 9;
    return `<polygon class="ah" ${at} points="${bx.toFixed(1)},${by.toFixed(1)} ${(X - uy * 4).toFixed(1)},${(Y + ux * 4).toFixed(1)} ${(X + uy * 4).toFixed(1)},${(Y - ux * 4).toFixed(1)}"/>`;
  }
  function box_(n, x, y) {
    if (n.kind === "open")
      return `<g class="openbox" data-n="${esc(n.n)}"><rect x="${x}" y="${y}" width="${n.width}" height="${n.height}" rx="9"/><text x="${x + 12}" y="${y + 21}">${esc(n.title)}</text></g>`;
    if (n.kind === "area")
      return `<g class="area${n.abstract ? " abs" : ""}" data-n="${esc(n.n)}"><rect x="${x}" y="${y}" width="${n.width}" height="${n.height}" rx="11"/><text x="${x + 12}" y="${y + 20}">${esc(n.title)}</text></g>`;
    return `<g class="lg ${hue(n.g)}" data-g="${esc(n.g)}"><rect x="${x}" y="${y}" width="${n.width}" height="${n.height}" rx="16"/><text x="${x + 18}" y="${y + 29}">${esc(n.title)}</text></g>`;
  }
  function draw(n, x, y) {
    const o = [],
      w = n.width,
      h = n.height;
    if (n.kind === "stub")
      return `<g class="stub ${hue(n.g)}" data-g="${esc(n.g)}" data-id="${esc(n.id)}" tabindex="0" role="button"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="23"/><text class="cn" x="${x + 18}" y="${y + 20}">${esc(n.title)}</text><text class="pt" x="${x + 18}" y="${y + 36}">${esc(n.sub)}</text></g>`;
    if (n.kind === "domain")
      o.push(
        `<g class="domain ${hue(n.g)}" data-g="${esc(n.g)}" data-id="${esc(n.id)}" tabindex="0" role="button">`,
      );
    else o.push(`<g class="ent" data-n="${esc(n.n)}" tabindex="0" role="button">`);
    if (n.stack)
      for (const i of [2, 1])
        o.push(
          `<rect class="card stackback" x="${x + 4 * i}" y="${y + 4 * i}" width="${w}" height="${h}" rx="7"/>`,
        );
    o.push(
      `<rect class="card${n.sel ? " sel" : ""}${n.hub ? " hub" : ""}${n.abstract ? " abs" : ""}" x="${x}" y="${y}" width="${w}" height="${h}" rx="7"/><text class="cn" x="${x + 12}" y="${y + 21}">${esc(n.name || n.title)}</text>`,
    );
    if (n.hub)
      o.push(`<text class="hubt" x="${x + w - 10}" y="${y + 20}" text-anchor="end">hub</text>`);
    if (n.kind === "domain")
      o.push(`<text class="pt" x="${x + 12}" y="${y + 40}">${esc(n.sub)}</text>`);
    else if (!n.bare) {
      const pw = wide(n.sub, 10.5, "mb") + 14;
      o.push(
        `<g class="pill ${n.stack ? "p-merge" : n.abstract ? "p-abs" : "p-own"}"><rect x="${x + 12}" y="${y + 29}" width="${pw}" height="17" rx="8.5"/><text x="${x + 12 + pw / 2}" y="${y + 41}" text-anchor="middle">${esc(n.sub)}</text></g>`,
      );
    }
    let ry = y + (n.HH || 54);
    if (n.ext) {
      o.push(`<text class="note" x="${x + 12}" y="${ry + 7}">${esc(n.ext)}</text>`);
      ry += 15;
    }
    if (n.rows.length) o.push(`<line class="rule" x1="${x}" y1="${ry}" x2="${x + w}" y2="${ry}"/>`);
    ry += 4;
    for (const q of n.rows) {
      const b = ry + 13;
      if (q[0] === "p")
        o.push(
          `<text class="pn" x="${x + 12}" y="${b}">${esc(q[1])}</text><text class="pt" x="${x + w - 12}" y="${b}" text-anchor="end">${esc(q[2])}<tspan class="flag">${mark(q[3] || "")}</tspan></text>`,
        );
      else if (q[0] === "h")
        o.push(
          `<text class="hr" x="${x + 12}" y="${b}">${q[1]} ${esc(q[2])}</text><text class="pt" x="${x + w - 12}" y="${b}" text-anchor="end">${esc(q[3])}</text>`,
        );
      else if (q[0] === "l") o.push(`<text class="pn" x="${x + 12}" y="${b}">${esc(q[1])}</text>`);
      else o.push(`<text class="note" x="${x + 12}" y="${b}">${esc(q[1])}</text>`);
      ry += ROW;
    }
    o.push("</g>");
    return o.join("");
  }
  /* Lay out left-to-right and top-to-bottom, keep whichever fits the viewport at the larger scale. */
  async function layout(elk, D, v, W, H) {
    if (v.type === "overview") {
      use(D);
      return overview(D, v);
    }
    use(D);
    const b = build(D, v);
    if (b.cards > SMALL && v.type !== "focus" && !LEAVES.has(v.type === "group" ? v.g : ""))
      return packed(elk, D, v, W, H);
    return best(elk, () => build(D, v), W, H);
  }
  /* ELK stacks unconnected nodes into one long column. Anything without a link is packed into a block instead. */
  function compact(graph) {
    const linked = new Set(graph.edges.flatMap((e) => [...e.sources, ...e.targets]));
    const free = (n) => !linked.has(n.id) && (n.children || []).every(free);
    const pack = (list, padT, padO, min = 0) => {
      const area = list.reduce((s, n) => s + (n.width + 16) * (n.height + 16), 0),
        goal = Math.max(min, Math.sqrt(area * 1.9), ...list.map((n) => n.width));
      let x = 0,
        y = 0,
        h = 0,
        w = 0;
      for (const n of list) {
        if (x && x + n.width > goal) {
          x = 0;
          y += h + 16;
          h = 0;
        }
        n.x = x + padO;
        n.y = y + padT;
        x += n.width + 16;
        h = Math.max(h, n.height);
        w = Math.max(w, x - 16);
      }
      return [Math.max(w, min) + 2 * padO, y + h + padT + padO];
    };
    const freeze = (n) => {
      if (!n.children) return;
      n.children.forEach(freeze);
      const t = +n.layoutOptions["elk.padding"].match(/top=(\d+)/)[1],
        o = +n.layoutOptions["elk.padding"].match(/left=(\d+)/)[1],
        min = +(n.layoutOptions["elk.nodeSize.minimum"] || "0").match(/\d+/)[0];
      n.fixed = tidy(n.children);
      delete n.children;
      [n.width, n.height] = pack(n.fixed, t, o, min - 2 * o);
      delete n.layoutOptions;
    };
    /* parent card first, then areas by height, then plain cards */
    const tidy = (l) => [l[0], ...l.slice(1).sort((a, b) => b.height - a.height)];
    const visit = (p) => {
      const loose = p.children.filter(free),
        rest = p.children.filter((n) => !free(n));
      rest.forEach((n) => n.children && visit(n));
      if (!loose.length) return;
      loose.forEach(freeze);
      if (loose.length === 1) return;
      const g = { id: "grid:" + p.id, kind: "grid", fixed: tidy(loose) };
      [g.width, g.height] = pack(g.fixed, 0, 0);
      p.children = [...rest, g];
    };
    visit(graph);
    return graph;
  }
  const swap = (ns) => {
    for (const c of ns || []) {
      const o = c.layoutOptions,
        m = o?.["elk.nodeSize.minimum"]?.match(/[\d.]+/g);
      if (m) o["elk.nodeSize.minimum"] = `(${m[1]},${m[0]})`;
      swap(c.children);
    }
  };
  /* Grow a card so that the texts at the ends of its lines have room on the side where the lines arrive. */
  function spread(graph, dir) {
    const ends = {};
    for (const e of graph.edges)
      if (e.labels.length > 1) {
        const [a, b] = [e.sources[0], e.targets[0]];
        if (a === b) continue;
        (ends[a] ??= [0, 0])[0]++;
        (ends[b] ??= [0, 0])[1]++;
      }
    const visit = (n) => {
      if (n.children) return n.children.forEach(visit);
      const most = Math.min(8, Math.max(...(ends[n.id] || [0])));
      if (most < 2) return;
      if (dir === "RIGHT") n.height = Math.max(n.height, (most + 1) * 18);
      else n.width = Math.max(n.width, (most + 1) * 38);
    };
    graph.children.forEach(visit);
  }
  async function best(elk, make, W, H) {
    let win = null;
    for (const dir of ["RIGHT", "DOWN"]) {
      const b = make();
      b.graph.layoutOptions["elk.direction"] = dir;
      spread(b.graph, dir);
      compact(b.graph);
      if (dir === "DOWN")
        swap(b.graph.children); /* ELK reads the minimum size before it turns the drawing */
      const r = render(await elk.layout(b.graph)),
        k = Math.min(W / r.w, H / r.h);
      if (!win || k > win.k * 1.08)
        win = { ...r, k, cards: b.cards, lines: b.lines, folded: b.folded };
    }
    return win;
  }
  /* Many groups: lay out each group alone, pack the groups on shelves, draw links between groups as light curves. */
  async function packed(elk, D, v, W, H) {
    const b = build(D, v),
      home = {},
      local = {},
      cross = [];
    const tag = (ns, g) =>
      ns.forEach((n) => {
        home[n.id] = g;
        if (n.children) tag(n.children, g);
      });
    const gs = b.graph.children
      .filter((c) => c.kind === "group")
      .sort((x, y) => TOPS.indexOf(top(x.g)) - TOPS.indexOf(top(y.g)));
    gs.forEach((g) => tag(g.children, g.g));
    for (const e of b.graph.edges) {
      const x = home[e.sources[0]],
        y = home[e.targets[0]];
      if (!x || !y) continue;
      x === y ? (local[x] ??= []).push(e) : cross.push(e);
    }
    const parts = [];
    for (const g of gs) {
      const copy = () => ({
        graph: structuredClone({
          id: "p",
          layoutOptions: { ...b.graph.layoutOptions },
          children: g.children,
          edges: local[g.g] || [],
        }),
      });
      parts.push({ g, r: await best(elk, copy, 1500, 1100) });
    }
    const shelf = (width, head, fs) => {
      let x = 0,
        y = 0,
        rowH = 0,
        w = 0;
      const at = [],
        gap = 40;
      for (const p of parts) {
        const pw = Math.max(p.r.w + 24, wide(p.g.title, fs, "d") + 40),
          ph = p.r.h + head + 12;
        if (x && x + pw > width) {
          x = 0;
          y += rowH + gap;
          rowH = 0;
        }
        at.push([x, y, pw, ph]);
        x += pw + gap;
        rowH = Math.max(rowH, ph);
        w = Math.max(w, x - gap);
      }
      return { at, w, h: y + rowH, k: Math.min(W / w, H / (y + rowH)) };
    };
    let fit = null,
      head = 46,
      fs = 19;
    for (let pass = 0; pass < 3; pass++) {
      fit = null;
      for (let w = 1200; w < 26000; w *= 1.06) {
        const s = shelf(w, head, fs);
        if (!fit || s.k > fit.k) fit = s;
      }
      fs = Math.max(19, 14 / fit.k);
      head = fs * 1.7;
    }
    {
      let w0 = fit;
      for (let w = 1200; w < 26000; w *= 1.04) {
        const s = shelf(w, head, fs);
        if (s.k > (w0 === fit ? 0 : w0.k)) w0 = s;
      }
      fit = w0;
    }
    const box = {};
    let svg = "",
      body = "";
    parts.forEach((p, i) => {
      const [x, y, w, h] = fit.at[i],
        ox = x + 12,
        oy = y + head;
      svg += `<g class="lg ${hue(p.g.g)}" data-g="${esc(p.g.g)}"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="16"/><text x="${x + 16}" y="${y + fs * 1.15}" style="font-size:${fs.toFixed(1)}px">${esc(p.g.title)}</text></g>`;
      body += `<g transform="translate(${ox.toFixed(1)} ${oy.toFixed(1)})">${p.r.svg}</g>`;
      for (const id in p.r.box) {
        const q = p.r.box[id];
        box[id] = [q[0] + ox, q[1] + oy, q[2], q[3]];
      }
    });
    for (const e of cross)
      svg += curve(
        box[e.x.a],
        box[e.x.b],
        1.4,
        `data-a="${esc(e.x.ea || "")}" data-b="${esc(e.x.eb || "")}"`,
        "edge cross",
      );
    return {
      box,
      svg: svg + body,
      w: fit.w,
      h: fit.h,
      k: fit.k,
      cards: b.cards,
      lines: b.lines,
      folded: b.folded,
      cross: cross.length,
    };
  }
  function curve(p, q, w, at, cls) {
    if (!p || !q) return "";
    const cx = p[0] + p[2] / 2,
      cy = p[1] + p[3] / 2,
      dx = q[0] + q[2] / 2 - cx,
      dy = q[1] + q[3] / 2 - cy,
      hz = Math.abs(dx) > Math.abs(dy) * 1.4;
    const a = hz ? [dx > 0 ? p[0] + p[2] : p[0], cy] : [cx, dy > 0 ? p[1] + p[3] : p[1]],
      b = hz ? [dx > 0 ? q[0] : q[0] + q[2], cy + dy] : [cx + dx, dy > 0 ? q[1] : q[1] + q[3]];
    const m = hz
      ? [
          [(a[0] + b[0]) / 2, a[1]],
          [(a[0] + b[0]) / 2, b[1]],
        ]
      : [
          [a[0], (a[1] + b[1]) / 2],
          [b[0], (a[1] + b[1]) / 2],
        ];
    return (
      `<path class="${cls}" ${at} style="stroke-width:${w}" d="M${a.map(Math.round)}C${m.flat().map(Math.round)},${b.map(Math.round)}"/>` +
      head(m[1], b, at + (cls.includes("cross") ? ' data-x="1"' : ""))
    );
  }
  G.Schema = {
    fromDocument,
    layout,
    use,
    neighbours,
    esc,
    top,
    leaf,
    hue,
    mark,
    SMALL,
    FEW,
    tops: () => TOPS,
  };
})(typeof window === "undefined" ? globalThis : window);
