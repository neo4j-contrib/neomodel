"""
Regenerate the pictures of doc/source/diagram.rst in doc/source/_static/diagram.

Run it from the root of the repository after a change to the diagram page. It needs
neomodel to be installed and Node.js. The pictures are drawn by the page's own code.
"""

import json
import re
import subprocess
from html import escape
from pathlib import Path

from neomodel import (
    DateTimeProperty,
    IntegerProperty,
    One,
    OneOrMore,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    StructuredRel,
    ZeroOrMore,
    ZeroOrOne,
)
from neomodel.contrib.diagram import build_diagram

ROOT = Path(__file__).parents[1]
PAGE = ROOT / "neomodel" / "contrib" / "_diagram_page"
OUT = ROOT / "doc" / "source" / "_static" / "diagram"


class AuditRel(StructuredRel):
    changed_at = DateTimeProperty()
    changed_by = StringProperty()


class LineRel(StructuredRel):
    quantity = IntegerProperty(required=True)


class Store(StructuredNode):
    __module__ = "shop.people"
    city = StringProperty()


class Employee(StructuredNode):
    __module__ = "shop.people"
    badge = StringProperty(unique_index=True)
    works_in = RelationshipTo(Store, "WORKS_IN", cardinality=One)


class Customer(StructuredNode):
    __module__ = "shop.people"
    name = StringProperty(required=True)
    prefers = RelationshipTo(Store, "PREFERS", cardinality=ZeroOrOne)


class CategoryValue(StructuredNode):
    __module__ = "shop.catalog"
    name = StringProperty()


class CategoryRoot(StructuredNode):
    __module__ = "shop.catalog"
    versions = RelationshipTo(CategoryValue, "HAS_VERSION", cardinality=OneOrMore)


class ProductValue(StructuredNode):
    __module__ = "shop.catalog"
    title = StringProperty(required=True)


class ProductDraft(StructuredNode):
    __module__ = "shop.catalog"


class ProductRoot(StructuredNode):
    __module__ = "shop.catalog"
    sku = StringProperty(unique_index=True)
    versions = RelationshipTo(ProductValue, "HAS_VERSION", cardinality=OneOrMore)
    latest = RelationshipTo(ProductValue, "LATEST", cardinality=One)
    draft = RelationshipTo(ProductDraft, "HAS_DRAFT", cardinality=ZeroOrOne)
    created_by = RelationshipTo(Employee, "CREATED_BY", cardinality=One)
    sold_in = RelationshipTo(Store, "SOLD_IN", cardinality=ZeroOrMore)


class Supplier(StructuredNode):
    __module__ = "shop.supply"
    name = StringProperty()
    created_by = RelationshipTo(Employee, "CREATED_BY", cardinality=One)
    supplies = RelationshipTo(
        ProductRoot, "SUPPLIES", cardinality=ZeroOrMore, model=AuditRel
    )
    delivers = RelationshipTo(Store, "DELIVERS_TO", cardinality=ZeroOrMore)


class CardPayment(StructuredNode):
    __module__ = "shop.sales"
    last_digits = StringProperty()


class Invoice(StructuredNode):
    __module__ = "shop.sales"
    number = StringProperty()


class Order(StructuredNode):
    __module__ = "shop.sales"
    placed_at = DateTimeProperty()
    lines = RelationshipTo(
        ProductValue, "CONTAINS", cardinality=OneOrMore, model=LineRel
    )
    by_card = RelationshipTo(CardPayment, "PAID_BY", cardinality=ZeroOrOne)
    by_invoice = RelationshipTo(Invoice, "INVOICED_AS", cardinality=ZeroOrOne)
    placed_in = RelationshipTo(Store, "PLACED_IN", cardinality=One)


PRODUCT = [ProductRoot, ProductValue]
PAIRS = [*PRODUCT, CategoryRoot, CategoryValue]
MATCH = {"match": ["{name}Root", "{name}Value"]}
HIDE = {**MATCH, "hide": ["HAS_VERSION", "LATEST"]}
DRAFTS = {
    "match": ["{name}Root", "{name}Value", "{name}Draft"],
    "hide": ["HAS_VERSION", "LATEST", "HAS_DRAFT"],
}
PRODUCTS = {"versioned": {**HIDE, "only": ["Product"]}}
EVERYTHING = [Customer, Employee, Store, *PRODUCT, Supplier, Order]
GROUPS = {
    "People": {"modules": ["shop.people"]},
    "Catalog": {"modules": ["shop.catalog"]},
    "Sales": {"classes": ["Store"], "modules": ["shop.sales"]},
}
ONE = {"Shop": {"modules": ["*"]}}
NESTED = {
    "People": {"modules": ["shop.people"]},
    "Catalog/Products": {"modules": ["shop.catalog"]},
    "Catalog/Supply": {"modules": ["shop.supply"]},
}


def merge(**rule):
    return {"merge": {"versioned": rule}}


# file name: (classes, view options, [(caption, drawing rules), ...])
PICTURES = {
    "hide": (
        [Supplier, Employee, *PRODUCT],
        {},
        [
            ("Without", {"merge": PRODUCTS}),
            (
                'hide = ["CREATED_BY"]',
                {"merge": PRODUCTS, "diagram": {"hide": ["CREATED_BY"]}},
            ),
        ],
    ),
    "plain_models": (
        [Supplier, *PRODUCT],
        {"props": True},
        [
            ("Without", {"merge": PRODUCTS}),
            (
                'plain_models = ["AuditRel"]',
                {"merge": PRODUCTS, "diagram": {"plain_models": ["AuditRel"]}},
            ),
        ],
    ),
    "merge": (
        PRODUCT,
        {"props": True},
        [
            ("Without a rule", {}),
            ("match", merge(**MATCH)),
            ("match and hide", merge(**HIDE)),
        ],
    ),
    "classes": (
        [Order, CardPayment, Invoice],
        {},
        [
            ("Without a rule", {}),
            (
                'classes and name = "Payment"',
                merge(classes=["CardPayment", "Invoice"], name="Payment"),
            ),
        ],
    ),
    "only": (
        PAIRS,
        {},
        [
            ("Without only", merge(**HIDE)),
            ('only = ["Product"]', merge(**HIDE, only=["Product"])),
        ],
    ),
    "min": (
        [*PAIRS, ProductDraft],
        {},
        [
            ("Without min: all three must exist", merge(**DRAFTS)),
            ("min = 2", merge(**DRAFTS, min=2)),
        ],
    ),
    "version": (
        [Order, Supplier, *PRODUCT],
        {},
        [
            ("Without version", merge(**HIDE)),
            ('version = ["*Value"]', merge(**HIDE, version=["*Value"])),
        ],
    ),
    "groups": (
        [Customer, Store, *PRODUCT, Order],
        {"type": "all"},
        [
            ("Without groups: one per module", {"merge": PRODUCTS}),
            ("With the rules", {"merge": PRODUCTS, "groups": GROUPS}),
        ],
    ),
    "nested_groups": (
        EVERYTHING[:-1],
        {"type": "overview"},
        [("Overview", {"merge": PRODUCTS, "groups": NESTED})],
    ),
    "hubs": (
        [Employee, Store, *PRODUCT, Order],
        {"type": "all"},
        [
            ("Without", {"merge": PRODUCTS}),
            (
                'classes = ["Store"]',
                {"merge": PRODUCTS, "hubs": {"classes": ["Store"]}},
            ),
        ],
    ),
}

LAYOUT = """
const [page] = process.argv.slice(1);
const ELK = require(page + "/elk.bundled.js");
require(page + "/layout.js");
(async () => {
  const out = [];
  for (const [doc, view] of JSON.parse(require("fs").readFileSync(0))) {
    const v = {g: doc.groups[0], set: [], level: "logical", ...view};
    out.push(await Schema.layout(new ELK(), Schema.fromDocument(doc), v, 420, 480));
  }
  console.log(JSON.stringify(out.map(({svg, w, h}) => ({svg, w, h}))));
})();
"""


def styles():
    """The page's own styles for the diagram, in light colours."""
    page = (PAGE / "index.html").read_text(encoding="utf-8")
    values = dict(re.findall(r"--([\w-]+):\s*([^;]+);", page))
    css = page[page.index("/* diagram */") : page.index("</style>")]
    css = re.sub(r"var\(--([\w-]+)\)", lambda m: values[m[1]], css)
    css = re.sub(r"light-dark\(([^,()]+),[^)]+\)", r"\1", css)
    return re.sub(r"\s+", " ", css)


def compose(panels, css):
    """Panels in rows that fit the width of the docs."""
    pad, head, gap, limit = 14, 30, 14, 760
    rows, used = [[]], 0
    for caption, p in panels:
        w = round(max(p["w"], 7.6 * len(caption)) + 2 * pad)
        if rows[-1] and used + w > limit:
            rows.append([])
            used = 0
        rows[-1].append((caption, p, w))
        used += w + gap
    parts, y, width = [], 0, 0
    for row in rows:
        x, h = 0, round(max(p["h"] for _, p, _ in row) + head + pad)
        for caption, p, w in row:
            parts.append(
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#f4f6f5"/>'
                f'<text class="caption" x="{x + pad}" y="{y + 20}">{escape(caption)}'
                f'</text><g transform="translate({x + pad} {y + head})">{p["svg"]}</g>'
            )
            x += w + gap
        width, y = max(width, x - gap), y + h + gap
    height = y - gap
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" id="svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}">'
        f"<style>{css} #svg .caption {{ font-size: 12.5px; font-weight: 600; "
        f"fill: #3b4845; }}</style>{''.join(parts)}</svg>\n"
    )


def main():
    jobs = []
    for classes, view, panels in PICTURES.values():
        for _, config in panels:
            # One group, unless the picture is about groups: nothing else to look at.
            kind = view.get("type", "group")
            if kind == "group":
                config = {"groups": ONE, **config}
            diagram = build_diagram(classes, config)
            jobs.append([diagram, {"type": kind, **view}])
    drawn = iter(
        json.loads(
            subprocess.run(
                ["node", "-e", LAYOUT, str(PAGE)],
                input=json.dumps(jobs),
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        )
    )
    css = styles()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (_, _, panels) in PICTURES.items():
        svg = compose([(caption, next(drawn)) for caption, _ in panels], css)
        (OUT / f"{name}.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    main()
