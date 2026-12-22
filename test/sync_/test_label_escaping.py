"""
Labels containing spaces, or other characters that are special in Cypher, must
work in every query neomodel generates.
"""

from test._async_compat import mark_sync_test

from neomodel import (
    IntegerProperty,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    StructuredRel,
    db,
)


class SpacedCity(StructuredNode):
    __label__ = "Spaced City"
    name = StringProperty(required=True)


class SpacedPerson(StructuredNode):
    # The backtick checks that labels cannot break out of their escaping
    __label__ = "Spaced `Person"
    name = StringProperty(required=True)
    age = IntegerProperty()
    cities = RelationshipTo(SpacedCity, "SPACED_LIVES_IN", model=StructuredRel)


class SpacedEmployee(SpacedPerson):
    __label__ = "Spaced Employee"


def _labels_of(node):
    results, _ = db.cypher_query(
        f"MATCH (n) WHERE {db.get_id_method()}(n) = $id RETURN labels(n)",
        {"id": db.parse_element_id(node.element_id)},
    )
    return set(results[0][0])


@mark_sync_test
def test_create_nodes():
    saved = SpacedPerson(name="save").save()
    assert _labels_of(saved) == {"Spaced `Person"}

    # Updating goes through a different query than creating
    saved.age = 30
    saved.save()
    assert (SpacedPerson.nodes.get(name="save")).age == 30

    # Every inherited label must be escaped separately
    expected = {"Spaced Employee", "Spaced `Person"}
    (created,) = SpacedEmployee.nodes.bulk_create({"name": "create"})
    assert _labels_of(created) == expected
    (bulk_saved,) = SpacedEmployee.nodes.bulk_save([SpacedEmployee(name="bulk")])
    assert _labels_of(bulk_saved) == expected
    (merged,) = SpacedEmployee.nodes.bulk_get_or_create({"name": "merge"})
    assert _labels_of(merged) == expected


@mark_sync_test
def test_query_nodes():
    alice = SpacedPerson(name="Alice", age=30).save()
    bob = SpacedPerson(name="Bob", age=20).save()
    paris = SpacedCity(name="Paris").save()
    alice.cities.connect(paris)

    assert SpacedPerson.nodes.get(name="Alice") == alice
    assert SpacedPerson.nodes.order_by("age").all() == [bob, alice]
    assert len(SpacedPerson.nodes.exclude(name="Alice").all()) == 1

    # Across relationships
    assert len(SpacedPerson.nodes.filter(cities__name="Paris").all()) == 1
    assert SpacedPerson.nodes.filter(cities__exists=True).all() == [alice]
    assert SpacedPerson.nodes.filter(cities__exists=False).all() == [bob]

    rows = SpacedPerson.nodes.traverse("cities").all()
    assert len(rows) == 1
    assert alice in rows[0]
    assert paris in rows[0]


@mark_sync_test
def test_relationships():
    alice = SpacedPerson(name="Alice").save()
    paris = SpacedCity(name="Paris").save()
    alice.cities.connect(paris)

    assert alice.cities.all() == [paris]
    assert alice.cities.filter(name="Paris").all() == [paris]

    alice.cities.disconnect_all()
    assert alice.cities.all() == []

    # Merging nodes through a relationship matches the source node by label
    (rome,) = SpacedCity.nodes.bulk_get_or_create(
        {"name": "Rome"}, relationship=alice.cities
    )
    assert alice.cities.all() == [rome]


@mark_sync_test
def test_variable_names():
    SpacedCity(name="Paris").save()

    # Variables are derived from the label, not from the class name
    result = SpacedCity.nodes.intermediate_transform(
        {"spaced_city": {"source": "spaced_city", "include_in_return": True}}
    ).all()
    assert len(result) == 1
