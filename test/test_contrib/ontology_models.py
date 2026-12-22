"""
Node and relationship models for test_ontology.py.

They use features that need a recent Neo4j (relationship unique constraints,
full-text and vector indexes), so they must not be loaded while the sync suite's
session fixture runs install_all_labels() over every loaded StructuredNode
subclass: on older servers that raises FeatureNotSupported. test_ontology.py
imports this module lazily, from a fixture; root-level tests run after the
async and sync suites (see test/conftest.py). Not named test_*, so pytest does
not collect (import) it.
"""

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


class OntoActedIn(StructuredRel):
    """An actor's part in a movie."""

    role = StringProperty(required=True, index=True)
    billing = IntegerProperty(unique_index=True)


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


class OntoOwnedMixin:
    """Plain mixin (not a node class) shared by unrelated node classes."""

    owner = RelationshipTo("OntoCity", "ONTO_OWNED_BY")


class OntoOwned(StructuredNode, OntoOwnedMixin):
    pass


class OntoOwnedChild(OntoOwned):
    pass


class OntoOtherOwned(StructuredNode, OntoOwnedMixin):
    pass


class OntoAbstractPlace(StructuredNode):
    __abstract_node__ = True
    located_at = RelationshipTo("OntoCity", "ONTO_LOCATED_AT")


class OntoShop(OntoAbstractPlace):
    pass


class OntoBookShop(OntoShop):
    pass


class OntoMuseum(OntoAbstractPlace):
    pass


CLASSES = [OntoPerson, OntoActor, OntoMovie, OntoCity, OntoAsyncThing]
