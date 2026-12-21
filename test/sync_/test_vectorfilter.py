from datetime import datetime
from test._async_compat import mark_sync_test

import pytest

from neomodel import (
    ArrayProperty,
    DateTimeProperty,
    FloatProperty,
    RelationshipFrom,
    StringProperty,
    StructuredNode,
    StructuredRel,
    VectorIndex,
    db,
)
from neomodel.constants import VERSION_VECTOR_INDEXES_SUPPORT
from neomodel.semantic_filters import VectorFilter


def wait_for_indexes_ready(timeout: int = 30) -> None:
    """
    Block until all indexes are ONLINE.

    Uses Neo4j's native db.awaitIndexes which waits server-side for every
    index (including semantic/vector/fulltext) to finish populating.
    """
    try:
        db.cypher_query(f"CALL db.awaitIndexes({timeout})")
    except Exception:
        results, _ = db.cypher_query("SHOW INDEXES YIELD name, state")
        raise RuntimeError(f"Indexes not ready: {results}")


@mark_sync_test
def test_base_vectorfilter_async():
    """
    Tests that the vectorquery is run, node and score are returned.
    """

    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class someNode(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    db.install_labels(someNode)
    wait_for_indexes_ready()

    john = someNode(name="John", vector=[float(0.5), float(0.5)]).save()
    fred = someNode(name="Fred", vector=[float(1.0), float(0.0)]).save()

    someNodeSearch = someNode.nodes.filter(
        vector_filter=VectorFilter(
            topk=3, vector_attribute_name="vector", candidate_vector=[0.25, 0]
        )
    )
    result = someNodeSearch.all()
    assert all(isinstance(x[0], someNode) for x in result)
    assert all(isinstance(x[1], float) for x in result)


@mark_sync_test
def test_vectorfilter_thresholding():
    """
    Tests that the vector query is run, and only node above threshold returns.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class someNodeThresh(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    db.install_labels(someNodeThresh)
    wait_for_indexes_ready()

    john = someNodeThresh(name="John", vector=[float(0.5), float(0.5)]).save()
    fred = someNodeThresh(name="Fred", vector=[float(1.0), float(0.0)]).save()

    vectorsearchFilterThreshold = someNodeThresh.nodes.filter(
        vector_filter=VectorFilter(
            topk=3,
            vector_attribute_name="vector",
            candidate_vector=[0.25, 0],
            threshold=0.8,
        ),
        name="John",
    )
    result = vectorsearchFilterThreshold.all()

    assert len(result) == 1
    assert all(isinstance(x[0], someNodeThresh) for x in result)
    assert result[0][0].name == "John"
    assert all(x[1] >= 0.8 for x in result)


@mark_sync_test
def test_vectorfilter_with_node_propertyfilter():
    """
    Tests that the vector query is run, and "john" node is the only node returned.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class someNodeBis(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    db.install_labels(someNodeBis)
    wait_for_indexes_ready()

    john = someNodeBis(name="John", vector=[float(0.5), float(0.5)]).save()
    fred = someNodeBis(name="Fred", vector=[float(1.0), float(0.0)]).save()

    vectorsearchFilterforJohn = someNodeBis.nodes.filter(
        vector_filter=VectorFilter(
            topk=3, vector_attribute_name="vector", candidate_vector=[0.25, 0]
        ),
        name="John",
    )
    result = vectorsearchFilterforJohn.all()

    assert len(result) == 1
    assert all(isinstance(x[0], someNodeBis) for x in result)
    assert result[0][0].name == "John"
    assert all(isinstance(x[1], float) for x in result)


@mark_sync_test
def test_vectorfilter_with_custom_label():
    """
    Tests that filters apply to the node found by the vector query when the
    label differs from the class name, including when it contains spaces.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class VectorCustomLabel(StructuredNode):
        __label__ = "VectorOtherLabel"
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    class VectorSpacedLabel(StructuredNode):
        __label__ = "Vector Spaced Label"
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    for node_class in (VectorCustomLabel, VectorSpacedLabel):
        db.install_labels(node_class)
        wait_for_indexes_ready()

        node_class(name="John", vector=[0.5, 0.5]).save()
        node_class(name="Fred", vector=[1.0, 0.0]).save()

        result = node_class.nodes.filter(
            vector_filter=VectorFilter(
                topk=3, vector_attribute_name="vector", candidate_vector=[0.25, 0]
            ),
            name="John",
        ).all()

        assert len(result) == 1
        assert isinstance(result[0][0], node_class)
        assert result[0][0].name == "John"
        assert isinstance(result[0][1], float)


@mark_sync_test
def test_dont_duplicate_vector_filter_node():
    """
    Tests the situation that another node have the same filter value.
    Testing that we are only perfomring the vectorfilter and metadata filter on the right nodes.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class someNodeTer(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    class otherNode(StructuredNode):
        otherName = StringProperty()
        other_vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    db.install_labels(someNodeTer)
    wait_for_indexes_ready()
    db.install_labels(otherNode)
    wait_for_indexes_ready()

    john = someNodeTer(name="John", vector=[float(0.5), float(0.5)]).save()
    fred = someNodeTer(name="Fred", vector=[float(1.0), float(0.0)]).save()
    john2 = otherNode(name="John", vector=[float(0.5), float(0.1)]).save()
    fred2 = otherNode(name="Fred", vector=[float(0.9), float(0.2)]).save()

    john_vector_search = someNodeTer.nodes.filter(
        vector_filter=VectorFilter(
            topk=3, vector_attribute_name="vector", candidate_vector=[0.25, 0]
        ),
        name="John",
    )
    result = john_vector_search.all()

    assert len(result) == 1  # Check we only get the one John
    assert isinstance(result[0][0], someNodeTer)  # check we only get the someNode John
    assert result[0][0].name == "John"
    assert isinstance(result[0][1], float)


@mark_sync_test
def test_django_filter_w_vector_filter():
    """
    Tests that django filters still work with the vector filter on.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class djangoNode(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )
        number = FloatProperty()

    db.install_labels(djangoNode)
    wait_for_indexes_ready()

    nodeone = djangoNode(
        name="John", vector=[float(0.5), float(0.5)], number=float(10)
    ).save()
    nodetwo = djangoNode(
        name="Fred", vector=[float(0.8), float(0.5)], number=float(3)
    ).save()

    vector_search_with_django_filter = djangoNode.nodes.filter(
        vector_filter=VectorFilter(
            topk=10, vector_attribute_name="vector", candidate_vector=[0.25, 0.25]
        ),
        number__gt=5,
    )
    result = vector_search_with_django_filter.all()
    assert len(result) == 1  # we only get the one node
    assert isinstance(result[0][0], djangoNode)
    assert isinstance(result[0][1], float)
    assert result[0][0].number > 5


@mark_sync_test
def test_vectorfilter_with_relationshipfilter():
    """
    Tests that by filtering on a vector similarity and then performing a relationshipfilter
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class SupplierV(StructuredNode):
        name = StringProperty()

    class SuppliesVRel(StructuredRel):
        since = DateTimeProperty(default=datetime.now)

    class ProductV(StructuredNode):
        name = StringProperty()
        description = StringProperty()
        description_embedding = ArrayProperty(
            FloatProperty(), vector_index=VectorIndex(dimensions=2)
        )
        suppliers = RelationshipFrom(SupplierV, "SUPPLIESV", model=SuppliesVRel)

    db.install_labels(SupplierV)
    wait_for_indexes_ready()
    db.install_labels(SuppliesVRel)
    wait_for_indexes_ready()
    db.install_labels(ProductV)
    wait_for_indexes_ready()

    supplier1 = SupplierV(name="Supplier 1").save()
    supplier2 = SupplierV(name="Supplier 2").save()
    product1 = ProductV(
        name="Product A",
        description="High quality product",
        description_embedding=[0.1, 0.2],
    ).save()
    product2 = ProductV(
        name="Product B",
        description="High quality product",
        description_embedding=[0.2, 0.2],
    ).save()
    product1.suppliers.connect(supplier1)
    product1.suppliers.connect(supplier2)
    product2.suppliers.connect(supplier1)

    filtered_product = ProductV.nodes.filter(
        vector_filter=VectorFilter(
            topk=1,
            vector_attribute_name="description_embedding",
            candidate_vector=[0.1, 0.1],
        ),
        suppliers__name="Supplier 1",
    )
    result = filtered_product.all()

    assert len(result) == 1
    assert isinstance(result[0][0], ProductV)
    assert isinstance(result[0][1], SupplierV)
    assert isinstance(result[0][2], SuppliesVRel)


@mark_sync_test
def test_vectorfilter_nonexistent_attribute():
    """
    Tests that AttributeError is raised when vector_attribute_name doesn't exist on the source.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class TestNodeWithVector(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    db.install_labels(TestNodeWithVector)
    wait_for_indexes_ready()

    # Test with non-existent attribute name
    nodeset = TestNodeWithVector.nodes.filter(
        vector_filter=VectorFilter(
            topk=3,
            vector_attribute_name="nonexistent_vector",
            candidate_vector=[0.25, 0],
        )
    )
    with pytest.raises(AttributeError, match="no attribute 'nonexistent_vector'"):
        nodeset.all()  # This triggers the build_vector_query call


@mark_sync_test
def test_vectorfilter_no_vector_index():
    """
    Tests that AttributeError is raised when the attribute exists but doesn't have a vector index.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class TestNodeWithoutVector(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(base_property=FloatProperty())  # No vector_index

    db.install_labels(TestNodeWithoutVector)
    wait_for_indexes_ready()

    # Test with attribute that exists but has no vector index
    nodeset = TestNodeWithoutVector.nodes.filter(
        vector_filter=VectorFilter(
            topk=3, vector_attribute_name="vector", candidate_vector=[0.25, 0]
        )
    )
    with pytest.raises(AttributeError, match="is not declared with a"):
        nodeset.all()  # This triggers the build_vector_query call


@mark_sync_test
def test_vectorfilter_invalid_threshold_type():
    """
    Tests that ValueError is raised when threshold is not a float or None.
    """
    # Vector Indexes only exist from 5.13 onwards
    if not db.version_is_higher_than(VERSION_VECTOR_INDEXES_SUPPORT):
        pytest.skip("Vector Index not Generally Available in Neo4j.")

    class TestNodeWithVectorInvalidType(StructuredNode):
        name = StringProperty()
        vector = ArrayProperty(
            base_property=FloatProperty(), vector_index=VectorIndex(2, "cosine")
        )

    db.install_labels(TestNodeWithVectorInvalidType)
    wait_for_indexes_ready()

    # Test with string threshold (invalid type)
    nodeset = TestNodeWithVectorInvalidType.nodes.filter(
        vector_filter=VectorFilter(
            topk=3,
            vector_attribute_name="vector",
            candidate_vector=[0.25, 0],
            threshold="0.8",  # Invalid: string instead of float
        )
    )
    with pytest.raises(
        ValueError, match="Semantic Filter Threshold must be a float or None."
    ):
        nodeset.all()  # This triggers the build_vector_query call

    # Test with integer threshold (invalid type)
    nodeset = TestNodeWithVectorInvalidType.nodes.filter(
        vector_filter=VectorFilter(
            topk=3,
            vector_attribute_name="vector",
            candidate_vector=[0.25, 0],
            threshold=1,  # Invalid: int instead of float
        )
    )
    with pytest.raises(
        ValueError, match="Semantic Filter Threshold must be a float or None."
    ):
        nodeset.all()  # This triggers the build_vector_query call
