"""
Labels containing spaces, or other characters that are special in Cypher, must
work in every query neomodel generates.
"""

from test._async_compat import mark_async_test

from neomodel import (
    AsyncRelationshipTo,
    AsyncStructuredNode,
    AsyncStructuredRel,
    IntegerProperty,
    StringProperty,
    adb,
)


class SpacedCity(AsyncStructuredNode):
    __label__ = "Spaced City"
    name = StringProperty(required=True)


class SpacedPerson(AsyncStructuredNode):
    # The backtick checks that labels cannot break out of their escaping
    __label__ = "Spaced `Person"
    name = StringProperty(required=True)
    age = IntegerProperty()
    cities = AsyncRelationshipTo(
        SpacedCity, "SPACED_LIVES_IN", model=AsyncStructuredRel
    )


class SpacedEmployee(SpacedPerson):
    __label__ = "Spaced Employee"


async def _labels_of(node):
    results, _ = await adb.cypher_query(
        f"MATCH (n) WHERE {await adb.get_id_method()}(n) = $id RETURN labels(n)",
        {"id": await adb.parse_element_id(node.element_id)},
    )
    return set(results[0][0])


@mark_async_test
async def test_create_nodes():
    saved = await SpacedPerson(name="save").save()
    assert await _labels_of(saved) == {"Spaced `Person"}

    # Updating goes through a different query than creating
    saved.age = 30
    await saved.save()
    assert (await SpacedPerson.nodes.get(name="save")).age == 30

    # Every inherited label must be escaped separately
    expected = {"Spaced Employee", "Spaced `Person"}
    (created,) = await SpacedEmployee.nodes.bulk_create({"name": "create"})
    assert await _labels_of(created) == expected
    (bulk_saved,) = await SpacedEmployee.nodes.bulk_save([SpacedEmployee(name="bulk")])
    assert await _labels_of(bulk_saved) == expected
    (merged,) = await SpacedEmployee.nodes.bulk_get_or_create({"name": "merge"})
    assert await _labels_of(merged) == expected


@mark_async_test
async def test_query_nodes():
    alice = await SpacedPerson(name="Alice", age=30).save()
    bob = await SpacedPerson(name="Bob", age=20).save()
    paris = await SpacedCity(name="Paris").save()
    await alice.cities.connect(paris)

    assert await SpacedPerson.nodes.get(name="Alice") == alice
    assert await SpacedPerson.nodes.order_by("age").all() == [bob, alice]
    assert len(await SpacedPerson.nodes.exclude(name="Alice").all()) == 1

    # Across relationships
    assert len(await SpacedPerson.nodes.filter(cities__name="Paris").all()) == 1
    assert await SpacedPerson.nodes.filter(cities__exists=True).all() == [alice]
    assert await SpacedPerson.nodes.filter(cities__exists=False).all() == [bob]

    rows = await SpacedPerson.nodes.traverse("cities").all()
    assert len(rows) == 1
    assert alice in rows[0]
    assert paris in rows[0]


@mark_async_test
async def test_relationships():
    alice = await SpacedPerson(name="Alice").save()
    paris = await SpacedCity(name="Paris").save()
    await alice.cities.connect(paris)

    assert await alice.cities.all() == [paris]
    assert await alice.cities.filter(name="Paris").all() == [paris]

    await alice.cities.disconnect_all()
    assert await alice.cities.all() == []

    # Merging nodes through a relationship matches the source node by label
    (rome,) = await SpacedCity.nodes.bulk_get_or_create(
        {"name": "Rome"}, relationship=alice.cities
    )
    assert await alice.cities.all() == [rome]


@mark_async_test
async def test_variable_names():
    await SpacedCity(name="Paris").save()

    # Variables are derived from the label, not from the class name
    result = await SpacedCity.nodes.intermediate_transform(
        {"spaced_city": {"source": "spaced_city", "include_in_return": True}}
    ).all()
    assert len(result) == 1
