from test._async_compat import mark_async_test
from test.async_.test_relationships import Country

import pytest

from neomodel import AsyncRelationshipTo, AsyncStructuredNode, StringProperty


class Cat(AsyncStructuredNode):
    name = StringProperty()
    # Relationship is defined using a relative class path
    is_from = AsyncRelationshipTo(".test_relationships.Country", "IS_FROM")


@mark_async_test
async def test_relative_relationship():
    a = await Cat(name="snufkin").save()
    assert a

    c = await Country(code="MG").save()
    assert c

    # connecting an instance of the class defined above
    # the next statement will fail if there's a type mismatch
    await a.is_from.connect(c)
    assert await a.is_from.is_connected(c)


def test_lookup_without_module_file_fails():
    # Some interactive shells define classes in a module that has no file.
    definition = Cat.is_from
    saved = definition.__dict__.copy()
    try:
        del definition.module_file
        definition._raw_class = ".nowhere.Country"
        with pytest.raises(ImportError, match="Couldn't lookup 'Country'"):
            definition.lookup_node_class()
    finally:
        definition.__dict__.clear()
        definition.__dict__.update(saved)


def test_lookup_relative_to_a_package():
    # Declared in a package's __init__.py, "." means the package itself.
    definition = Cat.is_from
    saved = definition.__dict__.copy()
    try:
        definition.module_name = "test.async_"
        definition.module_file = "test/async_/__init__.py"
        definition._raw_class = ".test_relationships.Country"
        definition.lookup_node_class()
        assert definition.definition["node_class"] is Country

        # A bare "." loads the package and takes the class from it.
        definition.module_name = "neomodel"
        definition.module_file = "neomodel/__init__.py"
        definition._raw_class = ".AsyncStructuredNode"
        definition.lookup_node_class()
        assert definition.definition["node_class"] is AsyncStructuredNode
    finally:
        definition.__dict__.clear()
        definition.__dict__.update(saved)
