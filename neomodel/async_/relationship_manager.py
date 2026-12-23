import functools
import inspect
import sys
from importlib import import_module
from typing import TYPE_CHECKING, Any, AsyncIterator, Callable, Optional

from neomodel.async_.database import adb
from neomodel.async_.match import (
    AsyncNodeSet,
    AsyncTraversal,
    _rel_helper,
    _rel_merge_helper,
)
from neomodel.async_.node import AsyncStructuredNode
from neomodel.async_.relationship import AsyncStructuredRel
from neomodel.exceptions import (
    MutualExclusionViolation,
    NotConnected,
    RelationshipClassRedefined,
)
from neomodel.util import (
    RelationshipDirection,
    enumerate_traceback,
    escape_label,
    get_graph_entity_properties,
)

if TYPE_CHECKING:
    from neomodel.async_.match import AsyncBaseSet


# check source node is saved and not deleted
def check_source(fn: Callable) -> Callable:
    fn_name = fn.__name__

    @functools.wraps(fn)
    def checker(self: Any, *args: Any, **kwargs: Any) -> Callable:
        self.source._pre_action_check(self.name + "." + fn_name)
        return fn(self, *args, **kwargs)

    return checker


# checks if obj is a direct subclass, 1 level
def is_direct_subclass(obj: Any, classinfo: Any) -> bool:
    for base in obj.__bases__:
        if base == classinfo:
            return True
    return False


class AsyncRelationshipManager:
    """
    Base class for all relationships managed through neomodel.

    I.e the 'friends' object in  `user.friends.all()`
    """

    source: Any
    source_class: Any
    name: str
    definition: dict
    description: str = "relationship"

    def __init__(self, source: Any, key: str, definition: dict):
        self.source = source
        self.source_class = source.__class__
        self.name = key
        self.definition = definition

    def __str__(self) -> str:
        direction = "either"
        if self.definition["direction"] == RelationshipDirection.OUTGOING:
            direction = "a outgoing"
        elif self.definition["direction"] == RelationshipDirection.INCOMING:
            direction = "a incoming"

        return f"{self.description} in {direction} direction of type {self.definition['relation_type']} on node ({self.source.element_id}) of class '{self.source_class.__name__}'"

    def __await__(self) -> Any:
        return self.all().__await__()  # type: ignore[attr-defined, unused-ignore]

    async def check_cardinality(self, node: "AsyncStructuredNode") -> None:
        """
        Check whether a new connection to a node would violate the cardinality
        of the relationship.

        :param node: The node that is being connected.
        :type: AsyncStructuredNode
        :raises: AttemptedCardinalityViolation
        """

    async def check_mutual_exclusion(self) -> None:
        """
        Check whether connecting this relationship would violate a mutual
        exclusion group. Relationships sharing the same ``exclusion_group`` on
        the source node are mutually exclusive: at most one of them may hold any
        connection at a time (this is orthogonal to each relationship's own
        cardinality).

        :raises: MutualExclusionViolation
        """
        group = self.definition.get("exclusion_group")
        if not group:
            return
        for rel_name, rel_def in self.source.defined_properties(
            rels=True, aliases=False, properties=False
        ).items():
            if rel_name == self.name:
                continue
            if rel_def.definition.get("exclusion_group") != group:
                continue
            if await getattr(self.source, rel_name).get_len() > 0:
                raise MutualExclusionViolation(
                    f"Cannot connect '{self.name}': relationship '{rel_name}' "
                    f"(mutual exclusion group '{group}') is already connected"
                )

    def _check_node(self, obj: type["AsyncStructuredNode"]) -> None:
        """check for valid node i.e correct class and is saved"""
        if not issubclass(type(obj), self.definition["node_class"]):
            raise ValueError(
                "Expected node of class " + self.definition["node_class"].__name__
            )
        if not hasattr(obj, "element_id"):
            raise ValueError("Can't perform operation on unsaved node " + repr(obj))

    async def _check_inverse_cardinality(self, node: "AsyncStructuredNode") -> None:
        """Check the cardinality on the remote end of the relationship, if defined."""
        for rel_name, rel_def in node.defined_properties(
            rels=True, aliases=False, properties=False
        ).items():
            # In order to find the inverse relationship, we need to check
            # that the relationship type is the same, the direction is
            # opposite, and the node class is the same as the source.
            if (
                rel_def.definition["relation_type"] == self.definition["relation_type"]
                and rel_def.definition["direction"] != self.definition["direction"]
                and rel_def.definition["node_class"] == self.source_class
            ):
                inverse_rel = getattr(node, rel_name)
                await inverse_rel.check_cardinality(self.source)
                return

    @check_source
    async def connect(
        self, node: "AsyncStructuredNode", properties: dict[str, Any] | None = None
    ) -> AsyncStructuredRel | None:
        """
        Connect a node

        :param node:
        :param properties: for the new relationship
        :type: dict
        :return:
        """
        self._check_node(node)
        await self.check_cardinality(node)
        await self.check_mutual_exclusion()
        await self._check_inverse_cardinality(node)

        if not self.definition["model"] and properties:
            raise NotImplementedError(
                "Relationship properties without using a relationship model "
                "is no longer supported."
            )

        params = {}
        rel_model = self.definition["model"]
        rel_prop = None

        if rel_model:
            rel_prop = {}
            # need to generate defaults etc to create fake instance
            tmp = rel_model(**properties) if properties else rel_model()
            # build params and place holders to pass to rel_helper
            for prop, val in rel_model.deflate(tmp.__properties__).items():
                if val is not None:
                    rel_prop[prop] = "$" + prop
                else:
                    rel_prop[prop] = None
                params[prop] = val

            if hasattr(tmp, "pre_save"):
                tmp.pre_save()

        new_rel = _rel_merge_helper(
            lhs="us",
            rhs="them",
            ident="r",
            relation_properties=rel_prop,
            **self.definition,
        )
        q = (
            f"MATCH (them), (us) WHERE {await adb.get_id_method()}(them)=$them and {await adb.get_id_method()}(us)=$self "
            "MERGE" + new_rel
        )

        params["them"] = await adb.parse_element_id(node.element_id)

        if not rel_model:
            await self.source.cypher(q, params)
            return None

        results = await self.source.cypher(q + " RETURN r", params)
        rel_ = results[0][0][0]
        rel_instance = self._set_start_end_cls(rel_model.inflate(rel_), node)

        if hasattr(rel_instance, "post_save"):
            rel_instance.post_save()

        return rel_instance

    @check_source
    async def replace(
        self, node: "AsyncStructuredNode", properties: dict[str, Any] | None = None
    ) -> None:
        """
        Disconnect all existing nodes and connect the supplied node

        :param node:
        :param properties: for the new relationship
        :type: dict
        :return:
        """
        self._check_node(node)
        # Call the base implementation on purpose: cardinality classes such as
        # One and OneOrMore override disconnect_all() to raise, because it would
        # leave the node without a relationship. replace() always ends with a new
        # relationship in place of the old ones, so it is allowed for them.
        await AsyncRelationshipManager.disconnect_all(self)
        await self.connect(node, properties)

    @check_source
    async def relationship(
        self, node: "AsyncStructuredNode"
    ) -> AsyncStructuredRel | None:
        """
        Retrieve the relationship object for this first relationship between self and node.

        :param node:
        :return: StructuredRel
        """
        self._check_node(node)
        my_rel = _rel_helper(lhs="us", rhs="them", ident="r", **self.definition)
        q = (
            "MATCH "
            + my_rel
            + f" WHERE {await adb.get_id_method()}(them)=$them and {await adb.get_id_method()}(us)=$self RETURN r LIMIT 1"
        )
        results = await self.source.cypher(
            q, {"them": await adb.parse_element_id(node.element_id)}
        )
        rels = results[0]
        if not rels:
            return None

        rel_model = self.definition.get("model") or AsyncStructuredRel

        return self._set_start_end_cls(rel_model.inflate(rels[0][0]), node)

    @check_source
    async def all_relationships(
        self, node: "AsyncStructuredNode"
    ) -> list[AsyncStructuredRel]:
        """
        Retrieve all relationship objects between self and node.

        :param node:
        :return: [StructuredRel]
        """
        self._check_node(node)

        my_rel = _rel_helper(lhs="us", rhs="them", ident="r", **self.definition)
        q = f"MATCH {my_rel} WHERE {await adb.get_id_method()}(them)=$them and {await adb.get_id_method()}(us)=$self RETURN r "
        results = await self.source.cypher(
            q, {"them": await adb.parse_element_id(node.element_id)}
        )
        rels = results[0]
        if not rels:
            return []

        rel_model = self.definition.get("model") or AsyncStructuredRel
        return [
            self._set_start_end_cls(rel_model.inflate(rel[0]), node) for rel in rels
        ]

    def _set_start_end_cls(
        self, rel_instance: AsyncStructuredRel, obj: "AsyncStructuredNode"
    ) -> AsyncStructuredRel:
        if self.definition["direction"] == RelationshipDirection.INCOMING:
            rel_instance._start_node_class = obj.__class__
            rel_instance._end_node_class = self.source_class
        else:
            rel_instance._start_node_class = self.source_class
            rel_instance._end_node_class = obj.__class__
        return rel_instance

    @check_source
    async def reconnect(
        self, old_node: "AsyncStructuredNode", new_node: "AsyncStructuredNode"
    ) -> None:
        """
        Disconnect old_node and connect new_node copying over any properties on the original relationship.

        Useful for preventing cardinality violations

        :param old_node:
        :param new_node:
        :return: None
        """

        self._check_node(old_node)
        self._check_node(new_node)
        if old_node.element_id == new_node.element_id:
            return
        old_rel = _rel_helper(lhs="us", rhs="old", ident="r", **self.definition)

        # get list of properties on the existing rel
        old_node_element_id = await adb.parse_element_id(old_node.element_id)
        new_node_element_id = await adb.parse_element_id(new_node.element_id)
        result, _ = await self.source.cypher(
            f"""
                MATCH (us), (old) WHERE {await adb.get_id_method()}(us)=$self and {await adb.get_id_method()}(old)=$old
                MATCH {old_rel} RETURN r
            """,
            {"old": old_node_element_id},
        )
        if result:
            node_properties = get_graph_entity_properties(result[0][0])
            existing_properties = node_properties.keys()
        else:
            raise NotConnected("reconnect", self.source, old_node)

        # remove old relationship and create new one
        new_rel = _rel_merge_helper(lhs="us", rhs="new", ident="r2", **self.definition)
        q = (
            "MATCH (us), (old), (new) "
            f"WHERE {await adb.get_id_method()}(us)=$self and {await adb.get_id_method()}(old)=$old and {await adb.get_id_method()}(new)=$new "
            "MATCH " + old_rel
        )
        q += " MERGE" + new_rel

        # copy over properties if we have
        q += "".join([f" SET r2.{prop} = r.{prop}" for prop in existing_properties])
        q += " WITH r DELETE r"

        await self.source.cypher(
            q, {"old": old_node_element_id, "new": new_node_element_id}
        )

    @check_source
    async def disconnect(self, node: "AsyncStructuredNode") -> None:
        """
        Disconnect a node

        :param node:
        :return:
        """
        rel = _rel_helper(lhs="a", rhs="b", ident="r", **self.definition)
        q = f"""
                MATCH (a), (b) WHERE {await adb.get_id_method()}(a)=$self and {await adb.get_id_method()}(b)=$them
                MATCH {rel} DELETE r
            """
        await self.source.cypher(
            q, {"them": await adb.parse_element_id(node.element_id)}
        )

    @check_source
    async def disconnect_all(self) -> None:
        """
        Disconnect all nodes

        :return:
        """
        rhs = "b:" + escape_label(self.definition["node_class"].__label__)
        rel = _rel_helper(lhs="a", rhs=rhs, ident="r", **self.definition)
        q = (
            f"MATCH (a) WHERE {await adb.get_id_method()}(a)=$self MATCH "
            + rel
            + " DELETE r"
        )
        await self.source.cypher(q)

    @check_source
    def _new_traversal(self) -> AsyncTraversal:
        return AsyncTraversal(self.source, self.name, self.definition)

    # The methods below simply proxy the match engine.
    async def get(self, **kwargs: Any):
        """
        Retrieve a related node with the matching node properties.

        :param kwargs: same syntax as `NodeSet.filter()`
        :return: node
        """
        return await AsyncNodeSet(self._new_traversal()).get(**kwargs)

    async def get_or_none(self, **kwargs: dict):
        """
        Retrieve a related node with the matching node properties or return None.

        :param kwargs: same syntax as `NodeSet.filter()`
        :return: node
        """
        return await AsyncNodeSet(self._new_traversal()).get_or_none(**kwargs)

    def filter(self, *args: Any, **kwargs: dict) -> "AsyncBaseSet":
        """
        Retrieve related nodes matching the provided properties.

        :param args: a Q object
        :param kwargs: same syntax as `NodeSet.filter()`
        :return: NodeSet
        """
        return AsyncNodeSet(self._new_traversal()).filter(*args, **kwargs)

    def order_by(self, *props: Any) -> "AsyncBaseSet":
        """
        Order related nodes by specified properties

        :param props:
        :return: NodeSet
        """
        return AsyncNodeSet(self._new_traversal()).order_by(*props)

    def exclude(self, *args: Any, **kwargs: dict) -> "AsyncBaseSet":
        """
        Exclude nodes that match the provided properties.

        :param args: a Q object
        :param kwargs: same syntax as `NodeSet.filter()`
        :return: NodeSet
        """
        return AsyncNodeSet(self._new_traversal()).exclude(*args, **kwargs)

    async def is_connected(self, node: "AsyncStructuredNode") -> bool:
        """
        Check if a node is connected with this relationship type
        :param node:
        :return: bool
        """
        return await self._new_traversal().check_contains(node)

    async def single(self) -> Optional["AsyncStructuredNode"]:
        """
        Get a single related node or none.

        :return: StructuredNode
        """
        try:
            rels = await self
            return rels[0]
        except IndexError:
            return None

    def match(self, **kwargs: Any) -> AsyncNodeSet:
        """
        Return set of nodes whose relationship properties match supplied args

        :param kwargs: same syntax as `NodeSet.filter()`
        :return: NodeSet
        """
        return self._new_traversal().match(**kwargs)

    async def all(self) -> list:
        """
        Return all related nodes.

        :return: list
        """
        return await self._new_traversal().all()

    async def __aiter__(self) -> AsyncIterator:
        return self._new_traversal().__aiter__()

    async def get_len(self) -> int:
        return await self._new_traversal().get_len()

    async def check_bool(self) -> bool:
        return await self._new_traversal().check_bool()

    async def check_nonzero(self) -> bool:
        return await self._new_traversal().check_nonzero()

    async def check_contains(self, obj: Any) -> bool:
        return await self._new_traversal().check_contains(obj)

    async def get_item(self, key: int | slice) -> Any:
        return await self._new_traversal().get_item(key)


class AsyncRelationshipDefinition:
    def __init__(
        self,
        relation_type: str,
        cls_name: str | type,
        direction: int,
        manager: type[AsyncRelationshipManager] = AsyncRelationshipManager,
        model: type[AsyncStructuredRel] | None = None,
        exclusion_group: str | None = None,
    ) -> None:
        self._validate_class(cls_name, model)

        current_frame = inspect.currentframe()

        frame_number = 3
        for i, frame in enumerate_traceback(current_frame):
            if cls_name in frame.f_globals:
                frame_number = i
                break
        self.module_name = sys._getframe(frame_number).f_globals["__name__"]
        if "__file__" in sys._getframe(frame_number).f_globals:
            self.module_file = sys._getframe(frame_number).f_globals["__file__"]
        self._raw_class = cls_name
        self.manager = manager
        self.definition = {
            "relation_type": relation_type,
            "direction": direction,
            "model": model,
            "exclusion_group": exclusion_group,
        }

        if model is not None:
            # Relationships are easier to instantiate because
            # they cannot have multiple labels.
            # So, a relationship's type determines the class that should be
            # instantiated uniquely.
            # Here however, we still use a `frozenset([relation_type])`
            # to preserve the mapping type.
            label_set = frozenset([relation_type])
            try:
                # If the relationship mapping exists then it is attempted
                # to be redefined so that it applies to the same label.
                # In this case, it has to be ensured that the class
                # that is overriding the relationship is a descendant
                # of the already existing class.
                model_from_registry = adb._NODE_CLASS_REGISTRY[label_set]
                if not issubclass(model, model_from_registry):
                    is_parent = issubclass(model_from_registry, model)
                    if is_direct_subclass(model, AsyncStructuredRel) and not is_parent:
                        raise RelationshipClassRedefined(
                            relation_type,
                            adb._NODE_CLASS_REGISTRY,
                            adb._DB_SPECIFIC_CLASS_REGISTRY,
                            model,
                        )
                else:
                    adb._NODE_CLASS_REGISTRY[label_set] = model
            except KeyError:
                # If the mapping does not exist then it is simply created.
                adb._NODE_CLASS_REGISTRY[label_set] = model

    def _validate_class(
        self,
        cls_name: str | type[AsyncStructuredNode],
        model: type[AsyncStructuredRel] | None = None,
    ) -> None:
        if not isinstance(cls_name, str) and not isinstance(cls_name, type):
            raise ValueError("Expected class name or class got " + repr(cls_name))

        if model and not issubclass(model, (AsyncStructuredRel,)):
            raise ValueError("model must be a StructuredRel")

    def lookup_node_class(self) -> None:
        if not isinstance(self._raw_class, str):
            self.definition["node_class"] = self._raw_class
            return

        name = self._raw_class
        if name.find(".") == -1:
            module = self.module_name
        else:
            module, _, name = name.rpartition(".")

        if module not in sys.modules:
            module = self._import_module(module, name)
        self.definition["node_class"] = getattr(sys.modules[module], name)

    def _import_module(self, module: str, name: str) -> str:
        """Import the module holding class ``name``, resolving relative imports."""
        # yet another hack to get around python semantics
        # __name__ is the namespace of the parent module for __init__.py files,
        # and the namespace of the current module for other .py files,
        # therefore there's a need to define the namespace differently for
        # these two cases in order for . in relative imports to work correctly
        # (i.e. to mean the same thing for both cases).
        # For example in the comments below, namespace == myapp, always
        if not hasattr(self, "module_file"):
            raise ImportError(f"Couldn't lookup '{name}'")

        if "__init__.py" in self.module_file:
            # e.g. myapp/__init__.py -[__name__]-> myapp
            namespace = self.module_name
        else:
            # e.g. myapp/models.py -[__name__]-> myapp.models
            namespace = self.module_name.rpartition(".")[0]

        # load a module from a namespace (e.g. models from myapp)
        if module:
            return import_module(module, namespace).__name__
        # load the namespace itself (e.g. myapp)
        # (otherwise it would look like import . from myapp)
        return import_module(namespace).__name__

    def build_manager(
        self, source: "AsyncStructuredNode", name: str
    ) -> AsyncRelationshipManager:
        self.lookup_node_class()
        return self.manager(source, name, self.definition)


def validate_relationship(relationship: Any, rel_props: Any) -> None:
    """
    Validate relationship manager.

    :param relationship: The relationship manager to validate
    :raises TypeError: If relationship is not an AsyncRelationshipManager
    :raises ValueError: If relationship source is invalid or relation_type is missing
    :raises RuntimeError: If relationship source element_id is None
    """
    if not isinstance(relationship, AsyncRelationshipManager):
        raise TypeError(
            f"relationship must be a AsyncRelationshipManager instance, "
            f"not {type(relationship).__name__}."
        )

    if not isinstance(relationship.source, AsyncStructuredNode):
        raise ValueError(
            f"relationship source [{repr(relationship.source)}] is not a StructuredNode"
        )

    relation_type = relationship.definition.get("relation_type")
    if not relation_type:
        raise ValueError("No relation_type is specified on provided relationship")

    if relationship.source.element_id is None:
        raise RuntimeError(
            "Could not identify the relationship source, its element id was None."
        )

    if rel_props:
        rel_model = relationship.definition.get("model")
        if not rel_model:
            raise ValueError(
                "Relationship properties require a relationship model. "
                "Define a AsyncStructuredRel model for this relationship"
            )


def deflate_relationship_properties(
    relationship: AsyncRelationshipManager,
    rel_props: dict[str, Any],
    query_params: dict[str, Any],
) -> dict[str, str]:
    """
    Deflate relationship properties and prepare them for Cypher query.

    :param relationship: The relationship manager containing the model
    :param rel_props: Dictionary of relationship properties to deflate
    :param query_params: Query parameters dict to add deflated values to
    :return: Dictionary mapping property names to parameter placeholders (e.g. {'since': '$since'})
    """
    rel_model = relationship.definition.get("model")
    assert rel_model is not None, "Relationship model is required"
    tmp = rel_model(**rel_props)

    rel_prop = {}
    for prop, val in rel_model.deflate(tmp.__properties__).items():
        if val is not None:
            rel_prop[prop] = "$" + prop
        else:
            rel_prop[prop] = None
        query_params[prop] = val

    return rel_prop


class AsyncZeroOrMore(AsyncRelationshipManager):
    """
    A relationship of zero or more nodes (the default)
    """

    description = "zero or more relationships"


class AsyncRelationshipTo(AsyncRelationshipDefinition):
    def __init__(
        self,
        cls_name: str | type,
        relation_type: str,
        cardinality: type[AsyncRelationshipManager] = AsyncZeroOrMore,
        model: type[AsyncStructuredRel] | None = None,
        exclusion_group: str | None = None,
    ) -> None:
        super().__init__(
            relation_type,
            cls_name,
            RelationshipDirection.OUTGOING,
            manager=cardinality,
            model=model,
            exclusion_group=exclusion_group,
        )


class AsyncRelationshipFrom(AsyncRelationshipDefinition):
    def __init__(
        self,
        cls_name: str | type,
        relation_type: str,
        cardinality: type[AsyncRelationshipManager] = AsyncZeroOrMore,
        model: type[AsyncStructuredRel] | None = None,
        exclusion_group: str | None = None,
    ) -> None:
        super().__init__(
            relation_type,
            cls_name,
            RelationshipDirection.INCOMING,
            manager=cardinality,
            model=model,
            exclusion_group=exclusion_group,
        )


class AsyncRelationship(AsyncRelationshipDefinition):
    def __init__(
        self,
        cls_name: str | type,
        relation_type: str,
        cardinality: type[AsyncRelationshipManager] = AsyncZeroOrMore,
        model: type[AsyncStructuredRel] | None = None,
        exclusion_group: str | None = None,
    ) -> None:
        super().__init__(
            relation_type,
            cls_name,
            RelationshipDirection.EITHER,
            manager=cardinality,
            model=model,
            exclusion_group=exclusion_group,
        )
