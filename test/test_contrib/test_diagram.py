"""
Tests for the diagram data export (neomodel.contrib.diagram).

Like the ontology export, it only introspects class definitions and handles sync
and async classes in one pass, so these tests are hand-written here rather than
under test/async_ and need no database.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from neomodel import (
    ArrayProperty,
    FloatProperty,
    FulltextIndex,
    One,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    VectorIndex,
    ZeroOrMore,
)
from neomodel.contrib.diagram import (
    _module_titles,
    build_diagram,
    discover_classes,
    draft_config,
    load_config,
    to_html,
    to_json,
)

VERSIONED = {
    "match": ["{name}Root", "{name}Value"],
    "hide": ["DIAG_HAS_VERSION", "LATEST*"],
    "version": ["*Value"],
}


@pytest.fixture(scope="module")
def models():
    # Imported lazily: see the diagram_models docstring.
    from test.test_contrib import diagram_models

    return diagram_models


@pytest.fixture
def plain(models):
    return build_diagram(models.CLASSES)


def _rels(diagram, rel_type):
    return [
        rel
        for link in diagram["links"]
        for rel in link["relationships"]
        if rel["type"] == rel_type
    ]


def _rel(diagram, rel_type):
    found = _rels(diagram, rel_type)
    assert len(found) == 1, found
    return found[0]


# --- reading the classes


def test_without_rules_each_class_is_an_object(plain, models):
    # DiagPlainBase is a base for everything and has no link of its own, but all
    # its subclasses are in one module, so it is kept next to them.
    assert set(plain["objects"]) == {cls.__name__ for cls in models.CLASSES}
    assert plain["groups"] == ["diagram_models"]
    assert all(not obj["hub"] for obj in plain["objects"].values())


def test_class_details(plain):
    person = plain["classes"]["DiagPerson"]
    assert person["labels"] == ["DiagPerson"]
    assert person["optional_labels"] == ["DiagVip"]
    assert person["bases"] == ["DiagPlainBase"]
    assert person["description"] == "Someone.\n\nSecond paragraph."
    assert person["properties"] == {
        "name": {"type": "string", "required": True, "index": True},
        "email": {"type": "string", "unique": True},
        "born": {"type": "date"},
        "seen_at": {"type": "datetime"},
        "tags": {"type": "list<string>"},
    }
    manager = plain["classes"]["DiagManager"]
    assert manager["labels"] == ["DiagPerson", "DiagManager"]
    assert list(manager["properties"]) == ["level"]
    assert manager["inherited_properties"] == 5
    auditable = plain["classes"]["DiagAuditable"]
    assert auditable["abstract"]
    assert auditable["labels"] == []


def test_two_sided_relationship_is_joined(plain):
    rel = _rel(plain, "DIAG_WORKS_AT")
    assert (rel["from"], rel["to"]) == ("DiagPerson", "DiagStore")
    # A person works at 1..* stores, a store has 0..* staff.
    assert rel["to_count"] == "1..*"
    assert rel["from_count"] == "0..*"
    assert rel["directed"]


def test_more_specific_relationship_model_wins(plain):
    assert _rel(plain, "DIAG_WORKS_AT")["model"] == "DiagDetailedEmployment"
    assert plain["relationship_models"]["DiagDetailedEmployment"] == {
        "since": {"type": "date", "required": True},
        "role": {"type": "string"},
    }


def test_conflicting_relationship_models_are_reported(plain):
    assert {r["model"] for r in _rels(plain, "DIAG_HAS_VERSION") if "model" in r} == {
        "DiagDetailedEmployment"
    }
    assert any(
        "DiagOther conflicts with DiagDetailedEmployment" in w
        for w in plain["warnings"]
    )


def test_undirected_relationship(plain):
    rel = _rel(plain, "PARTNER")
    assert not rel["directed"]
    counts = {rel["from"]: rel["from_count"], rel["to"]: rel["to_count"]}
    # A card has at most one cash partner, a cash node exactly one card partner.
    assert counts == {"DiagCash": "0..1", "DiagCard": "1"}


def test_inherited_and_mixin_relationships_appear_once(plain):
    assert _rel(plain, "AUDITED_BY")["from"] == "DiagStore"
    assert _rel(plain, "CREATED_BY")["from"] == "DiagAuditable"
    assert "note" in plain["classes"]["DiagStore"]["properties"]
    assert "note" not in plain["classes"]["DiagFlagship"]["properties"]
    stats = plain["stats"]
    assert stats["declared_relationships"] == (
        stats["inherited_relationships"] + stats["distinct_relationships"] + 3
    )  # WORKS_AT, PARTNER and HAS_VERSION are each declared on both ends


def test_exclusion_group(plain):
    expected = {"class": "DiagStore", "name": "payment"}
    assert _rel(plain, "PAID_BY")["exclusion_group"] == expected
    assert _rel(plain, "PAID_IN")["exclusion_group"] == expected


def test_async_classes(plain):
    assert _rel(plain, "NEXT")["from"] == "DiagAsyncThing"


def test_subset_reports_missing_targets(models):
    diagram = build_diagram([models.DiagCard, models.DiagManager])
    assert diagram["links"] == []
    assert any("DiagCash is not in the diagram" in w for w in diagram["warnings"])
    # The parents are not in the diagram, so the class shows all it has.
    assert "name" in diagram["classes"]["DiagManager"]["properties"]


def test_unknown_target_is_reported(models):
    from neomodel import RelationshipTo

    class DiagDangling(StructuredNode):
        nowhere = RelationshipTo("DiagDoesNotExist", "NOWHERE")

    diagram = build_diagram([DiagDangling])
    assert diagram["links"] == []
    assert len(diagram["warnings"]) == 1
    assert "DiagDangling.nowhere: target class not found" in diagram["warnings"][0]


def test_same_class_name_in_two_modules():
    one = type("DiagTwin", (StructuredNode,), {"__module__": "one.models"})
    two = type("DiagTwin", (StructuredNode,), {"__module__": "two.models"})
    diagram = build_diagram([one, two])
    assert set(diagram["objects"]) == {"one.models.DiagTwin", "two.models.DiagTwin"}
    assert diagram["groups"] == ["one", "two"]


def test_discovery_leaves_out_neomodel_classes(models):
    found = discover_classes()
    assert models.DiagAuditable in found
    assert models.DiagAsyncThing in found
    assert not [c for c in found if c.__module__.startswith("neomodel.")]


# --- drawing rules


def test_merge(models):
    diagram = build_diagram(models.CLASSES, {"merge": {"versioned": VERSIONED}})
    product = diagram["objects"]["DiagProduct"]
    assert product["classes"] == ["DiagProductRoot", "DiagProductValue"]
    assert product["extends"] == ["DiagAuditable"]
    assert {rel["type"] for rel in product["internal"]} == {
        "DIAG_HAS_VERSION",
        "LATEST",
    }
    # Not listed in "hide", so it stays visible as a link from the object to itself.
    replaced = _rel(diagram, "REPLACED_BY")
    assert replaced["to_version"]
    assert "from_version" not in replaced
    assert _rel(diagram, "DIAG_SOLD_IN")["from_version"]
    assert diagram["stats"]["hidden_relationships"] == 4


def test_merge_rule_options(models):
    rules = {
        "only": {**VERSIONED, "only": ["DiagTag"]},
        "named": {"classes": ["DiagCard", "DiagCash"], "name": "Payment"},
        "partial": {"match": ["{name}Store", "{name}Flagship", "{name}X"], "min": 2},
    }
    objects = build_diagram(models.CLASSES, {"merge": rules})["objects"]
    assert "DiagTag" in objects
    assert "DiagProduct" not in objects
    assert objects["Payment"]["classes"] == ["DiagCard", "DiagCash"]
    assert objects["Diag"]["classes"] == ["DiagStore", "DiagFlagship"]


def test_merged_name_already_taken(models):
    rule = {"classes": ["DiagCard", "DiagCash"], "name": "DiagStore"}
    diagram = build_diagram(models.CLASSES, {"merge": {"x": rule}})
    assert diagram["objects"]["DiagStore"]["classes"] == ["DiagStore"]
    assert "DiagStore (merged)" in diagram["objects"]
    assert any("'DiagStore' is taken" in w for w in diagram["warnings"])


def test_abstract_and_concrete_classes_never_merge(models):
    rule = {"classes": ["DiagAuditable", "DiagPerson"]}
    diagram = build_diagram(models.CLASSES, {"merge": {"x": rule}})
    assert "x" not in diagram["objects"]
    assert "merge rule 'x' matches nothing" in diagram["warnings"]


def test_groups(models):
    config = {
        "groups": {
            "Shop/People": {"classes": ["DiagPerson", "DiagManager"]},
            "Money": {"classes": ["DiagCa*"]},
            "Shop/Rest": {"modules": ["*.diagram_models"]},
            "Unused": {"modules": ["nope"]},
        }
    }
    diagram = build_diagram(models.CLASSES, config)
    # Groups below one top-level group are kept together.
    assert diagram["groups"] == ["Shop/People", "Shop/Rest", "Money"]
    assert diagram["objects"]["DiagCash"]["group"] == "Money"
    assert "group 'Unused' is empty" in diagram["warnings"]


def test_ungrouped_objects_are_placed_by_module(models):
    config = {"groups": {"A/B": {"classes": ["DiagPerson"]}}}
    diagram = build_diagram(models.CLASSES, config)
    assert diagram["objects"]["DiagStore"]["group"] == "Other/diagram_models"
    assert any("in no group" in w and "DiagStore" in w for w in diagram["warnings"])


def test_abstract_class_shared_by_several_groups(models):
    config = {
        "groups": {
            "People": {"classes": ["DiagPerson", "DiagManager"]},
            "Rest": {"modules": ["*"]},
        }
    }
    diagram = build_diagram(models.CLASSES, config)
    # No link and subclasses in two groups: not drawn, but still described.
    assert "DiagPlainBase" not in diagram["objects"]
    assert "DiagPlainBase" in diagram["classes"]
    assert diagram["objects"]["DiagPerson"]["shared_bases"] == ["DiagPlainBase"]
    assert diagram["objects"]["DiagPerson"]["extends"] == []


def test_diagram_options_and_hubs(models):
    config = {
        "diagram": {
            "title": "Shop",
            "hide": ["PAID_*"],
            "plain_models": ["DiagOther"],
        },
        "hubs": {"classes": ["DiagStore", "Ghost"]},
    }
    diagram = build_diagram(models.CLASSES, config)
    assert diagram["title"] == "Shop"
    assert not _rels(diagram, "PAID_BY")
    assert "model" not in _rel(diagram, "DIAG_SOLD_IN")
    assert diagram["objects"]["DiagStore"]["hub"]
    assert "hub 'Ghost' is not an object" in diagram["warnings"]


@pytest.mark.parametrize(
    "config, message",
    [
        ({"group": {}}, r"Unknown table \[group\]"),
        ({"hubs": {"class": []}}, r"Unknown key 'class' in \[hubs\]"),
        ({"hubs": {"classes": "Study"}}, "must be of type list"),
        ({"hubs": {"classes": [1]}}, "must be a list of strings"),
        ({"groups": {"A": []}}, r"\[groups.A\] must be a table"),
        ({"merge": {"x": {"hide": []}}}, "either 'match' or 'classes'"),
        ({"merge": {"x": {"match": ["Root"]}}}, "must contain {name}"),
    ],
)
def test_invalid_config(config, message):
    with pytest.raises(ValueError, match=message):
        build_diagram([], config)


@pytest.mark.parametrize(
    "modules, titles",
    [
        (["shop.models"], ["models"]),
        (["shop.sales", "shop.people"], ["sales", "people"]),
        (["shop.sales.models", "shop.people.models"], ["sales", "people"]),
        (["shop", "shop.people"], ["shop", "shop.people"]),
        (["a.x.models", "b.x.models"], ["a", "b"]),
    ],
)
def test_module_titles(modules, titles):
    assert list(_module_titles(modules).values()) == titles


# --- output


def test_json_round_trip(plain):
    assert json.loads(to_json(plain)) == plain


def test_load_config_errors(tmp_path):
    path = tmp_path / "diagram.toml"
    path.write_text("[hubs\n")
    with pytest.raises(ValueError):
        load_config(path)
    path.write_text("[hub]\n")
    with pytest.raises(ValueError, match="Unknown table"):
        load_config(path)


def test_draft_config_can_be_loaded(models, tmp_path):
    other = type("DiagElsewhere", (StructuredNode,), {"__module__": "shop.sales"})
    classes = [*models.CLASSES, other]
    path = tmp_path / "diagram.toml"
    path.write_text(draft_config(classes), encoding="utf-8")
    config = load_config(path)
    # REPLACED_BY links only one of the two pairs, so it is not hidden.
    assert config["merge"]["versioned"] == {
        **VERSIONED,
        "hide": ["DIAG_HAS_VERSION", "LATEST"],
    }
    assert "REPLACED_BY" in path.read_text(encoding="utf-8")
    assert len(config["groups"]) == 2
    diagram = build_diagram(classes, config)
    assert "DiagTag" in diagram["objects"]
    assert not [w for w in diagram["warnings"] if "conflicts" not in w]


def _page_data(page):
    found = re.search(r'<script type="application/json" id="data">(.*?)</script>', page)
    return json.loads(found[1])


def test_html_is_one_self_contained_file(models):
    diagram = build_diagram(models.CLASSES, {"diagram": {"title": "Shop"}})
    page = to_html(diagram)
    assert _page_data(page) == json.loads(to_json(diagram))
    assert "<title>Shop</title>" in page
    # data, elkjs, layout.js and app.js, all inline
    assert page.count("<script") == page.count("</script>") == 4
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=", page)
    assert not re.search("<!--[A-Z]+-->|__TITLE__", page)
    # Required by the licence of elkjs.
    assert "EPL-2.0" in page
    assert "https://github.com/kieler/elkjs" in page


def test_html_escapes_text_from_the_models():
    evil = "</script><script>alert(1)</script><!--APP-->"
    prop = StringProperty(help_text=evil)
    node = type("DiagEvil", (StructuredNode,), {"__doc__": evil, "name": prop})
    diagram = build_diagram([node], {"diagram": {"title": evil}})
    page = to_html(diagram)
    assert "<script>alert(1)" not in page
    assert page.count("<script") == 4
    assert _page_data(page)["title"] == evil


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_page_can_lay_out_the_data(models, tmp_path):
    """The page's JavaScript understands the document that Python writes."""
    config = {"merge": {"versioned": VERSIONED}, "hubs": {"classes": ["DiagStore"]}}
    diagram = build_diagram(models.CLASSES, config)
    (tmp_path / "data.json").write_text(to_json(diagram), encoding="utf-8")
    page = Path(__file__).parents[2] / "neomodel" / "contrib" / "_diagram_page"
    code = """
        const [page, data] = process.argv.slice(1);
        const ELK = require(page + "/elk.bundled.js");
        require(page + "/layout.js");
        const doc = Schema.fromDocument(JSON.parse(require("fs").readFileSync(data)));
        const view = {type: "all", g: "", set: [], props: true, hubs: true};
        (async () => {
          const out = {};
          for (const level of ["logical", "physical"])
            out[level] = (await Schema.layout(new ELK(), doc, {...view, level}, 1200, 800)).svg;
          console.log(JSON.stringify(out));
        })();
    """
    result = subprocess.run(
        ["node", "-e", code, str(page), str(tmp_path / "data.json")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    drawn = json.loads(result.stdout)
    for svg in drawn.values():
        assert "NaN" not in svg
        assert "undefined" not in svg
    for name in diagram["objects"]:
        assert f'data-n="{name}"' in drawn["logical"]
    for link in diagram["links"]:
        for relationship in link["relationships"]:
            assert relationship["type"] in drawn["logical"]


def test_script(tmp_path):
    root = Path(__file__).parents[2]
    script = [sys.executable, "-m", "neomodel.scripts.neomodel_generate_diagram"]
    app = "test/diagram_classes.py"

    def run(*args):
        return subprocess.run(
            [*script, app, *args], capture_output=True, text=True, cwd=root, check=False
        )

    drafted = run("--init-config")
    assert drafted.returncode == 0, drafted.stderr
    config = tmp_path / "diagram.toml"
    config.write_text(drafted.stdout + '\n[hubs]\nclasses = ["Ghost"]\n')

    result = run("-T", "json", "-c", str(config), "-D", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert "Warning: hub 'Ghost' is not an object" in result.stderr
    written = json.loads((tmp_path / "model_diagram_data.json").read_text())
    assert written["format"] == 1
    assert written["links"]

    result = run("-T", "html", "-c", str(config), "-D", str(tmp_path))
    assert result.returncode == 0, result.stderr
    page = (tmp_path / "model_diagram.html").read_text(encoding="utf-8")
    assert _page_data(page) == written

    refused = run("-T", "puml", "-c", str(config))
    assert refused.returncode == 2
    assert "--file-type html or json" in refused.stderr

    config.write_text("[nope]\n")
    broken = run("-T", "json", "-c", str(config), "-D", str(tmp_path))
    assert broken.returncode == 1
    assert "Unknown table [nope]" in broken.stderr
    assert "Traceback" not in broken.stderr


def _node(name, **attrs):
    return type(name, (StructuredNode,), {"__module__": "diag.extra", **attrs})


def test_index_flags():
    node = _node(
        "DiagSearchable",
        text=StringProperty(fulltext_index=FulltextIndex()),
        vector=ArrayProperty(FloatProperty(), vector_index=VectorIndex(2, "cosine")),
    )
    (described,) = build_diagram([node])["classes"].values()
    props = described["properties"]
    assert props["text"]["fulltext_index"]
    assert props["vector"]["vector_index"]


def test_conflicting_cardinalities_are_reported():
    target = _node("DiagLimitTarget")
    source = _node(
        "DiagLimitSource",
        one=RelationshipTo(target, "DIAG_LIMITED", cardinality=One),
        many=RelationshipTo(target, "DIAG_LIMITED", cardinality=ZeroOrMore),
    )
    diagram = build_diagram([source, target])
    assert any("cardinality 0..* conflicts with 1" in w for w in diagram["warnings"])


def test_merge_must_be_a_table():
    with pytest.raises(ValueError, match=r"\[merge\] must be a table"):
        build_diagram([], {"merge": []})


def test_merged_name_taken_twice():
    nodes = [_node(f"DiagTwin{i}") for i in range(6)]
    rules = {
        f"rule{i}": {
            "classes": [f"DiagTwin{2 * i}", f"DiagTwin{2 * i + 1}"],
            "name": "Twin",
        }
        for i in range(3)
    }
    diagram = build_diagram(nodes, {"merge": rules})
    assert {"Twin", "Twin (merged)", "Twin (merged 2)"} <= diagram["objects"].keys()


def test_object_split_across_groups():
    nodes = [_node("DiagLeft"), _node("DiagRight")]
    config = {
        "merge": {"pair": {"classes": ["DiagLeft", "DiagRight"], "name": "Both"}},
        "groups": {"A": {"classes": ["DiagLeft"]}, "B": {"classes": ["DiagRight"]}},
    }
    diagram = build_diagram(nodes, config)
    assert diagram["objects"]["Both"]["group"] == "A"
    assert any("its classes are in A, B" in w for w in diagram["warnings"])


def test_draft_config_lists_possible_hubs():
    hub = _node("DiagCentre")
    spokes = [
        _node(f"DiagSpoke{i}", centre=RelationshipTo(hub, f"DIAG_NEAR_{i}"))
        for i in range(13)
    ]
    draft = draft_config([hub, *spokes])
    assert "# Candidates: DiagCentre" in draft
    assert "[hubs]" in draft
