"""
Export neomodel node and relationship definitions as a
`Neo4j Ontology Graph Specification <https://neo4j.com/docs/ontology-graph-spec/>`_
document, in JSON or YAML.

The spec describes a graph model (node kinds, relationship types, properties,
constraints and indexes) independently of any application code. This module
introspects the neomodel classes that are currently loaded - both sync
(``StructuredNode``) and async (``AsyncStructuredNode``) - and maps them onto it:

* every concrete node class becomes a ``nodes`` entry, keyed by class name;
* every relationship definition becomes a ``relationships`` entry. A
  relationship declared on both of its ends (``RelationshipTo`` on one class
  and the matching ``RelationshipFrom`` on the other) is merged into one entry;
* ``required`` / ``unique_index`` / ``index`` / ``fulltext_index`` /
  ``vector_index`` become ``must_exist``, constraints and indexes, named the
  same way ``neomodel_install_labels`` names them;
* neomodel-only details the spec cannot express (Python class, cardinality
  class, ``exclusion_group``, ``max_length``, defaults, ...) are kept under
  ``extensions.custom.neomodel``.

Property types describe what neomodel actually stores in Neo4j, e.g. a
``DateProperty`` is stored as an ISO ``STRING`` and a ``DateTimeProperty`` as
a ``FLOAT`` epoch.

YAML output needs PyYAML: ``pip install neomodel[ontology]``.

Example::

    from neomodel.contrib.ontology import build_ontology, to_yaml

    import myapp.models  # noqa: F401 - loads the node classes
    print(to_yaml(build_ontology(model_id="my-app")))
"""

import inspect
import json
import re
import warnings
from typing import Any, Iterable

from neomodel import (
    AliasProperty,
    ArrayProperty,
    AsyncStructuredNode,
    BooleanProperty,
    DateProperty,
    DateTimeFormatProperty,
    DateTimeNeo4jFormatProperty,
    DateTimeProperty,
    FloatProperty,
    IntegerProperty,
    JSONProperty,
    RegexProperty,
    StringProperty,
    StructuredNode,
    UniqueIdProperty,
)
from neomodel._version import __version__ as neomodel_version
from neomodel.properties import Property
from neomodel.util import RelationshipDirection

SPEC_VERSION = "1.1.0"
SCHEMA_URL = f"https://neo4j.com/docs/ontology-graph-spec/{SPEC_VERSION}/schema.json"

# Key used under every ``extensions.custom`` map for neomodel-specific metadata.
CUSTOM_KEY = "neomodel"

# Length limits set by the spec.
_MAX_DESCRIPTION = 1024
_MAX_MODEL_DESCRIPTION = 65536

_KEBAB_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# Neomodel cardinality managers -> spec count fields for the declaring end.
_CARDINALITIES: dict[str, dict[str, int]] = {
    "One": {"count": 1},
    "OneOrMore": {"min_count": 1},
    "ZeroOrOne": {"max_count": 1},
    "ZeroOrMore": {},
}

__all__ = [
    "SCHEMA_URL",
    "SPEC_VERSION",
    "build_ontology",
    "discover_node_classes",
    "generate_ontology",
    "to_json",
    "to_yaml",
]


# --------------------------------------------------------------------------- #
# Class discovery
# --------------------------------------------------------------------------- #


def _is_concrete(cls: type) -> bool:
    # NodeMeta sets __label__ on concrete classes only; abstract ones
    # (``__abstract_node__ = True``) inherit it at most.
    return "__label__" in vars(cls)


def discover_node_classes() -> list[type]:
    """
    Return every concrete node class currently defined, sync and async, in
    definition order (depth-first over the class hierarchy).
    """
    seen: set[type] = set()
    result: list[type] = []

    def walk(cls: type) -> None:
        subclasses: list[type] = cls.__subclasses__()
        for sub in subclasses:
            if sub in seen:
                continue
            seen.add(sub)
            if _is_concrete(sub):
                result.append(sub)
            walk(sub)

    walk(StructuredNode)
    walk(AsyncStructuredNode)
    return result


# --------------------------------------------------------------------------- #
# Properties
# --------------------------------------------------------------------------- #


def _neo4j_type(prop: Property) -> str:
    """Map a neomodel property to the Neo4j type it is stored as."""
    # Imported lazily: the spatial module pulls in shapely.
    try:
        from neomodel.contrib.spatial_properties import PointProperty
    except ImportError:  # pragma: no cover - shapely not installed
        PointProperty = None  # type: ignore[assignment,misc]

    if isinstance(prop, ArrayProperty):
        if prop.base_property is None:
            return "LIST<ANY>"
        inner = _neo4j_type(prop.base_property)
        return "LIST<ANY>" if inner.startswith("LIST<") else f"LIST<{inner}>"
    if isinstance(prop, (StringProperty, RegexProperty, UniqueIdProperty)):
        return "STRING"
    if isinstance(prop, IntegerProperty):
        return "INTEGER"
    if isinstance(prop, FloatProperty):
        return "FLOAT"
    if isinstance(prop, BooleanProperty):
        return "BOOLEAN"
    if isinstance(prop, (DateProperty, DateTimeFormatProperty, JSONProperty)):
        # Deflated to ISO / custom-format / JSON strings.
        return "STRING"
    if isinstance(prop, DateTimeProperty):
        # Deflated to a float unix epoch.
        return "FLOAT"
    if isinstance(prop, DateTimeNeo4jFormatProperty):
        # Native temporal: ZONED or LOCAL DATETIME depending on the value's tzinfo.
        return "ANY"
    if PointProperty is not None and isinstance(prop, PointProperty):
        return "POINT"
    return "ANY"


def _json_safe(value: Any) -> Any:
    """Return ``value`` if it serialises to JSON as-is, else ``None``."""
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return None
    return value


def _description(text: str | None, limit: int = _MAX_DESCRIPTION) -> str | None:
    if not text:
        return None
    text = inspect.cleandoc(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _class_description(cls: type) -> str | None:
    # A class's __doc__ is not inherited, so this is the class's own docstring.
    return _description(cls.__dict__.get("__doc__"))


def _property_custom(prop: Property) -> dict[str, Any]:
    custom: dict[str, Any] = {"property_class": type(prop).__name__}
    if isinstance(prop, ArrayProperty) and prop.base_property is not None:
        custom["base_property_class"] = type(prop.base_property).__name__
    if isinstance(prop, StringProperty):
        if prop.max_length is not None:
            custom["max_length"] = prop.max_length
        if prop.choices is not None:
            custom["choices"] = {str(k): str(v) for k, v in prop.choices.items()}
    if isinstance(prop, DateTimeFormatProperty):
        custom["format"] = prop.format
    crs = getattr(prop, "_crs", None)
    if crs:
        custom["crs"] = crs
    if prop.has_default and not isinstance(prop, UniqueIdProperty):
        if callable(prop.default):
            custom["default"] = {"callable": getattr(prop.default, "__name__", "?")}
        else:
            default = _json_safe(prop.default)
            if default is not None:
                custom["default"] = default
    if prop.label:
        custom["label"] = prop.label
    return custom


def _build_property(
    prop: Property, attr_name: str, aliases: list[str], include_custom: bool
) -> dict[str, Any]:
    out: dict[str, Any] = {"type": _neo4j_type(prop)}
    db_name = prop.get_db_property_name(attr_name)
    if db_name != attr_name:
        out["name"] = db_name
    if prop.required:
        out["must_exist"] = True
    description = _description(prop.help_text)
    if description:
        out["description"] = description
    if aliases:
        out["aliases"] = aliases
    if isinstance(prop, RegexProperty):
        out["pattern"] = prop.expression
    elif isinstance(prop, StringProperty) and prop.choices is not None:
        out["one_of"] = [str(choice) for choice in prop.choices]
    if include_custom:
        out["extensions"] = {"custom": {CUSTOM_KEY: _property_custom(prop)}}
    return out


def _build_properties(
    owner: type, include_custom: bool
) -> tuple[dict[str, dict], dict[str, Property]]:
    """Return (spec properties keyed by attribute name, the raw Property objects)."""
    raw: dict[str, Property] = owner.defined_properties(  # type: ignore[attr-defined]
        aliases=False, rels=False
    )
    aliases: dict[str, list[str]] = {}
    for alias_name, alias in owner.defined_properties(  # type: ignore[attr-defined]
        properties=False, rels=False
    ).items():
        if isinstance(alias, AliasProperty):
            aliases.setdefault(alias.aliased_to(), []).append(alias_name)
    spec = {
        name: _build_property(prop, name, aliases.get(name, []), include_custom)
        for name, prop in raw.items()
    }
    return spec, raw


def _schema_objects(
    raw: dict[str, Property], scope: str, labels: list[str] | None
) -> tuple[dict[str, dict], dict[str, dict]]:
    """
    Build the constraints and indexes neomodel installs for ``raw`` properties.

    ``scope`` is the node label or relationship type the names are built from,
    matching ``neomodel_install_labels``. ``labels`` is set for node indexes.
    """
    constraints: dict[str, dict] = {}
    indexes: dict[str, dict] = {}
    for attr_name, prop in raw.items():
        db_name = prop.get_db_property_name(attr_name)

        def index(kind: str, prefix: str, options: dict | None) -> None:
            name = f"{prefix}_{scope}_{db_name}"
            entry: dict[str, Any] = {"type": kind}
            if labels is not None:
                entry["labels"] = list(labels)
            entry["properties"] = [attr_name]
            entry["options"] = options
            entry["name"] = name
            indexes[name] = entry

        if prop.index:
            index("RANGE", "index", None)
        elif prop.unique_index:
            name = f"constraint_unique_{scope}_{db_name}"
            constraints[name] = {
                "type": "UNIQUE",
                "properties": [attr_name],
                "name": name,
            }
        if prop.fulltext_index:
            index(
                "FULLTEXT",
                "fulltext_index",
                {
                    "type": "FULLTEXT",
                    "fulltext.analyzer": prop.fulltext_index.analyzer,
                    "fulltext.eventually_consistent": bool(
                        prop.fulltext_index.eventually_consistent
                    ),
                },
            )
        if prop.vector_index:
            index(
                "VECTOR",
                "vector_index",
                {
                    "type": "VECTOR",
                    "vector.dimensions": prop.vector_index.dimensions,
                    "vector.similarity_function": prop.vector_index.similarity_function,
                },
            )
    return constraints, indexes


# --------------------------------------------------------------------------- #
# Nodes
# --------------------------------------------------------------------------- #


def _node_ids(classes: list[type]) -> dict[type, str]:
    """Key nodes by class name, qualifying with the module on clashes."""
    counts: dict[str, int] = {}
    for cls in classes:
        counts[cls.__name__] = counts.get(cls.__name__, 0) + 1
    return {
        cls: (
            cls.__name__
            if counts[cls.__name__] == 1
            else f"{cls.__module__}.{cls.__name__}"
        )
        for cls in classes
    }


def _build_node(cls: Any, include_custom: bool) -> dict[str, Any]:
    label = cls.__label__
    implied = [lbl for lbl in cls.inherited_labels() if lbl != label]
    optional = list(dict.fromkeys(cls.inherited_optional_labels()))

    node: dict[str, Any] = {}
    if implied or optional:
        labels: dict[str, Any] = {"identifier": label}
        if implied:
            labels["implied"] = list(dict.fromkeys(implied))
        if optional:
            labels["optional"] = optional
        node["labels"] = labels
    else:
        node["label"] = label

    description = _class_description(cls)
    if description:
        node["description"] = description

    properties, raw = _build_properties(cls, include_custom)
    if properties:
        node["properties"] = properties

    constraints, indexes = _schema_objects(raw, label, [label])
    if constraints:
        node["constraints"] = constraints

    extensions: dict[str, Any] = {}
    if indexes:
        extensions["indexes"] = indexes
    if include_custom:
        extensions["custom"] = {
            CUSTOM_KEY: {
                "class": f"{cls.__module__}.{cls.__qualname__}",
                "async": issubclass(cls, AsyncStructuredNode),
            }
        }
    if extensions:
        node["extensions"] = extensions
    return node


# --------------------------------------------------------------------------- #
# Relationships
# --------------------------------------------------------------------------- #


def _cardinality_name(manager: type) -> str | None:
    for klass in manager.__mro__:
        name = klass.__name__.removeprefix("Async")
        if name in _CARDINALITIES:
            return name
    return None


def _declaring_class(cls: type, attr: str) -> type:
    for klass in cls.__mro__:
        if attr in vars(klass):
            return klass
    return cls


def _inherited_from_exported(cls: type, attr: str, node_ids: dict[type, str]) -> bool:
    """
    Whether ``cls`` gets ``attr`` through another exported node class. The
    declaring class itself may not be exported (abstract node or plain mixin).
    """
    declaring = _declaring_class(cls, attr)
    return declaring is not cls and any(
        parent in node_ids and issubclass(parent, declaring)
        for parent in cls.__mro__[1:]
    )


def _end(target: type | None, node_ids: dict[type, str], label: str) -> dict[str, Any]:
    if target is not None and target in node_ids:
        return {"node": node_ids[target]}
    return {"label": label}


def _merge_counts(end: dict[str, Any], counts: dict[str, int], where: str) -> None:
    for key, value in counts.items():
        if key in end and end[key] != value:
            warnings.warn(
                f"Conflicting cardinality for {where}: {key}={end[key]} vs {value}; "
                "keeping the first one.",
                UserWarning,
                stacklevel=4,
            )
            continue
        end[key] = value
    # The spec forbids count alongside min_count / max_count.
    if "count" in end and ("min_count" in end or "max_count" in end):
        end.pop("min_count", None)
        end.pop("max_count", None)


def _build_relationships(
    classes: list[type], node_ids: dict[type, str], include_custom: bool
) -> dict[str, dict]:
    relationships: dict[str, dict] = {}
    by_key: dict[tuple, str] = {}
    # Relationship constraints/indexes are scoped to the type, so emit each once.
    emitted_schema_names: set[str] = set()
    with_model: set[str] = set()

    for cls in classes:
        rel_defs = cls.defined_properties(  # type: ignore[attr-defined]
            aliases=False, properties=False
        )
        for attr, rel_def in rel_defs.items():
            if _inherited_from_exported(cls, attr, node_ids):
                # The parent's entry already covers this class, which carries
                # the parent's label too.
                continue

            rel_def.lookup_node_class()
            target = rel_def.definition["node_class"]
            rel_type = rel_def.definition["relation_type"]
            direction = rel_def.definition["direction"]
            model = rel_def.definition["model"]
            cardinality = _cardinality_name(rel_def.manager)
            target_label = getattr(target, "__label__", target.__name__)

            source_end = {"node": node_ids[cls]}
            target_end = _end(target, node_ids, target_label)
            if direction == RelationshipDirection.INCOMING:
                from_end, to_end, source_is_from = target_end, source_end, False
            else:
                from_end, to_end, source_is_from = source_end, target_end, True
            if direction == RelationshipDirection.EITHER:
                warnings.warn(
                    f"{cls.__name__}.{attr} is an undirected Relationship; the "
                    "ontology spec only has directed relationships, so it is "
                    f"exported as {cls.__name__} -> {target.__name__} and flagged "
                    f"with extensions.custom.{CUSTOM_KEY}.direction = EITHER.",
                    UserWarning,
                    stacklevel=3,
                )

            from_key = tuple(sorted(from_end.items()))
            to_key = tuple(sorted(to_end.items()))
            undirected = direction == RelationshipDirection.EITHER
            if undirected:
                key: tuple = (rel_type, "EITHER", frozenset([from_key, to_key]))
            else:
                key = (rel_type, from_key, to_key)

            declaration = {
                "class": node_ids[cls],
                "attribute": attr,
                "direction": {
                    RelationshipDirection.OUTGOING: "OUTGOING",
                    RelationshipDirection.INCOMING: "INCOMING",
                    RelationshipDirection.EITHER: "EITHER",
                }[direction],
                "cardinality": cardinality,
            }
            if rel_def.definition.get("exclusion_group"):
                declaration["exclusion_group"] = rel_def.definition["exclusion_group"]

            if key in by_key:
                entry = relationships[by_key[key]]
            else:
                rel_id = f"{_end_id(from_end)}-{rel_type}-{_end_id(to_end)}"
                base_id, n = rel_id, 2
                while rel_id in relationships:
                    rel_id, n = f"{base_id}-{n}", n + 1
                entry = {"type": rel_type, "from": dict(from_end), "to": dict(to_end)}
                relationships[rel_id] = entry
                by_key[key] = rel_id
                if include_custom:
                    custom: dict[str, Any] = {"declarations": []}
                    if undirected:
                        custom["direction"] = "EITHER"
                    entry.setdefault("extensions", {})["custom"] = {CUSTOM_KEY: custom}

            rel_id = by_key[key]
            if include_custom:
                custom = entry["extensions"]["custom"][CUSTOM_KEY]
                custom["declarations"].append(declaration)
            if model is not None and rel_id not in with_model:
                # The first declaration carrying a model defines the properties.
                with_model.add(rel_id)
                if include_custom:
                    custom["model"] = f"{model.__module__}.{model.__qualname__}"
                _attach_model(
                    entry, model, rel_type, emitted_schema_names, include_custom
                )

            # Cardinality constrains the number of relationships per node at the
            # declaring class's end.
            counts = _CARDINALITIES.get(cardinality or "", {})
            if counts:
                end = entry["from"] if source_is_from else entry["to"]
                _merge_counts(end, counts, f"{cls.__name__}.{attr}")

    return relationships


def _end_id(end: dict[str, Any]) -> str:
    return end.get("node") or end["label"]


def _attach_model(
    entry: dict[str, Any],
    model: type | None,
    rel_type: str,
    emitted_schema_names: set[str],
    include_custom: bool,
) -> None:
    if model is None:
        return
    properties, raw = _build_properties(model, include_custom)
    if properties:
        entry["properties"] = properties
    description = _class_description(model)
    if description:
        entry["description"] = description
    constraints, indexes = _schema_objects(raw, rel_type, None)
    constraints = {
        k: v for k, v in constraints.items() if k not in emitted_schema_names
    }
    indexes = {k: v for k, v in indexes.items() if k not in emitted_schema_names}
    emitted_schema_names.update(constraints, indexes)
    if constraints:
        entry["constraints"] = constraints
    if indexes:
        entry.setdefault("extensions", {})["indexes"] = indexes


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def build_ontology(
    classes: Iterable[type] | None = None,
    *,
    model_id: str = "neomodel-model",
    name: str | None = None,
    description: str | None = None,
    version: str = "1.0.0",
    include_custom: bool = True,
) -> dict[str, Any]:
    """
    Build an Ontology Graph Specification document from neomodel classes.

    :param classes: node classes to export. Defaults to every concrete node
        class currently loaded (see :func:`discover_node_classes`). Abstract
        classes are ignored.
    :param model_id: the document ``id``, in kebab-case.
    :param name: optional human-readable model name.
    :param description: optional model description.
    :param version: the model's own revision (not the spec version).
    :param include_custom: keep neomodel-specific metadata under
        ``extensions.custom.neomodel``.
    :return: the document as a plain ``dict``, ready for :func:`to_json` /
        :func:`to_yaml`.
    """
    if not _KEBAB_RE.match(model_id):
        raise ValueError(f"model_id must be kebab-case, got {model_id!r}")

    node_classes = [
        cls
        for cls in (discover_node_classes() if classes is None else classes)
        if _is_concrete(cls)
    ]
    node_ids = _node_ids(node_classes)

    doc: dict[str, Any] = {
        "schema": SCHEMA_URL,
        "version": version,
        "id": model_id,
    }
    if name:
        doc["name"] = name
    model_description = _description(description, _MAX_MODEL_DESCRIPTION)
    if model_description:
        doc["description"] = model_description
    doc["nodes"] = {
        node_ids[cls]: _build_node(cls, include_custom) for cls in node_classes
    }
    relationships = _build_relationships(node_classes, node_ids, include_custom)
    if relationships:
        doc["relationships"] = relationships
    if include_custom:
        doc["extensions"] = {
            "custom": {CUSTOM_KEY: {"generator": f"neomodel {neomodel_version}"}}
        }
    return doc


def to_json(ontology: dict[str, Any], indent: int | None = 2) -> str:
    """Serialise an ontology document to JSON."""
    return json.dumps(ontology, indent=indent, ensure_ascii=False) + "\n"


def to_yaml(ontology: dict[str, Any]) -> str:
    """Serialise an ontology document to YAML. Requires PyYAML."""
    try:
        import yaml
    except ImportError as exc:
        raise ImportError(
            "YAML output requires PyYAML. Install it with: pip install neomodel[ontology]"
        ) from exc
    return yaml.safe_dump(
        ontology, sort_keys=False, allow_unicode=True, default_flow_style=False
    )


def generate_ontology(
    classes: Iterable[type] | None = None, fmt: str = "json", **kwargs: Any
) -> str:
    """
    Build the ontology and serialise it in one go.

    :param fmt: ``"json"`` or ``"yaml"``.
    :param kwargs: passed to :func:`build_ontology`.
    """
    ontology = build_ontology(classes, **kwargs)
    fmt = fmt.lower()
    if fmt == "json":
        return to_json(ontology)
    if fmt in ("yaml", "yml"):
        return to_yaml(ontology)
    raise ValueError(f"Unsupported format {fmt!r}; expected 'json' or 'yaml'.")
