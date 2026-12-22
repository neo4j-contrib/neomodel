"""
Describe neomodel class definitions as diagram data: objects, links and groups.

The result is a plain ``dict`` that a renderer can draw without knowing anything
about neomodel. :func:`to_html` is one such renderer. Unlike :mod:`neomodel.contrib.ontology`, it keeps the Python
class hierarchy and abstract classes, and it can simplify a large model with
drawing rules read from a TOML file:

* *merge* rules show several classes as one object, such as ``ProductRoot`` and
  ``ProductValue`` as ``Product``;
* *groups* sort objects into named, optionally nested, areas;
* *hubs* are objects linked to so many others that a renderer should fold their
  links.

Both sync and async classes are supported, and no database connection is needed::

    from neomodel.contrib.diagram import build_diagram, load_config

    diagram = build_diagram(config=load_config("diagram.toml"))
"""

from __future__ import annotations

import fnmatch
import html
import inspect
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from neomodel.async_.node import AsyncStructuredNode
from neomodel.contrib.ontology import (
    _cardinality_name,
    _inherited_from_exported,
    _node_ids,
)
from neomodel.properties import ArrayProperty, Property
from neomodel.sync_.node import StructuredNode
from neomodel.util import RelationshipDirection

FORMAT_VERSION = 1

__all__ = [
    "FORMAT_VERSION",
    "build_diagram",
    "discover_classes",
    "draft_config",
    "load_config",
    "to_html",
    "to_json",
]

_MULTIPLICITIES = {
    "ZeroOrMore": "0..*",
    "ZeroOrOne": "0..1",
    "One": "1",
    "OneOrMore": "1..*",
}

# Allowed keys, and the type of each value, per kind of table in the TOML file.
_CONFIG_KEYS: dict[str, dict[str, type[Any]]] = {
    "diagram": {"title": str, "note": str, "hide": list, "plain_models": list},
    "merge": {
        "match": list,
        "classes": list,
        "name": str,
        "only": list,
        "min": int,
        "hide": list,
        "version": list,
    },
    "groups": {"classes": list, "modules": list},
    "hubs": {"classes": list},
}

# Fewest neighbours for an object to be suggested as a hub.
_HUB_MIN_NEIGHBOURS = 12

# The part of a merge pattern that stands for the object name.
_NAME = "{name}"


# --------------------------------------------------------------------------- #
# Reading the classes
# --------------------------------------------------------------------------- #


def discover_classes() -> list[type]:
    """
    Return every user-defined node class currently loaded, sync and async,
    abstract classes included. Classes shipped with neomodel are left out.
    """
    seen: dict[type, None] = {}

    def walk(cls: type) -> None:
        subclasses: list[type] = cls.__subclasses__()
        for sub in subclasses:
            if sub not in seen:
                seen[sub] = None
                walk(sub)

    walk(StructuredNode)
    walk(AsyncStructuredNode)
    return [cls for cls in seen if not cls.__module__.startswith("neomodel.")]


def _property_type(prop: Property) -> str:
    """The type as declared in the model, not the one Neo4j stores."""
    if isinstance(prop, ArrayProperty) and prop.base_property is not None:
        return f"list<{_property_type(prop.base_property)}>"
    name = type(prop).__name__.removesuffix("Property")
    return {"Array": "list", "UniqueId": "uid", "DateTimeNeo4jFormat": "datetime"}.get(
        name, name.lower()
    )


def _describe_property(prop: Property) -> dict[str, Any]:
    out: dict[str, Any] = {"type": _property_type(prop)}
    if prop.required:
        out["required"] = True
    if prop.unique_index:
        out["unique"] = True
    if prop.index:
        out["index"] = True
    if prop.fulltext_index:
        out["fulltext_index"] = True
    if prop.vector_index:
        out["vector_index"] = True
    return out


def _parents(cls: type, ids: Mapping[type, str]) -> list[str]:
    """The nearest known ancestors, looking through classes that are not known."""
    out: dict[str, None] = {}
    for base in cls.__bases__:
        if base in ids:
            out[ids[base]] = None
        else:
            out.update(dict.fromkeys(_parents(base, ids)))
    return list(out)


def _describe_class(cls: Any, ids: dict[type, str]) -> dict[str, Any]:
    properties = cls.defined_properties(aliases=False, rels=False)
    own = {
        name: _describe_property(prop)
        for name, prop in properties.items()
        if not _inherited_from_exported(cls, name, ids)
    }
    abstract = "__label__" not in vars(cls)
    out: dict[str, Any] = {
        "name": cls.__name__,
        "module": cls.__module__,
        "abstract": abstract,
        # From the most general label to the class's own.
        "labels": [] if abstract else list(cls.inherited_labels())[::-1],
        "optional_labels": sorted(set(cls.inherited_optional_labels())),
        "bases": _parents(cls, ids),
        "properties": own,
        "inherited_properties": len(properties) - len(own),
    }
    doc = vars(cls).get("__doc__")
    if doc:
        out["description"] = inspect.cleandoc(doc)
    return out


def _read_relationships(
    classes: list[type], ids: dict[type, str], warnings: list[str]
) -> tuple[list[dict[str, Any]], dict[type, None], int, int]:
    """
    Return one entry per distinct relationship, with both ends' declarations
    joined, then the relationship models, and the declared and inherited counts.
    """
    found: dict[tuple, dict[str, Any]] = {}
    models: dict[type, None] = {}
    declared = inherited = 0

    for cls in classes:
        rel_defs = cls.defined_properties(  # type: ignore[attr-defined]
            aliases=False, properties=False
        )
        for attr, rel_def in rel_defs.items():
            declared += 1
            if _inherited_from_exported(cls, attr, ids):
                inherited += 1
                continue
            where = f"{ids[cls]}.{attr}"
            target = _target(rel_def, ids, where, warnings)
            if target is None:
                continue
            entry, this_is_start = _entry(found, rel_def, ids[cls], ids[target])
            _join_count(entry, rel_def, this_is_start, where, warnings)
            model = rel_def.definition["model"]
            if model is not None:
                models[model] = None
                _join_model(entry, model, where, warnings)
            group = rel_def.definition.get("exclusion_group")
            if group:
                entry["exclusion_group"] = {"class": ids[cls], "name": group}
    return list(found.values()), models, declared, inherited


def _target(
    rel_def: Any, ids: dict[type, str], where: str, warnings: list[str]
) -> type | None:
    """The class at the other end, if it is in the diagram."""
    try:
        rel_def.lookup_node_class()
    except (AttributeError, ImportError, KeyError, ValueError) as exc:
        warnings.append(f"{where}: target class not found ({exc})")
        return None
    target = rel_def.definition["node_class"]
    if target not in ids:
        warnings.append(f"{where}: {target.__name__} is not in the diagram")
        return None
    return target


def _entry(
    found: dict[tuple, dict[str, Any]], rel_def: Any, here: str, there: str
) -> tuple[dict[str, Any], bool]:
    """
    The entry for this relationship, shared by the declarations of both ends,
    and whether the declaring class is its start.
    """
    direction = rel_def.definition["direction"]
    rel_type = rel_def.definition["relation_type"]
    undirected = direction == RelationshipDirection.EITHER
    start, end = here, there
    # An undirected relationship may already be declared from the other side.
    if direction == RelationshipDirection.INCOMING or (
        undirected and (end, rel_type, start, True) in found
    ):
        start, end = end, start
    entry = found.setdefault(
        (start, rel_type, end, undirected),
        {
            "type": rel_type,
            "from": start,
            "to": end,
            "from_count": None,
            "to_count": None,
            "directed": not undirected,
        },
    )
    return entry, direction != RelationshipDirection.INCOMING and start == here


def _join_count(
    entry: dict[str, Any],
    rel_def: Any,
    this_is_start: bool,
    where: str,
    warnings: list[str],
) -> None:
    """A cardinality limits the nodes at the other end."""
    far = "to_count" if this_is_start else "from_count"
    count = _MULTIPLICITIES.get(_cardinality_name(rel_def.manager) or "")
    if entry[far] is None:
        entry[far] = count
    elif count not in (None, entry[far]):
        warnings.append(
            f"{where}: cardinality {count} conflicts with {entry[far]}, "
            "declared elsewhere for the same relationship"
        )


def _join_model(
    entry: dict[str, Any], model: type, where: str, warnings: list[str]
) -> None:
    """Both ends may name a model: keep the more specific one."""
    current = entry.setdefault("model", model)
    if issubclass(model, current):
        entry["model"] = model
    elif not issubclass(current, model):
        warnings.append(
            f"{where}: model {model.__name__} conflicts with "
            f"{current.__name__}, declared elsewhere for the same "
            "relationship"
        )


def _read(classes: Iterable[type] | None) -> dict[str, Any]:
    node_classes = list(
        dict.fromkeys(discover_classes() if classes is None else classes)
    )
    ids = _node_ids(node_classes)
    warnings: list[str] = []
    relationships, models, declared, inherited = _read_relationships(
        node_classes, ids, warnings
    )
    model_ids = _node_ids(list(models))
    for rel in relationships:
        if "model" in rel:
            rel["model"] = model_ids[rel["model"]]
    return {
        "classes": {ids[cls]: _describe_class(cls, ids) for cls in node_classes},
        "relationships": relationships,
        "relationship_models": {
            model_ids[model]: {
                name: _describe_property(prop)
                for name, prop in model.defined_properties(  # type: ignore[attr-defined]
                    aliases=False, rels=False
                ).items()
            }
            for model in models
        },
        "declared": declared,
        "inherited": inherited,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


def load_config(path: str | Path) -> dict[str, Any]:
    """
    Read drawing rules from a TOML file.

    :raises ValueError: if the file is not valid TOML, or has unknown tables or
        keys.
    """
    if sys.version_info >= (3, 11):
        import tomllib
    else:  # pragma: no cover - depends on the Python version
        try:
            import tomli as tomllib
        except ImportError as exc:
            raise ImportError(
                "Reading a diagram configuration on Python 3.10 requires tomli. "
                "Install it with: pip install neomodel[diagram]"
            ) from exc
    # TOMLDecodeError is a ValueError.
    config = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    _check_config(config)
    return config


def _check_table(where: str, table: Any, allowed: dict[str, type[Any]]) -> None:
    if not isinstance(table, Mapping):
        raise ValueError(f"[{where}] must be a table")
    for key, value in table.items():
        if key not in allowed:
            raise ValueError(
                f"Unknown key {key!r} in [{where}]; expected one of "
                + ", ".join(allowed)
            )
        kind = allowed[key]
        if not isinstance(value, kind) or isinstance(value, bool):
            raise ValueError(f"{key!r} in [{where}] must be of type {kind.__name__}")
        if kind is list and not all(isinstance(item, str) for item in value):
            raise ValueError(f"{key!r} in [{where}] must be a list of strings")


def _check_config(config: Mapping[str, Any]) -> None:
    for name, table in config.items():
        if name not in _CONFIG_KEYS:
            raise ValueError(
                f"Unknown table [{name}]; expected one of " + ", ".join(_CONFIG_KEYS)
            )
        if name not in ("merge", "groups"):
            _check_table(name, table, _CONFIG_KEYS[name])
            continue
        if not isinstance(table, Mapping):
            raise ValueError(f"[{name}] must be a table")
        for sub, rule in table.items():
            _check_table(f"{name}.{sub}", rule, _CONFIG_KEYS[name])
    for name, rule in config.get("merge", {}).items():
        if ("match" in rule) == ("classes" in rule):
            raise ValueError(f"[merge.{name}] needs either 'match' or 'classes'")
        if any(_NAME not in pattern for pattern in rule.get("match", [])):
            raise ValueError(f"Every 'match' in [merge.{name}] must contain {{name}}")


# --------------------------------------------------------------------------- #
# Applying the rules
# --------------------------------------------------------------------------- #


def _any_match(value: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatchcase(value, pattern) for pattern in patterns)


def _captured_name(pattern: str, value: str) -> str | None:
    before, after = pattern.split(_NAME, 1)
    match = re.fullmatch(
        re.escape(before)
        + "(?P<name>.+)"
        + re.escape(after).replace(re.escape(_NAME), "(?P=name)"),
        value,
    )
    return match["name"] if match else None


def _candidates(
    rule_name: str, rule: Mapping[str, Any], names: Iterable[str]
) -> list[tuple[str, list[str]]]:
    """The (object name, wanted class names) pairs a merge rule asks for."""
    if "classes" in rule:
        return [(rule.get("name", rule_name), rule["classes"])]
    captured: dict[str, None] = {}
    for class_name in names:
        for pattern in rule["match"]:
            got = _captured_name(pattern, class_name)
            if got and _any_match(got, rule.get("only", ["*"])):
                captured[got] = None
    return [
        (
            rule.get("name", _NAME).replace(_NAME, got),
            [pattern.replace(_NAME, got) for pattern in rule["match"]],
        )
        for got in captured
    ]


class _Merger:
    """Turns classes into objects. The first rule that takes a class wins."""

    def __init__(self, classes: dict[str, Any], warnings: list[str]) -> None:
        self.classes = classes
        self.warnings = warnings
        self.by_name: dict[str, list[str]] = defaultdict(list)
        for class_id, described in classes.items():
            self.by_name[described["name"]].append(class_id)
        self.owner: dict[str, str] = {}
        self.objects: dict[str, dict[str, Any]] = {}

    def run(self, rules: Mapping[str, Any]) -> None:
        for rule_name, rule in rules.items():
            used = False
            for name, wanted in _candidates(rule_name, rule, self.by_name):
                members = self._members(wanted)
                if len(members) >= max(2, rule.get("min", len(wanted))):
                    self._add(name, members, rule)
                    used = True
            if not used:
                self.warnings.append(f"merge rule {rule_name!r} matches nothing")
        for class_id in self.classes:
            if class_id not in self.owner:
                self._add(class_id, [class_id], {})

    def _members(self, wanted: list[str]) -> list[str]:
        members = []
        for name in wanted:
            # A class name shared by two modules is ambiguous; its id is not.
            found = [name] if name in self.classes else self.by_name.get(name, [])
            if len(found) == 1 and found[0] not in self.owner:
                members.append(found[0])
        # Abstract classes merge with each other, never with concrete ones.
        if not all(self.classes[m]["abstract"] for m in members):
            members = [m for m in members if not self.classes[m]["abstract"]]
        return list(dict.fromkeys(members))

    def _add(self, name: str, members: list[str], rule: Mapping[str, Any]) -> None:
        def taken(candidate: str) -> bool:
            return candidate in self.objects or (
                candidate in self.classes and candidate not in members
            )

        if taken(name):
            new, n = f"{name} (merged)", 2
            while taken(new):
                new, n = f"{name} (merged {n})", n + 1
            self.warnings.append(f"merged name {name!r} is taken; using {new!r}")
            name = new
        self.owner.update(dict.fromkeys(members, name))
        self.objects[name] = {
            "classes": members,
            "abstract": self.classes[members[0]]["abstract"],
            "hide": rule.get("hide", []),
            "version": rule.get("version", []),
        }


def _module_titles(modules: Iterable[str]) -> dict[str, str]:
    """Short, distinct names: what is left without the shared start and end."""
    parts = {module: module.split(".") for module in dict.fromkeys(modules)}
    rest = {module: list(p) for module, p in parts.items()}
    if len(rest) > 1:
        while len({p[0] if p else None for p in rest.values()}) == 1 and all(
            len(p) > 1 for p in rest.values()
        ):
            rest = {module: p[1:] for module, p in rest.items()}
        while len({p[-1] for p in rest.values()}) == 1 and all(
            len(p) > 1 for p in rest.values()
        ):
            rest = {module: p[:-1] for module, p in rest.items()}
        return {module: ".".join(p) for module, p in rest.items()}
    return {module: p[-1] for module, p in parts.items()}


def _find_group(
    class_id: str, described: Mapping[str, Any], groups: Mapping[str, Any]
) -> str | None:
    # A group that names the class wins over one that only names its module.
    for group, rule in groups.items():
        patterns = rule.get("classes", [])
        if class_id in patterns or _any_match(described["name"], patterns):
            return group
    for group, rule in groups.items():
        if _any_match(described["module"], rule.get("modules", [])):
            return group
    return None


def _assign_groups(
    objects: dict[str, Any],
    classes: dict[str, Any],
    groups: Mapping[str, Any],
    warnings: list[str],
) -> None:
    titles = _module_titles(c["module"] for c in classes.values())
    # Keep the leftovers in one place when groups are nested.
    prefix = "Other/" if any("/" in group for group in groups) else ""
    leftover = []
    for name, obj in objects.items():
        found = [_find_group(c, classes[c], groups) for c in obj["classes"]]
        placed = list(dict.fromkeys(group for group in found if group))
        if len(placed) > 1:
            warnings.append(
                f"{name}: its classes are in {', '.join(placed)}; using {placed[0]!r}"
            )
        if placed:
            obj["group"] = placed[0]
        else:
            obj["group"] = prefix + titles[classes[obj["classes"][0]]["module"]]
            if groups and not obj["abstract"]:
                leftover.append(name)
    if leftover:
        warnings.append(
            "in no group, placed by module instead: " + ", ".join(sorted(leftover))
        )
    used = {obj["group"] for obj in objects.values()}
    warnings.extend(f"group {g!r} is empty" for g in groups if g not in used)


def _build_links(
    relationships: list[dict[str, Any]],
    merger: _Merger,
    options: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], int]:
    """Lift relationships to objects; return the links and how many are hidden."""
    hide = options.get("hide", [])
    plain = options.get("plain_models", [])
    links: dict[tuple[str, str], list[dict[str, Any]]] = {}
    hidden = 0

    for rel in relationships:
        start, end = merger.owner[rel["from"]], merger.owner[rel["to"]]
        if _any_match(rel["type"], hide):
            hidden += 1
            continue
        rel = dict(rel)
        if "model" in rel and _any_match(rel["model"], plain):
            del rel["model"]
        obj = merger.objects[start]
        if (
            start == end
            and rel["from"] != rel["to"]
            and _any_match(rel["type"], obj["hide"])
        ):
            obj.setdefault("internal", []).append(rel)
            hidden += 1
            continue
        for side, owner in (("from", start), ("to", end)):
            name = merger.classes[rel[side]]["name"]
            if _any_match(name, merger.objects[owner]["version"]):
                rel[f"{side}_version"] = True
        links.setdefault((start, end), []).append(rel)
    return [
        {"from": start, "to": end, "relationships": rels}
        for (start, end), rels in links.items()
    ], hidden


def _place_abstract(
    objects: dict[str, Any], links: list[dict[str, Any]]
) -> dict[str, Any]:
    """
    Move an abstract object next to its subclasses when they share one group.

    If they do not, and it declares no relationship, it is a base for unrelated
    things: it is left out of the objects and listed under ``shared_bases``.
    """
    children: dict[str, list[str]] = defaultdict(list)
    for name, obj in objects.items():
        for parent in obj["extends"]:
            children[parent].append(name)

    linked = {link[side] for link in links for side in ("from", "to")}
    dropped = set()
    for name, obj in objects.items():
        if obj["abstract"]:
            groups = _concrete_groups(name, objects, children)
            if len(groups) == 1:
                obj["group"] = groups.pop()
            elif name not in linked:
                dropped.add(name)
    for obj in objects.values():
        obj["shared_bases"] = [p for p in obj["extends"] if p in dropped]
        obj["extends"] = [p for p in obj["extends"] if p not in dropped]
    return {name: obj for name, obj in objects.items() if name not in dropped}


def _concrete_groups(
    name: str, objects: Mapping[str, Any], children: Mapping[str, list[str]]
) -> set[str]:
    """The groups of the concrete objects that extend this one, at any depth."""
    groups: set[str] = set()
    todo, seen = [name], {name}
    while todo:
        current = todo.pop()
        if not objects[current]["abstract"]:
            groups.add(objects[current]["group"])
        for child in children[current]:
            if child not in seen:
                seen.add(child)
                todo.append(child)
    return groups


def _suggest_hubs(objects: Mapping[str, Any], links: list[dict[str, Any]]) -> list[str]:
    near: dict[str, set[str]] = defaultdict(set)
    for link in links:
        if link["from"] != link["to"]:
            near[link["from"]].add(link["to"])
            near[link["to"]].add(link["from"])
    limit = max(_HUB_MIN_NEIGHBOURS, len(objects) // 12)
    ranked = sorted(near, key=lambda name: (-len(near[name]), name))
    return [name for name in ranked if len(near[name]) >= limit]


def _group_order(objects: Mapping[str, Any], configured: Iterable[str]) -> list[str]:
    """Configured order first, with the groups of one top-level group together."""
    used = {obj["group"] for obj in objects.values()}
    ordered = [group for group in configured if group in used]
    ordered += sorted(used.difference(ordered))
    tops = list(dict.fromkeys(group.split("/")[0] for group in ordered))
    return sorted(ordered, key=lambda group: tops.index(group.split("/")[0]))


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def build_diagram(
    classes: Iterable[type] | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Describe neomodel classes as objects, links and groups to draw.

    :param classes: node classes to include. Defaults to every node class
        currently loaded (see :func:`discover_classes`).
    :param config: drawing rules, as returned by :func:`load_config`. Without
        them, each class is one object and each module is one group.
    :return: a plain ``dict``, ready for :func:`to_json`. Problems that do not
        prevent drawing, such as a rule that matches nothing, are listed under
        ``warnings``.
    :raises ValueError: if ``config`` has unknown tables or keys.
    """
    config = config or {}
    _check_config(config)
    return _apply(_read(classes), config)


def _apply(raw: dict[str, Any], config: Mapping[str, Any]) -> dict[str, Any]:
    warnings = list(raw["warnings"])
    options = config.get("diagram", {})
    group_rules = config.get("groups", {})

    merger = _Merger(raw["classes"], warnings)
    merger.run(config.get("merge", {}))
    objects = merger.objects
    _assign_groups(objects, raw["classes"], group_rules, warnings)
    for name, obj in objects.items():
        obj["extends"] = list(
            dict.fromkeys(
                merger.owner[base]
                for class_id in obj["classes"]
                for base in raw["classes"][class_id]["bases"]
                if merger.owner[base] != name
            )
        )
    links, hidden = _build_links(raw["relationships"], merger, options)
    objects = _place_abstract(objects, links)

    hubs = config.get("hubs", {}).get("classes", [])
    warnings.extend(f"hub {h!r} is not an object" for h in hubs if h not in objects)

    return {
        "format": FORMAT_VERSION,
        "title": options.get("title", "neomodel schema"),
        "note": options.get("note", ""),
        "groups": _group_order(objects, group_rules),
        "objects": {
            name: {
                "group": obj["group"],
                "classes": obj["classes"],
                "abstract": obj["abstract"],
                "hub": name in hubs,
                "extends": obj["extends"],
                "shared_bases": obj["shared_bases"],
                "internal": obj.get("internal", []),
            }
            for name, obj in objects.items()
        },
        "links": links,
        "classes": raw["classes"],
        "relationship_models": raw["relationship_models"],
        "suggested_hubs": _suggest_hubs(objects, links),
        "stats": {
            "classes": len(raw["classes"]),
            "objects": len(objects),
            "groups": len({obj["group"] for obj in objects.values()}),
            "declared_relationships": raw["declared"],
            "inherited_relationships": raw["inherited"],
            "distinct_relationships": len(raw["relationships"]),
            "hidden_relationships": hidden,
            "links": len(links),
        },
        "warnings": warnings,
    }


def to_json(diagram: Mapping[str, Any], indent: int | None = 2) -> str:
    """Serialise diagram data to JSON."""
    return json.dumps(diagram, indent=indent, ensure_ascii=False) + "\n"


def to_html(diagram: Mapping[str, Any]) -> str:
    """
    Draw diagram data as one interactive HTML page.

    The page contains everything it needs, including the elkjs layout engine
    (about 1.6 MB, Eclipse Public License 2.0), so it works offline.
    """
    page = resources.files("neomodel.contrib") / "_diagram_page"

    def script(name: str) -> str:
        code = (page / name).read_text(encoding="utf-8")
        return "<script>" + code.replace("</script", "<\\/script") + "</script>"

    # Without "<", no text from the models can close the script element.
    data = to_json(diagram, indent=None).strip().replace("<", "\\u003c")
    parts = {
        "__TITLE__": html.escape(diagram["title"]),
        "<!--DATA-->": f'<script type="application/json" id="data">{data}</script>',
        "<!--ELK-->": script("elk.bundled.js"),
        "<!--LAYOUT-->": script("layout.js"),
        "<!--APP-->": script("app.js"),
    }
    template = (page / "index.html").read_text(encoding="utf-8")
    # One pass, so that nothing inserted is searched for placeholders.
    return re.sub("|".join(parts), lambda match: parts[match[0]], template)


def _draft_merge(raw: Mapping[str, Any], names: set[str]) -> dict[str, Any] | None:
    """
    A rule to merge ``<Name>Root`` / ``<Name>Value`` pairs, if there are several.

    Under ``rare``, it also gives the relationship types between the classes of a
    pair that are not hidden.
    """
    pairs = {n[:-4] for n in names if n.endswith("Root") and n[:-4] + "Value" in names}
    if len(pairs) < 2:
        return None
    inside: Counter[str] = Counter()
    for rel in raw["relationships"]:
        start, end = (raw["classes"][rel[side]]["name"] for side in ("from", "to"))
        for pair in pairs:
            if {start, end} == {f"{pair}Root", f"{pair}Value"}:
                inside[rel["type"]] += 1
    # Versioning links repeat over most pairs. A type found on only a few
    # of them more likely carries meaning, so it stays visible.
    usual = max(2, len(pairs) // 5)
    return {
        "match": ["{name}Root", "{name}Value"],
        "hide": sorted(t for t, count in inside.items() if count >= usual),
        "version": ["*Value"],
        "rare": sorted(t for t, count in inside.items() if count < usual),
    }


def draft_config(classes: Iterable[type] | None = None) -> str:
    """
    Write a first TOML configuration to edit by hand.

    It has a merge rule if several ``<Name>Root`` / ``<Name>Value`` pairs exist,
    one group per module, and a list of possible hubs.
    """

    def text(value: Any) -> str:
        # For strings and lists of strings, JSON is valid TOML.
        return json.dumps(value, ensure_ascii=False)

    raw = _read(classes)
    concrete = {k: c for k, c in raw["classes"].items() if not c["abstract"]}
    out = ["[diagram]", 'title = "My schema"', ""]
    config: dict[str, Any] = {}

    rule = _draft_merge(raw, {c["name"] for c in concrete.values()})
    if rule:
        rare = rule.pop("rare")
        config["merge"] = {"versioned": rule}
        out.append("[merge.versioned]")
        out += [f"{key} = {text(value)}" for key, value in rule.items()]
        if rare:
            out.append("# Not hidden, used by few pairs: " + ", ".join(rare))
        out.append("")

    modules = Counter(c["module"] for c in concrete.values())
    if len(modules) > 1:
        titles = _module_titles(modules)
        for module, count in modules.items():
            out += [
                f"[groups.{text(titles[module])}]  # classes: {count}",
                f"modules = {text([module])}",
                "",
            ]

    suggested = _apply(raw, config)["suggested_hubs"]
    if suggested:
        out += [
            "# Linked to many other objects. List those whose links should be folded.",
            "# Candidates: " + ", ".join(suggested),
            "[hubs]",
            "classes = []",
            "",
        ]
    return "\n".join(out)
