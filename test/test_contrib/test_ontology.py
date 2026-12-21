"""
Tests for the Ontology Graph Specification export (neomodel.contrib.ontology).

The exporter only introspects class definitions and handles sync and async
classes in one pass, so these tests are hand-written here rather than under
test/async_ and need no database.
"""

import json
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from neomodel import (
    AliasProperty,
    ArrayProperty,
    AsyncRelationshipTo,
    AsyncStructuredNode,
    DateProperty,
    DateTimeProperty,
    EmailProperty,
    FloatProperty,
    FulltextIndex,
    IntegerProperty,
    One,
    OneOrMore,
    Relationship,
    RelationshipFrom,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    StructuredRel,
    UniqueIdProperty,
    VectorIndex,
    ZeroOrOne,
)
from neomodel.contrib.ontology import (
    SCHEMA_URL,
    build_ontology,
    discover_node_classes,
    generate_ontology,
    to_json,
    to_yaml,
)


class OntoActedIn(StructuredRel):
    """An actor's part in a movie."""

    role = StringProperty(required=True, index=True)
    billing = IntegerProperty()


class OntoBase(StructuredNode):
    __abstract_node__ = True
    uid = UniqueIdProperty()


class OntoPerson(OntoBase):
    """A person."""

    __label__ = "OntoPersonLabel"
    __optional_labels__ = ["OntoVIP"]

    name = StringProperty(required=True, help_text="Full name")
    full_name = AliasProperty(to="name")
    email = EmailProperty(unique_index=True)
    genre = StringProperty(choices={"D": "Drama", "C": "Comedy"})
    born = DateProperty()
    seen = DateTimeProperty(db_property="last_seen")
    bio = StringProperty(fulltext_index=FulltextIndex(analyzer="english"))
    embedding = ArrayProperty(FloatProperty(), vector_index=VectorIndex(dimensions=3))

    acted_in = RelationshipTo("OntoMovie", "ONTO_ACTED_IN", model=OntoActedIn)
    lives_in = RelationshipTo("OntoCity", "ONTO_LIVES_IN", cardinality=One)
    friends = Relationship("OntoPerson", "ONTO_FRIEND")


class OntoActor(OntoPerson):
    nickname = StringProperty(max_length=20, default="anon")


class OntoMovie(StructuredNode):
    title = StringProperty(index=True)
    actors = RelationshipFrom(
        OntoPerson, "ONTO_ACTED_IN", model=OntoActedIn, cardinality=OneOrMore
    )
    sequel = RelationshipTo("OntoMovie", "ONTO_SEQUEL", cardinality=ZeroOrOne)


class OntoCity(StructuredNode):
    name = StringProperty()


class OntoAsyncThing(AsyncStructuredNode):
    tag = StringProperty()
    city = AsyncRelationshipTo(OntoCity, "ONTO_LOCATED_IN")


CLASSES = [OntoPerson, OntoActor, OntoMovie, OntoCity, OntoAsyncThing]


@pytest.fixture
def onto():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return build_ontology(CLASSES, model_id="test-model", name="Test")


def _rel(onto, rel_type):
    matches = [r for r in onto["relationships"].values() if r["type"] == rel_type]
    assert len(matches) == 1, matches
    return matches[0]


def test_top_level(onto):
    assert onto["schema"] == SCHEMA_URL
    assert onto["version"] == "1.0.0"
    assert onto["id"] == "test-model"
    assert onto["name"] == "Test"
    assert "neomodel" in onto["extensions"]["custom"]["neomodel"]["generator"]
    assert set(onto["nodes"]) == {
        "OntoPerson",
        "OntoActor",
        "OntoMovie",
        "OntoCity",
        "OntoAsyncThing",
    }


def test_invalid_model_id():
    with pytest.raises(ValueError, match="kebab-case"):
        build_ontology(CLASSES, model_id="Not Kebab")


def test_labels(onto):
    person = onto["nodes"]["OntoPerson"]
    assert person["labels"] == {
        "identifier": "OntoPersonLabel",
        "optional": ["OntoVIP"],
    }
    actor = onto["nodes"]["OntoActor"]
    assert actor["labels"] == {
        "identifier": "OntoActor",
        "implied": ["OntoPersonLabel"],
        "optional": ["OntoVIP"],
    }
    assert onto["nodes"]["OntoCity"]["label"] == "OntoCity"
    assert person["description"] == "A person."


def test_property_types(onto):
    props = onto["nodes"]["OntoPerson"]["properties"]
    assert props["uid"]["type"] == "STRING"  # inherited from abstract base
    assert props["name"]["type"] == "STRING"
    assert props["born"]["type"] == "STRING"
    assert props["seen"]["type"] == "FLOAT"
    assert props["embedding"]["type"] == "LIST<FLOAT>"
    assert onto["nodes"]["OntoMovie"]["properties"]["title"]["type"] == "STRING"


def test_property_details(onto):
    props = onto["nodes"]["OntoPerson"]["properties"]
    assert props["name"]["must_exist"] is True
    assert props["name"]["description"] == "Full name"
    assert props["name"]["aliases"] == ["full_name"]
    assert "full_name" not in props
    assert props["email"]["pattern"] == EmailProperty.expression
    assert props["genre"]["one_of"] == ["D", "C"]
    assert props["genre"]["extensions"]["custom"]["neomodel"]["choices"] == {
        "D": "Drama",
        "C": "Comedy",
    }
    assert props["seen"]["name"] == "last_seen"
    nickname = onto["nodes"]["OntoActor"]["properties"]["nickname"]
    assert nickname["extensions"]["custom"]["neomodel"] == {
        "property_class": "StringProperty",
        "max_length": 20,
        "default": "anon",
    }


def test_constraints_and_indexes(onto):
    person = onto["nodes"]["OntoPerson"]
    assert person["constraints"] == {
        "constraint_unique_OntoPersonLabel_uid": {
            "type": "UNIQUE",
            "properties": ["uid"],
            "name": "constraint_unique_OntoPersonLabel_uid",
        },
        "constraint_unique_OntoPersonLabel_email": {
            "type": "UNIQUE",
            "properties": ["email"],
            "name": "constraint_unique_OntoPersonLabel_email",
        },
    }
    indexes = person["extensions"]["indexes"]
    assert indexes["fulltext_index_OntoPersonLabel_bio"]["options"] == {
        "type": "FULLTEXT",
        "fulltext.analyzer": "english",
        "fulltext.eventually_consistent": False,
    }
    vector = indexes["vector_index_OntoPersonLabel_embedding"]
    assert vector["labels"] == ["OntoPersonLabel"]
    assert vector["options"] == {
        "type": "VECTOR",
        "vector.dimensions": 3,
        "vector.similarity_function": "cosine",
    }
    movie_index = onto["nodes"]["OntoMovie"]["extensions"]["indexes"][
        "index_OntoMovie_title"
    ]
    assert movie_index == {
        "type": "RANGE",
        "labels": ["OntoMovie"],
        "properties": ["title"],
        "options": None,
        "name": "index_OntoMovie_title",
    }
    # db_property is used in names, property ids in the property lists
    assert "index_OntoPersonLabel_last_seen" not in indexes


def test_relationship_declared_on_both_ends_is_merged(onto):
    acted_in = _rel(onto, "ONTO_ACTED_IN")
    assert acted_in["from"] == {"node": "OntoPerson"}
    # RelationshipFrom on OntoMovie with OneOrMore: every movie has >= 1
    assert acted_in["to"] == {"node": "OntoMovie", "min_count": 1}
    assert acted_in["description"] == "An actor's part in a movie."
    assert acted_in["properties"]["role"]["must_exist"] is True
    assert "constraints" not in acted_in
    rel_index = acted_in["extensions"]["indexes"]["index_ONTO_ACTED_IN_role"]
    assert "labels" not in rel_index
    custom = acted_in["extensions"]["custom"]["neomodel"]
    assert custom["model"].endswith("OntoActedIn")
    assert [
        (d["class"], d["attribute"], d["direction"]) for d in custom["declarations"]
    ] == [
        ("OntoPerson", "acted_in", "OUTGOING"),
        ("OntoMovie", "actors", "INCOMING"),
    ]


def test_cardinality(onto):
    assert _rel(onto, "ONTO_LIVES_IN")["from"] == {"node": "OntoPerson", "count": 1}
    assert _rel(onto, "ONTO_SEQUEL")["from"] == {"node": "OntoMovie", "max_count": 1}


def test_inherited_relationships_not_duplicated(onto):
    # OntoActor inherits acted_in from OntoPerson; OntoActor nodes carry the
    # OntoPersonLabel label so the parent's entry already covers them.
    assert not [
        r
        for r in onto["relationships"].values()
        if r["from"].get("node") == "OntoActor"
    ]


def test_undirected_relationship_is_flagged():
    with pytest.warns(UserWarning, match="undirected"):
        doc = build_ontology(CLASSES)
    friend = _rel(doc, "ONTO_FRIEND")
    assert friend["from"] == friend["to"] == {"node": "OntoPerson"}
    assert friend["extensions"]["custom"]["neomodel"]["direction"] == "EITHER"


def test_async_classes(onto):
    thing = onto["nodes"]["OntoAsyncThing"]
    assert thing["extensions"]["custom"]["neomodel"]["async"] is True
    assert _rel(onto, "ONTO_LOCATED_IN")["to"] == {"node": "OntoCity"}


def test_target_outside_export_uses_label():
    doc = build_ontology([OntoMovie, OntoAsyncThing])
    assert _rel(doc, "ONTO_LOCATED_IN")["to"] == {"label": "OntoCity"}
    assert _rel(doc, "ONTO_ACTED_IN")["from"] == {"label": "OntoPersonLabel"}


def test_no_custom():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        doc = build_ontology(CLASSES, include_custom=False)
    assert "custom" not in json.dumps(doc)
    assert "extensions" not in doc


def test_abstract_and_discovery():
    discovered = discover_node_classes()
    assert OntoPerson in discovered and OntoAsyncThing in discovered
    assert OntoBase not in discovered
    assert StructuredNode not in discovered
    # Abstract classes passed explicitly are ignored too
    assert "OntoBase" not in build_ontology([OntoBase, OntoCity])["nodes"]


def test_serialisation_round_trip(onto):
    assert json.loads(to_json(onto)) == onto
    yaml = pytest.importorskip("yaml")
    assert yaml.safe_load(to_yaml(onto)) == onto


def test_generate_ontology_formats():
    assert json.loads(generate_ontology([OntoCity]))["nodes"]["OntoCity"]
    pytest.importorskip("yaml")
    assert "OntoCity:" in generate_ontology([OntoCity], fmt="yaml")
    with pytest.raises(ValueError, match="Unsupported format"):
        generate_ontology([OntoCity], fmt="xml")


def test_yaml_without_pyyaml(monkeypatch):
    monkeypatch.setitem(sys.modules, "yaml", None)
    with pytest.raises(ImportError, match=r"neomodel\[ontology\]"):
        to_yaml({})


def test_neomodel_generate_ontology_script(tmp_path):
    result = subprocess.run(
        ["neomodel_generate_ontology", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "usage: neomodel_generate_ontology" in result.stdout

    # JSON to stdout: the document is the only thing on stdout
    result = subprocess.run(
        [
            "neomodel_generate_ontology",
            "test/diagram_classes.py",
            "--id",
            "diagram-model",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Loaded test/diagram_classes.py" in result.stderr
    doc = json.loads(result.stdout)
    assert doc["id"] == "diagram-model"
    assert {"Document", "Author", "AsyncNeighbour"} <= set(doc["nodes"])
    assert doc["nodes"]["Office"]["properties"]["location"]["type"] == "POINT"

    # YAML inferred from the output file extension
    pytest.importorskip("yaml")
    import yaml

    output = tmp_path / "ontology.yaml"
    result = subprocess.run(
        [
            "neomodel_generate_ontology",
            "test/diagram_classes.py",
            "-o",
            str(output),
            "--no-custom",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Successfully wrote ontology to file" in result.stderr
    doc = yaml.safe_load(output.read_text(encoding="utf-8"))
    assert doc["schema"] == SCHEMA_URL
    assert "extensions" not in doc

    # Invalid id
    result = subprocess.run(
        ["neomodel_generate_ontology", "test/diagram_classes.py", "--id", "Bad Id"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "kebab-case" in result.stderr


# --------------------------------------------------------------------------- #
# Conformance with the official spec
# --------------------------------------------------------------------------- #

# Copy of https://neo4j.com/docs/ontology-graph-spec/1.1.0/schema.json
SCHEMA_PATH = (
    Path(__file__).parent.parent / "data" / "ontology_graph_spec_1.1.0.schema.json"
)


def _spec_rule_violations(doc: dict) -> list[str]:
    """Check the spec rules that its JSON Schema cannot express."""
    errors = []
    nodes = doc.get("nodes", {})

    def check_owner(owner_id: str, owner: dict) -> None:
        prop_ids = set(owner.get("properties", {}))
        if len(owner.get("description") or "") > 1024:
            errors.append(f"{owner_id}: description longer than 1024")
        for cid, constraint in owner.get("constraints", {}).items():
            if not set(constraint["properties"]) <= prop_ids:
                errors.append(f"{owner_id}/{cid}: unknown property id")
            if constraint["type"] in ("EXISTS", "PROPERTY_TYPE") and (
                len(constraint["properties"]) != 1
            ):
                errors.append(f"{owner_id}/{cid}: needs exactly one property")
            if len(constraint.get("name") or "") > 800:
                errors.append(f"{owner_id}/{cid}: name longer than 800")
        for iid, index in owner.get("extensions", {}).get("indexes", {}).items():
            if not set(index["properties"]) <= prop_ids:
                errors.append(f"{owner_id}/{iid}: unknown property id")
            if index.get("options") and index["options"]["type"] != index["type"]:
                errors.append(f"{owner_id}/{iid}: options type mismatch")
        for pid, prop in owner.get("properties", {}).items():
            if "pattern" in prop and "one_of" in prop:
                errors.append(f"{owner_id}/{pid}: both pattern and one_of")
            if len(prop.get("description") or "") > 1024:
                errors.append(f"{owner_id}/{pid}: description longer than 1024")

    for node_id, node in nodes.items():
        check_owner(node_id, node)
    for rel_id, rel in doc.get("relationships", {}).items():
        check_owner(rel_id, rel)
        for side in ("from", "to"):
            end = rel[side]
            if "node" in end and end["node"] not in nodes:
                errors.append(f"{rel_id}.{side}: unknown node {end['node']}")
            if "count" in end and ("min_count" in end or "max_count" in end):
                errors.append(f"{rel_id}.{side}: count with min/max_count")
            if (
                end.get("min_count") is not None
                and end.get("max_count") is not None
                and end["min_count"] > end["max_count"]
            ):
                errors.append(f"{rel_id}.{side}: min_count > max_count")
    return errors


@pytest.fixture(scope="module")
def schema_validator():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$id"] == SCHEMA_URL
    return jsonschema.Draft202012Validator(schema)


def _assert_conforms(validator, doc: dict) -> None:
    schema_errors = [
        f"{'/'.join(map(str, e.absolute_path))}: {e.message}"
        for e in validator.iter_errors(doc)
    ]
    assert not schema_errors, schema_errors
    assert not _spec_rule_violations(doc)


@pytest.mark.parametrize("include_custom", [True, False])
def test_conforms_to_spec(schema_validator, include_custom):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        doc = build_ontology(
            CLASSES,
            model_id="test-model",
            name="Test",
            description="Ontology test model",
            include_custom=include_custom,
        )
    _assert_conforms(schema_validator, doc)
    # Same document after a JSON and a YAML round trip
    _assert_conforms(schema_validator, json.loads(to_json(doc)))
    yaml = pytest.importorskip("yaml")
    _assert_conforms(schema_validator, yaml.safe_load(to_yaml(doc)))


def test_all_loaded_classes_conform_to_spec(schema_validator):
    # Every node class defined across the test suite modules imported so far.
    import test.diagram_classes  # noqa: F401

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        doc = build_ontology()
    assert len(doc["nodes"]) >= len(CLASSES)
    _assert_conforms(schema_validator, doc)


def test_relationship_unique_constraint(schema_validator):
    # Defined here rather than at module level: the sync suite's session fixture
    # runs install_all_labels() over every loaded StructuredNode subclass, and a
    # relationship unique_index raises FeatureNotSupported on Neo4j < 5.7. Root
    # tests run after the sync suite (see conftest), so these stay out of it.
    class OntoReviewed(StructuredRel):
        score = IntegerProperty(unique_index=True)

    class OntoFilm(StructuredNode):
        title = StringProperty()

    class OntoCritic(StructuredNode):
        # A class reference: a local class can't be looked up by name.
        reviewed = RelationshipTo(OntoFilm, "ONTO_REVIEWED", model=OntoReviewed)

    doc = build_ontology([OntoCritic, OntoFilm])
    assert _rel(doc, "ONTO_REVIEWED")["constraints"] == {
        "constraint_unique_ONTO_REVIEWED_score": {
            "type": "UNIQUE",
            "properties": ["score"],
            "name": "constraint_unique_ONTO_REVIEWED_score",
        }
    }
    _assert_conforms(schema_validator, doc)


def test_validator_rejects_invalid_documents(schema_validator, onto):
    # Guard against the conformance tests passing vacuously.
    bad = json.loads(to_json(onto))
    bad["nodes"]["OntoCity"]["properties"]["name"]["type"] = "TEXT"
    assert list(schema_validator.iter_errors(bad))

    bad = json.loads(to_json(onto))
    _rel(bad, "ONTO_SEQUEL")["to"] = {"node": "Missing"}
    movie_index = bad["nodes"]["OntoMovie"]["extensions"]["indexes"]
    movie_index["index_OntoMovie_title"]["options"] = {"type": "VECTOR"}
    assert len(_spec_rule_violations(bad)) == 2
