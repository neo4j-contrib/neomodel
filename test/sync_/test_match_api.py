import re
from datetime import datetime
from test._async_compat import mark_sync_test
from unittest.mock import MagicMock, Mock

import pytest

from neomodel import (
    ArrayProperty,
    DateTimeProperty,
    IntegerProperty,
    Q,
    RelationshipFrom,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    StructuredRel,
    UniqueIdProperty,
    ZeroOrOne,
    db,
)
from neomodel._async_compat.util import Util
from neomodel.exceptions import MultipleNodesReturned, RelationshipClassNotDefined
from neomodel.semantic_filters import VectorFilter
from neomodel.sync_.match import (
    Collect,
    Last,
    NodeNameResolver,
    NodeSet,
    Path,
    QueryBuilder,
    RawCypher,
    RelationNameResolver,
    Size,
)


class SupplierRel(StructuredRel):
    since = DateTimeProperty(default=datetime.now)
    courier = StringProperty()


class Supplier(StructuredNode):
    name = StringProperty()
    delivery_cost = IntegerProperty()
    coffees = RelationshipTo("Coffee", "COFFEE SUPPLIERS", model=SupplierRel)


class Species(StructuredNode):
    name = StringProperty()
    tags = ArrayProperty(StringProperty(), default=list)
    coffees = RelationshipFrom("Coffee", "COFFEE SPECIES", model=StructuredRel)


class Coffee(StructuredNode):
    name = StringProperty(unique_index=True)
    price = IntegerProperty()
    suppliers = RelationshipFrom(Supplier, "COFFEE SUPPLIERS", model=SupplierRel)
    species = RelationshipTo(Species, "COFFEE SPECIES", model=StructuredRel)
    id_ = IntegerProperty()


class Extension(StructuredNode):
    extension = RelationshipTo("Extension", "extension")


class CountryX(StructuredNode):
    code = StringProperty(unique_index=True, required=True)
    inhabitant = RelationshipFrom("PersonX", "IS_FROM")


class CityX(StructuredNode):
    name = StringProperty(required=True)
    country = RelationshipTo(CountryX, "FROM_COUNTRY")


class PersonX(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    age = IntegerProperty(index=True, default=0)

    # traverse outgoing IS_FROM relations, inflate to Country objects
    country = RelationshipTo(CountryX, "IS_FROM")

    # traverse outgoing LIVES_IN relations, inflate to City objects
    city = RelationshipTo(CityX, "LIVES_IN")


class SoftwareDependency(StructuredNode):
    name = StringProperty(required=True)
    version = StringProperty(required=True)


class HasCourseRel(StructuredRel):
    level = StringProperty()
    start_date = DateTimeProperty()
    end_date = DateTimeProperty()


class Course(StructuredNode):
    name = StringProperty()


class Building(StructuredNode):
    name = StringProperty()


class Student(StructuredNode):
    name = StringProperty()

    parents = RelationshipTo("Student", "HAS_PARENT", model=StructuredRel)
    children = RelationshipFrom("Student", "HAS_PARENT", model=StructuredRel)
    lives_in = RelationshipTo(Building, "LIVES_IN", model=StructuredRel)
    courses = RelationshipTo(Course, "HAS_COURSE", model=HasCourseRel)
    preferred_course = RelationshipTo(
        Course,
        "HAS_PREFERRED_COURSE",
        model=StructuredRel,
        cardinality=ZeroOrOne,
    )


@mark_sync_test
def test_filter_exclude_via_labels():
    Coffee(name="Java", price=99).save()

    node_set = NodeSet(Coffee)
    qb = QueryBuilder(node_set).build_ast()

    results = [node for node in qb._execute()]

    assert "(coffee:`Coffee`)" in qb._ast.match
    assert qb._ast.result_class
    assert len(results) == 1
    assert isinstance(results[0], Coffee)
    assert results[0].name == "Java"

    # with filter and exclude
    Coffee(name="Kenco", price=3).save()
    node_set = node_set.filter(price__gt=2).exclude(price__gt=6, name="Java")
    qb = QueryBuilder(node_set).build_ast()

    results = [node for node in qb._execute()]
    assert "(coffee:`Coffee`)" in qb._ast.match
    assert "NOT" in qb._ast.where[0]
    assert len(results) == 1
    assert results[0].name == "Kenco"


@mark_sync_test
def test_get():
    Coffee(name="1", price=3).save()
    assert Coffee.nodes.get(name="1")

    with pytest.raises(Coffee.DoesNotExist):
        Coffee.nodes.get(name="2")

    Coffee(name="2", price=3).save()

    with pytest.raises(MultipleNodesReturned):
        Coffee.nodes.get(price=3)


@mark_sync_test
def test_simple_traverse_with_filter():
    nescafe = Coffee(name="Nescafe2", price=99).save()
    tesco = Supplier(name="Tesco", delivery_cost=2).save()
    nescafe.suppliers.connect(tesco)

    qb = QueryBuilder(NodeSet(source=nescafe).suppliers.match(since__lt=datetime.now()))

    _ast = qb.build_ast()
    results = [node for node in qb._execute()]

    assert qb._ast.lookup
    assert qb._ast.match
    assert qb._ast.return_clause.startswith("suppliers")
    assert len(results) == 1
    assert results[0].name == "Tesco"


@mark_sync_test
def test_double_traverse():
    nescafe = Coffee(name="Nescafe plus", price=99).save()
    tesco = Supplier(name="Asda", delivery_cost=2).save()
    nescafe.suppliers.connect(tesco)
    tesco.coffees.connect(Coffee(name="Decafe", price=2).save())

    ns = NodeSet(NodeSet(source=nescafe).suppliers.match()).coffees.match()
    qb = QueryBuilder(ns).build_ast()

    results = [node for node in qb._execute()]
    assert len(results) == 2
    names = [n.name for n in results]
    assert "Decafe" in names
    assert "Nescafe plus" in names


@mark_sync_test
def test_count():
    Coffee(name="Nescafe Gold", price=99).save()
    ast = QueryBuilder(NodeSet(source=Coffee)).build_ast()
    count = ast._count()
    assert count > 0

    Coffee(name="Kawa", price=27).save()
    node_set = NodeSet(source=Coffee)
    node_set.skip = 1
    node_set.limit = 1
    ast = QueryBuilder(node_set).build_ast()
    count = ast._count()
    assert count == 1


@mark_sync_test
def test_len_and_iter_and_bool():
    iterations = 0

    Coffee(name="Icelands finest").save()

    for c in Coffee.nodes:
        iterations += 1
        c.delete()

    assert iterations > 0

    assert len(Coffee.nodes) == 0


@mark_sync_test
def test_slice():
    Coffee(name="Icelands finest").save()
    Coffee(name="Britains finest").save()
    Coffee(name="Japans finest").save()

    # Branching tests because async needs extra brackets
    if Util.is_async_code:
        assert len(list((Coffee.nodes)[1:])) == 2
        assert len(list((Coffee.nodes)[:1])) == 1
        assert isinstance((Coffee.nodes)[1], Coffee)
        assert isinstance((Coffee.nodes)[0], Coffee)
        assert len(list((Coffee.nodes)[1:2])) == 1
    else:
        assert len(list(Coffee.nodes[1:])) == 2
        assert len(list(Coffee.nodes[:1])) == 1
        assert isinstance(Coffee.nodes[1], Coffee)
        assert isinstance(Coffee.nodes[0], Coffee)
        assert len(list(Coffee.nodes[1:2])) == 1


@mark_sync_test
def test_issue_208():
    # calls to match persist across queries.

    b = Coffee(name="basics").save()
    l = Supplier(name="lidl").save()
    a = Supplier(name="aldi").save()

    b.suppliers.connect(l, {"courier": "fedex"})
    b.suppliers.connect(a, {"courier": "dhl"})

    assert len(b.suppliers.match(courier="fedex"))
    assert len(b.suppliers.match(courier="dhl"))


@mark_sync_test
def test_issue_589():
    node1 = Extension().save()
    node2 = Extension().save()
    assert node2 not in node1.extension
    node1.extension.connect(node2)
    assert node2 in node1.extension


@mark_sync_test
def test_contains():
    expensive = Coffee(price=1000, name="Pricey").save()
    asda = Coffee(name="Asda", price=1).save()

    assert expensive in Coffee.nodes.filter(price__gt=999)
    assert asda not in Coffee.nodes.filter(price__gt=999)

    # bad value raises
    with pytest.raises(ValueError, match=r"Expecting StructuredNode instance"):
        if Util.is_async_code:
            assert Coffee.nodes.__contains__(2)
        else:
            assert 2 in Coffee.nodes

    # unsaved
    unsaved = Coffee()
    with pytest.raises(ValueError, match=r"Unsaved node"):
        if Util.is_async_code:
            assert Coffee.nodes.__contains__(unsaved)
        else:
            assert unsaved in Coffee.nodes


@mark_sync_test
def test_order_by():
    c1 = Coffee(name="Icelands finest", price=5).save()
    c2 = Coffee(name="Britains finest", price=10).save()
    c3 = Coffee(name="Japans finest", price=35).save()

    if Util.is_async_code:
        assert ((Coffee.nodes.order_by("price"))[0]).price == 5
        assert ((Coffee.nodes.order_by("-price"))[0]).price == 35
    else:
        assert (Coffee.nodes.order_by("price")[0]).price == 5
        assert (Coffee.nodes.order_by("-price")[0]).price == 35

    ns = Coffee.nodes.order_by("-price")
    qb = QueryBuilder(ns).build_ast()
    assert qb._ast.order_by
    ns = ns.order_by(None)
    qb = QueryBuilder(ns).build_ast()
    assert not qb._ast.order_by
    ns = ns.order_by("?")
    qb = QueryBuilder(ns).build_ast()
    assert qb._ast.with_clause == "coffee, rand() as r"
    assert qb._ast.order_by == ["r"]

    ordered_by_id = Coffee.nodes.order_by("id")
    with pytest.raises(
        ValueError,
        match=r".*Neo4j internals like id or element_id are not allowed for use in this operation.",
    ):
        ordered_by_id.all()

    # Test order by on a relationship
    l = Supplier(name="lidl2").save()
    l.coffees.connect(c1)
    l.coffees.connect(c2)
    l.coffees.connect(c3)

    ordered_n = [n for n in l.coffees.order_by("name")]
    assert ordered_n[0] == c2
    assert ordered_n[1] == c1
    assert ordered_n[2] == c3


@mark_sync_test
def test_order_by_rawcypher():
    d1 = SoftwareDependency(name="Package1", version="1.0.0").save()
    d2 = SoftwareDependency(name="Package2", version="1.4.0").save()
    d3 = SoftwareDependency(name="Package3", version="2.5.5").save()

    assert (
        SoftwareDependency.nodes.order_by(
            RawCypher("toInteger(split($n.version, '.')[0]) DESC"),
        ).all()
    )[0] == d3

    with pytest.raises(
        ValueError, match=r"RawCypher: Do not include any action that has side effect"
    ):
        RawCypher("DETACH DELETE $n")


@mark_sync_test
def test_extra_filters():
    c1 = Coffee(name="Icelands finest", price=5, id_=1).save()
    c2 = Coffee(name="Britains finest", price=10, id_=2).save()
    c3 = Coffee(name="Japans finest", price=35, id_=3).save()
    c4 = Coffee(name="US extra-fine", price=None, id_=4).save()

    coffees_5_10 = Coffee.nodes.filter(price__in=[10, 5])
    assert len(coffees_5_10) == 2, "unexpected number of results"
    assert c1 in coffees_5_10, "doesnt contain 5 price coffee"
    assert c2 in coffees_5_10, "doesnt contain 10 price coffee"

    finest_coffees = Coffee.nodes.filter(name__iendswith=" Finest")
    assert len(finest_coffees) == 3, "unexpected number of results"
    assert c1 in finest_coffees, "doesnt contain 1st finest coffee"
    assert c2 in finest_coffees, "doesnt contain 2nd finest coffee"
    assert c3 in finest_coffees, "doesnt contain 3rd finest coffee"

    unpriced_coffees = Coffee.nodes.filter(price__isnull=True)
    assert len(unpriced_coffees) == 1, "unexpected number of results"
    assert c4 in unpriced_coffees, "doesnt contain unpriced coffee"

    coffees_with_id_gte_3 = Coffee.nodes.filter(id___gte=3)
    assert len(coffees_with_id_gte_3) == 2, "unexpected number of results"
    assert c3 in coffees_with_id_gte_3
    assert c4 in coffees_with_id_gte_3

    filtered_by_element_id = Coffee.nodes.filter(elementId="4:xxx:111")
    with pytest.raises(
        ValueError,
        match=r".*Neo4j internals like id or element_id are not allowed for use in this operation.",
    ):
        filtered_by_element_id.all()


@mark_sync_test
def test_empty_filters():
    """Test this case:
     ```
         SomeModel.nodes.filter().filter(Q(arg1=val1)).all()
         SomeModel.nodes.exclude().exclude(Q(arg1=val1)).all()
         SomeModel.nodes.filter().filter(arg1=val1).all()
    ```
    In django_rest_framework filter uses such as lazy function and
    ``get_queryset`` function in ``GenericAPIView`` should returns
    ``NodeSet`` object.
    """
    c1 = Coffee(name="Super", price=5, id_=1).save()
    c2 = Coffee(name="Puper", price=10, id_=2).save()

    empty_filter = Coffee.nodes.filter()

    all_coffees = empty_filter.all()
    assert len(all_coffees) == 2, "unexpected number of results"

    filter_empty_filter = empty_filter.filter(price=5)
    assert len(filter_empty_filter.all()) == 1, "unexpected number of results"
    assert (
        c1 in filter_empty_filter.all()
    ), "doesnt contain c1 in ``filter_empty_filter``"

    filter_q_empty_filter = empty_filter.filter(Q(price=5))
    assert len(filter_empty_filter.all()) == 1, "unexpected number of results"
    assert (
        c1 in filter_empty_filter.all()
    ), "doesnt contain c1 in ``filter_empty_filter``"


@mark_sync_test
def test_q_filters():
    c1 = Coffee(name="Icelands finest", price=5, id_=1).save()
    c2 = Coffee(name="Britains finest", price=10, id_=2).save()
    c3 = Coffee(name="Japans finest", price=35, id_=3).save()
    c4 = Coffee(name="US extra-fine", price=None, id_=4).save()
    c5 = Coffee(name="Latte", price=35, id_=5).save()
    c6 = Coffee(name="Cappuccino", price=35, id_=6).save()

    coffees_5_10 = Coffee.nodes.filter(Q(price=10) | Q(price=5)).all()
    assert len(coffees_5_10) == 2, "unexpected number of results"
    assert c1 in coffees_5_10, "doesnt contain 5 price coffee"
    assert c2 in coffees_5_10, "doesnt contain 10 price coffee"

    coffees_5_6 = (
        Coffee.nodes.filter(Q(name="Latte") | Q(name="Cappuccino"))
        .filter(price=35)
        .all()
    )
    assert len(coffees_5_6) == 2, "unexpected number of results"
    assert c5 in coffees_5_6, "doesnt contain 5 coffee"
    assert c6 in coffees_5_6, "doesnt contain 6 coffee"

    coffees_5_6 = (
        Coffee.nodes.filter(price=35)
        .filter(Q(name="Latte") | Q(name="Cappuccino"))
        .all()
    )
    assert len(coffees_5_6) == 2, "unexpected number of results"
    assert c5 in coffees_5_6, "doesnt contain 5 coffee"
    assert c6 in coffees_5_6, "doesnt contain 6 coffee"

    finest_coffees = Coffee.nodes.filter(name__iendswith=" Finest").all()
    assert len(finest_coffees) == 3, "unexpected number of results"
    assert c1 in finest_coffees, "doesnt contain 1st finest coffee"
    assert c2 in finest_coffees, "doesnt contain 2nd finest coffee"
    assert c3 in finest_coffees, "doesnt contain 3rd finest coffee"

    unpriced_coffees = Coffee.nodes.filter(Q(price__isnull=True)).all()
    assert len(unpriced_coffees) == 1, "unexpected number of results"
    assert c4 in unpriced_coffees, "doesnt contain unpriced coffee"

    coffees_with_id_gte_3 = Coffee.nodes.filter(Q(id___gte=3)).all()
    assert len(coffees_with_id_gte_3) == 4, "unexpected number of results"
    assert c3 in coffees_with_id_gte_3
    assert c4 in coffees_with_id_gte_3
    assert c5 in coffees_with_id_gte_3
    assert c6 in coffees_with_id_gte_3

    coffees_5_not_japans = Coffee.nodes.filter(
        Q(price__gt=5) & ~Q(name="Japans finest")
    ).all()
    assert c3 not in coffees_5_not_japans

    empty_Q_condition = Coffee.nodes.filter(Q(price=5) | Q()).all()
    assert (
        len(empty_Q_condition) == 1
    ), "undefined Q leading to unexpected number of results"
    assert c1 in empty_Q_condition

    combined_coffees = Coffee.nodes.filter(
        Q(price=35), Q(name="Latte") | Q(name="Cappuccino")
    ).all()
    assert len(combined_coffees) == 2
    assert c5 in combined_coffees
    assert c6 in combined_coffees
    assert c3 not in combined_coffees

    robusta = Species(name="Robusta").save()
    c4.species.connect(robusta)
    latte_or_robusta_coffee = (
        Coffee.nodes.traverse(Path(value="species", optional=True))
        .filter(Q(name="Latte") | Q(species__name="Robusta"))
        .all()
    )
    assert len(latte_or_robusta_coffee) == 2

    arabica = Species(name="Arabica").save()
    c1.species.connect(arabica)
    robusta_coffee = (
        Coffee.nodes.traverse(Path(value="species", optional=True))
        .filter(species__name="Robusta")
        .all()
    )
    # Since the filter is applied on the OPTIONAL MATCH
    # The results will contain all the coffee nodes
    # But only the one connected to the species Robusta will have the species returned
    # Everything else will be None
    assert len(robusta_coffee) == 6
    coffee_with_species = [n[0] for n in robusta_coffee if n[1] is not None]
    assert len(coffee_with_species) == 1
    assert coffee_with_species[0] == c4

    class QQ:
        pass

    q = Q(price=5)
    not_a_q = QQ()
    with pytest.raises(TypeError):
        _ = q | not_a_q


@mark_sync_test
def test_traversal_filter_left_hand_statement():
    nescafe = Coffee(name="Nescafe2", price=99).save()
    nescafe_gold = Coffee(name="Nescafe gold", price=11).save()

    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    biedronka = Supplier(name="Biedronka", delivery_cost=5).save()
    lidl = Supplier(name="Lidl", delivery_cost=3).save()

    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(biedronka)
    nescafe_gold.suppliers.connect(lidl)

    lidl_supplier = (
        NodeSet(Coffee.nodes.filter(price=11).suppliers).filter(delivery_cost=3).all()
    )

    assert lidl in lidl_supplier


@mark_sync_test
def test_filter_with_traversal():
    arabica = Species(name="Arabica").save()
    robusta = Species(name="Robusta").save()
    nescafe = Coffee(name="Nescafe", price=11).save()
    nescafe_gold = Coffee(name="Nescafe Gold", price=99).save()
    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(tesco)
    nescafe.species.connect(arabica)
    nescafe_gold.species.connect(robusta)

    results = Coffee.nodes.filter(species__name="Arabica").all()
    assert len(results) == 1
    assert len(results[0]) == 3
    assert results[0][0] == nescafe

    results_multi_hop = Supplier.nodes.filter(coffees__species__name="Arabica").all()
    assert len(results_multi_hop) == 1
    assert results_multi_hop[0][0] == tesco

    no_results = Supplier.nodes.filter(coffees__species__name="Noffee").all()
    assert no_results == []


@mark_sync_test
def test_relation_prop_filtering():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    supplier1 = Supplier(name="Supplier 1", delivery_cost=3).save()
    supplier2 = Supplier(name="Supplier 2", delivery_cost=20).save()

    nescafe.suppliers.connect(supplier1, {"since": datetime(2020, 4, 1, 0, 0)})
    nescafe.suppliers.connect(supplier2, {"since": datetime(2010, 4, 1, 0, 0)})
    nescafe.species.connect(arabica)

    result = Coffee.nodes.filter(
        **{"suppliers|since__gt": datetime(2010, 4, 1, 0, 0)}
    ).all()
    assert len(result) == 1

    results = Supplier.nodes.filter(
        **{"coffees__name": "Nescafe", "coffees|since__gt": datetime(2018, 4, 1, 0, 0)}
    ).all()

    assert len(results) == 1
    assert results[0][0] == supplier1

    # Test it works with mixed argument syntaxes
    results2 = Supplier.nodes.filter(
        name="Supplier 1",
        coffees__name="Nescafe",
        **{"coffees|since__gt": datetime(2018, 4, 1, 0, 0)},
    ).all()

    assert len(results2) == 1
    assert results2[0][0] == supplier1


@mark_sync_test
def test_relation_prop_ordering():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    supplier1 = Supplier(name="Supplier 1", delivery_cost=3).save()
    supplier2 = Supplier(name="Supplier 2", delivery_cost=20).save()

    nescafe.suppliers.connect(supplier1, {"since": datetime(2020, 4, 1, 0, 0)})
    nescafe.suppliers.connect(supplier2, {"since": datetime(2010, 4, 1, 0, 0)})
    nescafe.species.connect(arabica)

    results = Supplier.nodes.traverse("coffees").order_by("-coffees|since").all()
    assert len(results) == 2
    assert results[0][0] == supplier1
    assert results[1][0] == supplier2

    results = Supplier.nodes.traverse("coffees").order_by("coffees|since").all()
    assert len(results) == 2
    assert results[0][0] == supplier2
    assert results[1][0] == supplier1


@mark_sync_test
def test_traverse():
    arabica = Species(name="Arabica").save()
    robusta = Species(name="Robusta").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    nescafe_gold = Coffee(name="Nescafe Gold", price=11).save()

    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(tesco)
    nescafe.species.connect(arabica)

    result = (
        Supplier.nodes.filter(name="Tesco")
        .traverse(Path(value="coffees__species", include_rels_in_return=False))
        .all()
    )
    assert len(result[0]) == 3
    assert arabica in result[0]
    assert robusta not in result[0]
    assert tesco in result[0]
    assert nescafe in result[0]
    assert nescafe_gold not in result[0]

    result = (
        Species.nodes.filter(name="Robusta")
        .traverse(Path(value="coffees__suppliers", optional=True))
        .all()
    )
    assert len(result) == 1

    if Util.is_async_code:
        count = (
            Supplier.nodes.filter(name="Tesco").traverse("coffees__species").__len__()
        )
        assert count == 1

        assert (
            Supplier.nodes.traverse("coffees__species")
            .filter(name="Tesco")
            .__contains__(tesco)
        )
    else:
        count = len(
            Supplier.nodes.filter(name="Tesco").traverse("coffees__species").all()
        )
        assert count == 1

        assert tesco in Supplier.nodes.traverse("coffees__species").filter(name="Tesco")


@mark_sync_test
def test_traverse_and_order_by():
    arabica = Species(name="Arabica").save()
    robusta = Species(name="Robusta").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    nescafe_gold = Coffee(name="Nescafe Gold", price=110).save()
    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(tesco)
    nescafe.species.connect(arabica)
    nescafe_gold.species.connect(robusta)

    results = Species.nodes.traverse("coffees").order_by("-coffees__price").all()
    assert len(results) == 2
    assert len(results[0]) == 3  # 2 nodes and 1 relation
    assert results[0][0] == robusta
    assert results[1][0] == arabica


@mark_sync_test
def test_annotate_and_collect():
    arabica = Species(name="Arabica").save()
    robusta = Species(name="Robusta").save()
    nescafe = Coffee(name="Nescafe 1002", price=99).save()
    nescafe_gold = Coffee(name="Nescafe 1003", price=11).save()

    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(tesco)
    nescafe.species.connect(arabica)
    nescafe_gold.species.connect(robusta)
    nescafe_gold.species.connect(arabica)

    result = (
        Supplier.nodes.traverse(
            species=Path(
                value="coffees__species",
                include_rels_in_return=False,
                include_nodes_in_return=False,
            )
        )
        .annotate(Collect("species"))
        .all()
    )
    assert len(result) == 1
    assert len(result[0][1]) == 3  # 3 species must be there (with 2 duplicates)

    result = (
        Supplier.nodes.traverse(
            species=Path(
                value="coffees__species",
                include_rels_in_return=False,
                include_nodes_in_return=False,
            )
        )
        .annotate(Collect("species", distinct=True))
        .all()
    )
    assert len(result[0][1]) == 2  # 2 species must be there

    result = (
        Supplier.nodes.traverse(
            species=Path(
                value="coffees__species",
                include_rels_in_return=False,
                include_nodes_in_return=False,
            )
        )
        .annotate(Size(Collect("species", distinct=True)))
        .all()
    )
    assert result[0][1] == 2  # 2 species

    result = (
        Supplier.nodes.traverse(
            species=Path(
                value="coffees__species",
                include_rels_in_return=False,
                include_nodes_in_return=False,
            )
        )
        .annotate(all_species=Collect("species", distinct=True))
        .all()
    )
    assert len(result[0][1]) == 2  # 2 species must be there

    result = (
        Supplier.nodes.traverse(
            species=Path(
                value="coffees__species",
                include_rels_in_return=False,
                include_nodes_in_return=False,
            )
        )
        .annotate(
            all_species=Collect(NodeNameResolver("coffees__species"), distinct=True),
            all_species_rels=Collect(
                RelationNameResolver("coffees__species"), distinct=True
            ),
        )
        .all()
    )
    assert len(result[0][1]) == 2  # 2 species must be there
    assert len(result[0][2]) == 3  # 3 species relations must be there


@mark_sync_test
def test_resolve_subgraph():
    arabica = Species(name="Arabica").save()
    robusta = Species(name="Robusta").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    nescafe_gold = Coffee(name="Nescafe Gold", price=11).save()

    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(tesco)
    nescafe.species.connect(arabica)
    nescafe_gold.species.connect(robusta)

    with pytest.raises(
        RuntimeError,
        match=re.escape(
            "Nothing to resolve. Make sure to include relations in the result using traverse() or filter()."
        ),
    ):
        result = Supplier.nodes.resolve_subgraph()

    result = Supplier.nodes.traverse("coffees__species").resolve_subgraph()
    assert len(result) == 2

    assert hasattr(result[0], "_relations")
    assert "coffees" in result[0]._relations
    coffees = result[0]._relations["coffees"]
    assert hasattr(coffees, "_relations")
    assert "species" in coffees._relations

    assert hasattr(result[1], "_relations")
    assert "coffees" in result[1]._relations
    coffees = result[1]._relations["coffees"]
    assert hasattr(coffees, "_relations")
    assert "species" in coffees._relations


@mark_sync_test
def test_resolve_subgraph_optional():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    nescafe_gold = Coffee(name="Nescafe Gold", price=11).save()

    tesco = Supplier(name="Tesco", delivery_cost=3).save()
    nescafe.suppliers.connect(tesco)
    nescafe_gold.suppliers.connect(tesco)
    nescafe.species.connect(arabica)

    result = Supplier.nodes.traverse(
        Path(value="coffees__species", optional=True)
    ).resolve_subgraph()
    assert len(result) == 1

    assert hasattr(result[0], "_relations")
    assert "coffees" in result[0]._relations
    coffees = result[0]._relations["coffees"]
    assert hasattr(coffees, "_relations")
    assert "species" in coffees._relations
    assert coffees._relations["species"] == arabica


@mark_sync_test
def test_subquery():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    supplier1 = Supplier(name="Supplier 1", delivery_cost=3).save()
    supplier2 = Supplier(name="Supplier 2", delivery_cost=20).save()

    nescafe.suppliers.connect(supplier1)
    nescafe.suppliers.connect(supplier2)
    nescafe.species.connect(arabica)

    subquery = Coffee.nodes.subquery(
        Coffee.nodes.traverse(suppliers="suppliers")
        .intermediate_transform(
            {"suppliers": {"source": "suppliers"}}, ordering=["suppliers.delivery_cost"]
        )
        .annotate(supps=Last(Collect("suppliers"))),
        ["supps"],
        [NodeNameResolver("self")],
    )
    result = subquery.all()
    assert len(result) == 1
    assert len(result[0]) == 2
    assert result[0][0] == supplier2

    supps_nodeset = Coffee.nodes.traverse(suppliers="suppliers").annotate(
        supps=Collect("suppliers")
    )
    with pytest.raises(
        RuntimeError,
        match=re.escape("Variable 'unknown' is not returned by subquery."),
    ):
        Coffee.nodes.subquery(supps_nodeset, ["unknown"])

    result_string_context = subquery.subquery(
        Coffee.nodes.traverse(supps2="suppliers").annotate(supps2=Collect("supps")),
        ["supps2"],
        ["supps"],
    )
    result_string_context = result_string_context.all()
    assert len(result) == 1
    additional_elements = [
        item for item in result_string_context[0] if item not in result[0]
    ]
    assert len(additional_elements) == 1
    assert isinstance(additional_elements[0], list)

    supps_nodeset = Coffee.nodes.traverse(suppliers="suppliers").annotate(
        supps=Collect("suppliers")
    )
    with pytest.raises(
        ValueError, match=r"Wrong variable specified in initial context"
    ):
        Coffee.nodes.subquery(supps_nodeset, ["supps"], [2])


@mark_sync_test
def test_subquery_other_node():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    supplier1 = Supplier(name="Supplier 1", delivery_cost=3).save()
    supplier2 = Supplier(name="Supplier 2", delivery_cost=20).save()

    nescafe.suppliers.connect(supplier1)
    nescafe.suppliers.connect(supplier2)
    nescafe.species.connect(arabica)

    result = Coffee.nodes.subquery(
        Supplier.nodes.filter(name="Supplier 2").intermediate_transform(
            {
                "cost": {
                    "source": "supplier",
                    "source_prop": "delivery_cost",
                    "include_in_return": True,
                }
            }
        ),
        ["cost"],
    )
    result = result.all()
    assert len(result) == 1
    assert result[0][0] == 20


@mark_sync_test
def test_intermediate_transform():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    supplier1 = Supplier(name="Supplier 1", delivery_cost=3).save()
    supplier2 = Supplier(name="Supplier 2", delivery_cost=20).save()

    nescafe.suppliers.connect(supplier1, {"since": datetime(2020, 4, 1, 0, 0)})
    nescafe.suppliers.connect(supplier2, {"since": datetime(2010, 4, 1, 0, 0)})
    nescafe.species.connect(arabica)

    result = (
        Coffee.nodes.traverse("suppliers")
        .intermediate_transform(
            {
                "coffee": {"source": "coffee", "include_in_return": True},
                "suppliers": {"source": NodeNameResolver("suppliers")},
                "r": {"source": RelationNameResolver("suppliers")},
                "cost": {
                    "source": NodeNameResolver("suppliers"),
                    "source_prop": "delivery_cost",
                },
            },
            distinct=True,
            ordering=["-r.since"],
        )
        .annotate(oldest_supplier=Last(Collect("suppliers")))
        .all()
    )

    assert len(result) == 1
    assert result[0][0] == nescafe
    assert result[0][1] == supplier2

    traversal = Coffee.nodes.traverse(suppliers="suppliers")
    wrong_source = Collect("suppliers")
    with pytest.raises(
        ValueError,
        match=re.escape(
            r"Wrong source type specified for variable 'test', should be a string or an instance of NodeNameResolver or RelationNameResolver"
        ),
    ):
        traversal.intermediate_transform({"test": {"source": wrong_source}})
    with pytest.raises(
        ValueError,
        match=re.escape(
            r"You must provide one variable at least when calling intermediate_transform()"
        ),
    ):
        traversal.intermediate_transform({})


@mark_sync_test
def test_mix_functions():
    # Test with a mix of all advanced querying functions

    eiffel_tower = Building(name="Eiffel Tower").save()
    empire_state_building = Building(name="Empire State Building").save()
    miranda = Student(name="Miranda").save()
    miranda.lives_in.connect(empire_state_building)
    jean_pierre = Student(name="Jean-Pierre").save()
    jean_pierre.lives_in.connect(eiffel_tower)
    mireille = Student(name="Mireille").save()
    mimoun_jr = Student(name="Mimoun Jr").save()
    mimoun = Student(name="Mimoun").save()
    mireille.lives_in.connect(eiffel_tower)
    mimoun_jr.lives_in.connect(eiffel_tower)
    mimoun.lives_in.connect(eiffel_tower)
    mimoun.parents.connect(mireille)
    mimoun.children.connect(mimoun_jr)
    math = Course(name="Math").save()
    dessin = Course(name="Dessin").save()
    mimoun.courses.connect(
        math,
        {
            "level": "1.2",
            "start_date": datetime(2020, 6, 2),
            "end_date": datetime(2020, 12, 31),
        },
    )
    mimoun.courses.connect(
        math,
        {
            "level": "1.1",
            "start_date": datetime(2020, 1, 1),
            "end_date": datetime(2020, 6, 1),
        },
    )
    mimoun_jr.courses.connect(
        math,
        {
            "level": "1.1",
            "start_date": datetime(2020, 1, 1),
            "end_date": datetime(2020, 6, 1),
        },
    )

    mimoun_jr.preferred_course.connect(dessin)

    full_nodeset = (
        Student.nodes.filter(name__istartswith="m", lives_in__name="Eiffel Tower")
        .order_by("name")
        .traverse(
            "parents",
            Path(value="children__preferred_course", optional=True),
        )
        .subquery(
            Student.nodes.traverse("courses")
            .intermediate_transform(
                {"rel": {"source": RelationNameResolver("courses")}},
                ordering=[
                    RawCypher("toInteger(split(rel.level, '.')[0])"),
                    RawCypher("toInteger(split(rel.level, '.')[1])"),
                    "rel.end_date",
                    "rel.start_date",
                ],
            )
            .annotate(
                latest_course=Last(Collect("rel")),
            ),
            ["latest_course"],
        )
    )

    subgraph = full_nodeset.annotate(
        children=Collect(NodeNameResolver("children"), distinct=True),
        children_preferred_course=Collect(
            NodeNameResolver("children__preferred_course"), distinct=True
        ),
    ).resolve_subgraph()

    assert len(subgraph) == 2
    assert subgraph[0] == mimoun
    assert subgraph[1] == mimoun_jr
    mimoun_returned_rels = subgraph[0]._relations
    assert mimoun_returned_rels["children"] == mimoun_jr
    assert mimoun_returned_rels["children"]._relations["preferred_course"] == dessin
    assert mimoun_returned_rels["parents"] == mireille
    assert mimoun_returned_rels["latest_course_relationship"].level == "1.2"


@mark_sync_test
def test_issue_795():
    jim = PersonX(name="Jim", age=3).save()  # Create
    jim.age = 4
    jim.save()  # Update, (with validation)

    germany = CountryX(code="DE").save()
    jim.country.connect(germany)
    berlin = CityX(name="Berlin").save()
    berlin.country.connect(germany)
    jim.city.connect(berlin)

    traversal = PersonX.nodes.traverse("country")
    with pytest.raises(
        RelationshipClassNotDefined,
        match=r"[\s\S]*Note that when using the traverse method, the relationship type must be defined in the model.*",
    ):
        traversal.all()


@mark_sync_test
def test_in_filter_with_array_property():
    tags = ["smoother", "sweeter", "chocolate", "sugar"]
    no_match = ["organic"]
    arabica = Species(name="Arabica", tags=tags).save()

    assert arabica in Species.nodes.filter(
        tags__in=tags
    ), "Species not found by tags given"
    assert arabica in Species.nodes.filter(
        Q(tags__in=tags)
    ), "Species not found with Q by tags given"
    assert arabica not in Species.nodes.filter(
        ~Q(tags__in=tags)
    ), "Species found by tags given in negated query"
    assert arabica not in Species.nodes.filter(
        tags__in=no_match
    ), "Species found by tags with not match tags given"


@mark_sync_test
def test_exists_filter():
    jim = PersonX(name="Jim", age=3).save()
    tom = PersonX(name="tom", age=33).save()
    germany = CountryX(code="DE").save()
    jim.country.connect(germany)
    tom.country.connect(germany)
    berlin = CityX(name="Berlin").save()
    berlin.country.connect(germany)
    jim.city.connect(berlin)

    wrong_exists_filter = PersonX.nodes.filter(city__exists="WRONG")
    with pytest.raises(ValueError):
        wrong_exists_filter.all()

    result = PersonX.nodes.filter(city__exists=True)
    assert result[0] == jim
    result = PersonX.nodes.filter(city__exists=False)
    assert result[0] == tom
    result = PersonX.nodes.filter(city__country__exists=True)
    assert len(result) == 1
    result = PersonX.nodes.filter(country__exists=True)
    assert len(result) == 2

    result = PersonX.nodes.filter(name="Jim", country__exists=True)
    assert result[0] == jim

    result = PersonX.nodes.filter(city__name="Berlin", country__exists=True)
    assert result[0][0] == jim


@mark_sync_test
def test_unique_variables():
    arabica = Species(name="Arabica").save()
    nescafe = Coffee(name="Nescafe", price=99).save()
    gold3000 = Coffee(name="Gold 3000", price=11).save()
    supplier1 = Supplier(name="Supplier 1", delivery_cost=3).save()
    supplier2 = Supplier(name="Supplier 2", delivery_cost=20).save()
    supplier3 = Supplier(name="Supplier 3", delivery_cost=20).save()

    nescafe.suppliers.connect(supplier1, {"since": datetime(2020, 4, 1, 0, 0)})
    nescafe.suppliers.connect(supplier2, {"since": datetime(2010, 4, 1, 0, 0)})
    nescafe.species.connect(arabica)
    gold3000.suppliers.connect(supplier1, {"since": datetime(2020, 4, 1, 0, 0)})
    gold3000.species.connect(arabica)

    nodeset = Supplier.nodes.traverse("coffees", "coffees__species").filter(
        coffees__name="Nescafe"
    )
    ast = nodeset.query_cls(nodeset).build_ast()
    query = ast.build_query()
    assert "coffee_coffees1" in query
    assert "coffee_coffees2" in query
    results = nodeset.all()
    # This will be 3 because 2 suppliers for Nescafe and 1 for Gold 3000
    # Gold 3000 is traversed because coffees__species redefines the coffees traversal
    assert len(results) == 3

    nodeset = (
        Supplier.nodes.traverse("coffees", "coffees__species")
        .filter(coffees__name="Nescafe")
        .unique_variables("coffees")
    )
    ast = nodeset.query_cls(nodeset).build_ast()
    query = ast.build_query()
    assert "coffee_coffees" in query
    assert "coffee_coffees1" not in query
    assert "coffee_coffees2" not in query
    results = nodeset.all()
    # This will 2 because Gold 3000 is excluded this time
    # As coffees will be reused in coffees__species
    assert len(results) == 2


@mark_sync_test
def test_async_iterator():
    n = 10
    if Util.is_async_code:
        for i in range(n):
            Coffee(name=f"xxx_{i}", price=i).save()

        nodes = Coffee.nodes
        # assert that nodes was created
        assert isinstance(nodes, list)
        assert all(isinstance(i, Coffee) for i in nodes)
        assert len(nodes) == n

        counter = 0
        for node in Coffee.nodes:
            assert isinstance(node, Coffee)
            counter += 1

        # assert that generator runs loop above
        assert counter == n

        counter = 0
        for node in Coffee.nodes:
            assert isinstance(node, Coffee)
            counter += 1

        # assert that generator runs loop above
        assert counter == n


@mark_sync_test
def test_async_iterator_streaming():
    """Test that iteration truly streams results without loading all into memory."""
    if Util.is_async_code:
        # Create test data
        n = 5
        for i in range(n):
            Coffee(name=f"stream_test_{i}", price=i * 10).save()

        # Test streaming with filters
        counter = 0
        for node in Coffee.nodes.filter(name__istartswith="stream_test"):
            assert isinstance(node, Coffee)
            assert node.name.startswith("stream_test")
            counter += 1

        assert counter == n

        # Test that iteration works within a transaction
        with db.transaction:
            counter = 0
            for node in Coffee.nodes.filter(name__istartswith="stream_test"):
                assert isinstance(node, Coffee)
                counter += 1
            assert counter == n

        # Test early break (streaming should handle partial iteration)
        counter = 0
        for node in Coffee.nodes.filter(name__istartswith="stream_test"):
            counter += 1
            if counter >= 2:
                break
        assert counter == 2

        # Test with order_by
        prices = []
        for node in Coffee.nodes.filter(name__istartswith="stream_test").order_by(
            "price"
        ):
            prices.append(node.price)

        assert prices == sorted(prices)
        assert len(prices) == n


def assert_last_query_startswith(mock_func, query) -> bool:
    return mock_func.call_args_list[-1].kwargs["query"].startswith(query)


def create_mock_async_result():
    """Create a mock Result that behaves like neo4j.Result"""
    mock_result = MagicMock()
    mock_result.keys.return_value = ()

    # Create an async iterator that yields empty records
    def iter(self):
        return
        yield  # This makes it an async generator

    mock_result.__iter__ = iter
    return mock_result


@mark_sync_test
def test_parallel_runtime(mocker):
    if not db.version_is_higher_than("5.13") or not db.edition_is_enterprise():
        pytest.skip("Only supported for Enterprise 5.13 and above.")

    assert db.parallel_runtime_available()

    # Parallel should be applied to custom Cypher query
    with db.parallel_read_transaction:
        # Mock transaction.run to access executed query
        # Assert query starts with CYPHER runtime=parallel
        assert db._parallel_runtime == True
        mock_transaction_run = mocker.patch(
            "neo4j.Transaction.run",
            new_callable=Mock,
            return_value=create_mock_async_result(),
        )
        db.cypher_query("MATCH (n:Coffee) RETURN n")
        assert assert_last_query_startswith(
            mock_transaction_run, "CYPHER runtime=parallel"
        )
    # Test exiting the context sets the parallel_runtime to False
    assert db._parallel_runtime == False

    # Parallel should be applied to neomodel queries
    with db.parallel_read_transaction:
        mock_transaction_run_2 = mocker.patch(
            "neo4j.Transaction.run",
            new_callable=Mock,
            return_value=create_mock_async_result(),
        )
        Coffee.nodes.all()
        assert assert_last_query_startswith(
            mock_transaction_run_2, "CYPHER runtime=parallel"
        )


@mark_sync_test
def test_parallel_runtime_conflict(mocker):
    if db.version_is_higher_than("5.13") and db.edition_is_enterprise():
        pytest.skip("Test for unavailable parallel runtime.")

    assert not db.parallel_runtime_available()
    mock_transaction_run = mocker.patch(
        "neo4j.Transaction.run",
        new_callable=Mock,
        return_value=create_mock_async_result(),
    )

    def query_in_parallel_read_transaction():
        with db.parallel_read_transaction:
            Coffee.nodes.all()
            return db._parallel_runtime

    with pytest.warns(
        UserWarning,
        match="Parallel runtime is only available in Neo4j Enterprise Edition 5.13",
    ):
        parallel_runtime = query_in_parallel_read_transaction()
    assert not parallel_runtime
    assert not assert_last_query_startswith(
        mock_transaction_run, "CYPHER runtime=parallel"
    )


class MemberOfRelationship(StructuredRel):
    tags = ArrayProperty(StringProperty(), required=True)


class Player(StructuredNode):
    name = StringProperty(unique_index=True, required=True)
    tags = ArrayProperty(StringProperty(), required=True)
    club = RelationshipTo(
        "Club", "MEMBER_OF", model=MemberOfRelationship, cardinality=ZeroOrOne
    )


class Club(StructuredNode):
    name = StringProperty(unique_index=True, required=True)
    members = RelationshipFrom("Player", "MEMBER_OF", model=MemberOfRelationship)


@mark_sync_test
def test_includes_filter_with_nodeset():
    ronaldo = Player(name="Ronaldo", tags=["player", "striker", "portugal"]).save()
    messi = Player(name="Messi", tags=["player", "striker", "argentina"]).save()

    # includes (single element), also with a Q object
    assert ronaldo in Player.nodes.filter(Q(tags__includes="striker"))
    assert ronaldo in Player.nodes.filter(tags__includes="striker")
    assert messi in Player.nodes.filter(tags__includes="striker")
    assert ronaldo in Player.nodes.filter(tags__includes="portugal")
    assert messi not in Player.nodes.filter(tags__includes="portugal")

    # includes_any
    assert ronaldo in Player.nodes.filter(
        Q(tags__includes_any=["portugal", "argentina"])
    )
    assert ronaldo in Player.nodes.filter(tags__includes_any=["portugal", "argentina"])
    assert messi in Player.nodes.filter(tags__includes_any=["portugal", "argentina"])
    assert messi in Player.nodes.filter(tags__includes_any=["portugal", "striker"])

    # includes_all
    assert ronaldo in Player.nodes.filter(Q(tags__includes_all=["player", "striker"]))
    assert messi in Player.nodes.filter(tags__includes_all=["player", "striker"])
    assert ronaldo in Player.nodes.filter(
        tags__includes_all=["player", "striker", "portugal"]
    )
    assert ronaldo not in Player.nodes.filter(
        tags__includes_all=["player", "striker", "argentina"]
    )
    assert messi not in Player.nodes.filter(
        tags__includes_all=["player", "striker", "portugal"]
    )


@mark_sync_test
def test_includes_filter_with_traversal():
    enrique = Player(name="Enrique", tags=["spain"]).save()
    donnarumma = Player(name="Donnarumma", tags=["italia"]).save()
    dembele = Player(name="Dembele", tags=["france"]).save()
    marquinhos = Player(name="Marquinhos", tags=["brasil"]).save()
    kolomuani = Player(name="Kolo Muani", tags=["congo"]).save()

    psg = Club(name="PSG").save()
    psg.members.connect(enrique, properties={"tags": ["coach"]})
    psg.members.connect(donnarumma, properties={"tags": ["player", "goalkeeper"]})
    psg.members.connect(marquinhos, properties={"tags": ["player", "defender"]})
    psg.members.connect(dembele, properties={"tags": ["player", "forward"]})
    psg.members.connect(kolomuani, properties={"tags": ["player", "forward"]})

    # includes on a relationship ArrayProperty, via match()
    players = psg.members.match(tags__includes="player").all()
    assert donnarumma in players
    assert dembele in players
    assert marquinhos in players
    assert kolomuani in players
    assert enrique not in players
    assert donnarumma in psg.members.match(tags__includes="goalkeeper").all()
    assert dembele not in psg.members.match(tags__includes="goalkeeper").all()

    # includes_any
    players = psg.members.match(tags__includes_any=["defender", "forward"]).all()
    assert donnarumma not in players
    assert dembele in players
    assert marquinhos in players
    assert kolomuani in players
    assert enrique not in players

    # includes_all
    players = psg.members.match(tags__includes_all=["player", "forward"]).all()
    assert donnarumma not in players
    assert marquinhos not in players
    assert enrique not in players
    assert dembele in players
    assert kolomuani in players


@mark_sync_test
def test_includes_filter_invalid_arguments():
    # NodeSet.filter() defers validation to query build, so force it with .all()
    # includes requires an ArrayProperty
    nodeset = Player.nodes.filter(name__includes="striker")
    with pytest.raises(
        ValueError, match=r"must be an ArrayProperty to use the includes operator"
    ):
        nodeset.all()

    # includes takes a single element, not a list/tuple
    nodeset = Player.nodes.filter(tags__includes=["player", "striker"])
    with pytest.raises(
        ValueError, match=r"Value must be a single element for includes"
    ):
        nodeset.all()

    # includes_all / includes_any require an ArrayProperty
    nodeset = Player.nodes.filter(name__includes_all=["striker"])
    with pytest.raises(
        ValueError,
        match=r"must be an ArrayProperty to use the includes_all/includes_any",
    ):
        nodeset.all()
    nodeset = Player.nodes.filter(name__includes_any=["striker"])
    with pytest.raises(
        ValueError,
        match=r"must be an ArrayProperty to use the includes_all/includes_any",
    ):
        nodeset.all()

    # includes_all / includes_any take a list or tuple, not a single element
    nodeset = Player.nodes.filter(tags__includes_all="striker")
    with pytest.raises(ValueError, match=r"Value must be a list or tuple"):
        nodeset.all()
    nodeset = Player.nodes.filter(tags__includes_any="striker")
    with pytest.raises(ValueError, match=r"Value must be a list or tuple"):
        nodeset.all()


def test_negated_unary_filter_has_no_parameter():
    qb = QueryBuilder(NodeSet(Coffee))
    qb.build_where_stmt("coffee", [{"__NOT__": {"price": ("IS NULL", None)}}], Coffee)
    assert qb._ast.where == ["NOT coffee.price IS NULL"]
    assert not qb._query_params


@mark_sync_test
def test_skip_without_limit():
    node_set = NodeSet(Coffee).__getitem__(slice(2, None))
    qb = QueryBuilder(node_set).build_ast()
    query = qb.build_query()
    assert query.endswith(" SKIP 2")
    assert " LIMIT " not in query


def test_semantic_filter_as_positional_argument():
    first = VectorFilter(topk=1, vector_attribute_name="v", candidate_vector=[0.1])
    second = VectorFilter(topk=2, vector_attribute_name="v", candidate_vector=[0.2])
    node_set = NodeSet(Coffee).filter(first, second, name="Java")
    # Only the first semantic filter is used, and none reaches the Q filters.
    assert node_set.semantic_query is first
    assert "VectorFilter" not in repr(node_set.q_filters)
