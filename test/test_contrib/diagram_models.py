"""
Models for test_diagram.py.

Imported lazily by the tests, not at collection: defining these classes makes
them visible to every other test that looks at all loaded node classes.

Relationship types with a model are prefixed: neomodel keeps one registry of
relationship models for the whole process, keyed by type.
"""

from neomodel import (
    ArrayProperty,
    AsyncRelationshipTo,
    AsyncStructuredNode,
    DateProperty,
    DateTimeProperty,
    One,
    OneOrMore,
    Relationship,
    RelationshipFrom,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    StructuredRel,
    UniqueIdProperty,
    ZeroOrMore,
    ZeroOrOne,
)


class DiagEmployment(StructuredRel):
    since = DateProperty(required=True)


class DiagDetailedEmployment(DiagEmployment):
    role = StringProperty()


class DiagOther(DiagEmployment):
    note = StringProperty()


class DiagAuditMixin:
    """Not a node class."""

    note = StringProperty()
    audited_by = RelationshipTo("DiagPerson", "AUDITED_BY", cardinality=ZeroOrOne)


class DiagAuditable(StructuredNode):
    __abstract_node__ = True
    uid = UniqueIdProperty()
    created_by = RelationshipTo("DiagPerson", "CREATED_BY", cardinality=One)


class DiagPlainBase(StructuredNode):
    """An abstract class with no relationship."""

    __abstract_node__ = True


class DiagPerson(DiagPlainBase):
    """
    Someone.

    Second paragraph.
    """

    __optional_labels__ = ["DiagVip"]
    name = StringProperty(required=True, index=True)
    email = StringProperty(unique_index=True)
    born = DateProperty()
    seen_at = DateTimeProperty()
    tags = ArrayProperty(StringProperty())
    knows = Relationship("DiagPerson", "KNOWS")
    works_at = RelationshipTo(
        "DiagStore", "DIAG_WORKS_AT", cardinality=OneOrMore, model=DiagEmployment
    )


class DiagManager(DiagPerson):
    level = StringProperty()


class DiagStore(DiagPlainBase, DiagAuditMixin):
    staff = RelationshipFrom(
        "DiagPerson",
        "DIAG_WORKS_AT",
        cardinality=ZeroOrMore,
        model=DiagDetailedEmployment,
    )
    by_card = RelationshipTo("DiagCard", "PAID_BY", exclusion_group="payment")
    by_cash = RelationshipTo("DiagCash", "PAID_IN", exclusion_group="payment")


class DiagFlagship(DiagStore):
    pass


class DiagCard(StructuredNode):
    partner = Relationship("DiagCash", "PARTNER", cardinality=ZeroOrOne)


class DiagCash(StructuredNode):
    partner = Relationship("DiagCard", "PARTNER", cardinality=One)


class DiagProductRoot(DiagAuditable):
    versions = RelationshipTo(
        "DiagProductValue",
        "DIAG_HAS_VERSION",
        cardinality=OneOrMore,
        model=DiagDetailedEmployment,
    )
    latest = RelationshipTo("DiagProductValue", "LATEST", cardinality=One)
    replaced_by = RelationshipTo("DiagProductValue", "REPLACED_BY")


class DiagProductValue(StructuredNode):
    title = StringProperty()
    sold_in = RelationshipTo("DiagStore", "DIAG_SOLD_IN", model=DiagOther)
    root = RelationshipFrom("DiagProductRoot", "DIAG_HAS_VERSION", model=DiagOther)


class DiagTagRoot(StructuredNode):
    versions = RelationshipTo("DiagTagValue", "DIAG_HAS_VERSION")
    latest = RelationshipTo("DiagTagValue", "LATEST")


class DiagTagValue(StructuredNode):
    pass


class DiagAsyncThing(AsyncStructuredNode):
    next = AsyncRelationshipTo("DiagAsyncThing", "NEXT")


CLASSES = [
    DiagAuditable,
    DiagPlainBase,
    DiagPerson,
    DiagManager,
    DiagStore,
    DiagFlagship,
    DiagCard,
    DiagCash,
    DiagProductRoot,
    DiagProductValue,
    DiagTagRoot,
    DiagTagValue,
    DiagAsyncThing,
]
