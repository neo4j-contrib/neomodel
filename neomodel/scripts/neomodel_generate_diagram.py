"""
.. _neomodel_generate_diagram:

``neomodel_generate_diagram``
-----------------------------

::

    usage: neomodel_generate_diagram [-h] [-T <arrows|puml|html|json>] [-D someapp/diagrams]
                                     [-c diagram.toml] [--init-config]
                                     <someapp/models/app.py> ...

    Loads the given modules or files and generates a diagram of every neomodel
    node and relationship definition found. No database connection is needed.

    options:
        -h, --help            show this help message and exit
        -T, --file-type <arrows|puml|html|json>
                              File type to produce. Accepts Arrows.app (arrows), PlantUML (puml),
                              an interactive page (html) or diagram data for other tools (json).
                              Default is arrows.
        -D, --write-to-dir someapp/diagrams
                              Directory where to write output file. Default is current directory.
        -c, --config diagram.toml
                              TOML file with drawing rules. Only with --file-type html or json.
        --init-config         Print a first TOML file with drawing rules for these models, then exit.
"""

import argparse
import contextlib
import json
import math
import os
import sys
import textwrap

from neomodel import (
    ArrayProperty,
    AsyncRelationshipFrom,
    AsyncRelationshipTo,
    AsyncStructuredNode,
    BooleanProperty,
    DateProperty,
    DateTimeFormatProperty,
    DateTimeNeo4jFormatProperty,
    DateTimeProperty,
    FloatProperty,
    IntegerProperty,
    RelationshipFrom,
    RelationshipTo,
    StringProperty,
    StructuredNode,
    UniqueIdProperty,
)
from neomodel.contrib import AsyncSemiStructuredNode, SemiStructuredNode
from neomodel.contrib.diagram import (
    build_diagram,
    draft_config,
    load_config,
    to_html,
    to_json,
)
from neomodel.scripts.utils import load_python_module_or_file, recursive_list_classes

try:
    from neomodel.contrib.spatial_properties import PointProperty
except ImportError:
    # Shapely is not installed, so no model can have a PointProperty.
    PointProperty = None


def generate_plantuml(classes):
    filename = "model_diagram.puml"
    diagram = "@startuml\n"

    dot_output = "digraph G {\n"
    dot_output += "  node [shape=record];\n"
    for cls in classes:
        # Node label construction for properties
        label = f"{cls.__name__}|{{"
        properties = [
            f"{prop}: {parse_property_key(cls.defined_properties(aliases=False, rels=False)[prop])}"
            for prop in cls.defined_properties(aliases=False, rels=False)
        ]
        label += r" \l ".join(properties)
        label += "}}"

        # Node definition
        dot_output += f'  {cls.__name__} [label="{label}"];\n'

        # Relationships
        for rel_name, rel in cls.defined_properties(
            aliases=False, properties=False
        ).items():
            target_cls = rel._raw_class
            edge_label = f"{rel_name}: {rel.__class__.__name__}"
            if isinstance(rel, RelationshipTo) or isinstance(rel, AsyncRelationshipTo):
                dot_output += (
                    f'  {cls.__name__} -> {target_cls} [label="{edge_label}"];\n'
                )
            elif isinstance(rel, RelationshipFrom) or isinstance(
                rel, AsyncRelationshipFrom
            ):
                dot_output += (
                    f'  {target_cls} -> {cls.__name__} [label="{edge_label}"];\n'
                )

    dot_output += "}"
    diagram += dot_output
    diagram += "@enduml"
    return filename, diagram


def transform_property_type(prop_definition):
    if isinstance(prop_definition, StringProperty):
        return "str"
    elif isinstance(prop_definition, UniqueIdProperty):
        return "id"
    elif isinstance(prop_definition, BooleanProperty):
        return "bool"
    elif isinstance(prop_definition, DateProperty):
        return "date"
    elif (
        isinstance(prop_definition, DateTimeProperty)
        or isinstance(prop_definition, DateTimeFormatProperty)
        or isinstance(prop_definition, DateTimeNeo4jFormatProperty)
    ):
        return "datetime"
    elif isinstance(prop_definition, IntegerProperty):
        return "int"
    elif isinstance(prop_definition, FloatProperty):
        return "float"
    elif isinstance(prop_definition, ArrayProperty):
        return f"list[{transform_property_type(prop_definition.base_property)}]"
    elif PointProperty is not None and isinstance(prop_definition, PointProperty):
        return "point"


def parse_property_key(prop_definition):
    output = transform_property_type(prop_definition)

    if (
        prop_definition.required
        or prop_definition.index
        or prop_definition.unique_index
    ):
        output += " - "
        suffixes = []
        if prop_definition.required:
            suffixes.append("required")
        elif prop_definition.unique_index:
            suffixes.append("unique")
        if prop_definition.index:
            suffixes.append("index")
        output += ", ".join(suffixes)
    return output


def generate_arrows_json(classes):
    filename = "model_diagram.json"
    nodes = []
    edges = []
    positions = {"x": 0, "y": 0}
    radius_increment = 400  # Horizontal space between nodes

    for idx, cls in enumerate(classes):
        node_id = f"n{idx}"
        # Set positions such that related nodes are close on the y-axis
        position = {"x": positions["x"], "y": positions["y"]}
        if idx != 0 and idx % 6 == 0:
            radius_increment += radius_increment
            positions["x"] += radius_increment
            positions["y"] = 0
        else:
            angle = (idx % 6) * (2 * math.pi / 6) + (math.pi / 6)
            if idx % 12 > 6:
                angle += math.pi / 6
            positions["x"] = radius_increment * math.cos(angle)
            positions["y"] = radius_increment * math.sin(angle)

        nodes.append(
            {
                "id": node_id,
                "position": position,
                "caption": "",
                "style": {},
                "labels": [cls.__name__],
                "properties": {
                    prop: parse_property_key(definition)
                    for prop, definition in cls.defined_properties(
                        aliases=False, rels=False
                    ).items()
                },
            }
        )

        # Prepare relationships
        for rel in cls.defined_properties(aliases=False, properties=False).values():
            target_idx = next(
                i
                for i, _class in enumerate(classes)
                if _class.__name__ == rel._raw_class
            )
            target_id = f"n{target_idx}"
            if isinstance(rel, (RelationshipTo, AsyncRelationshipTo)):
                from_id, to_id = node_id, target_id
            else:
                from_id, to_id = target_id, node_id
            # Create edges
            edges.append(
                {
                    "id": f"e{len(edges)}",
                    "type": rel.definition["relation_type"],
                    "style": {},
                    "properties": {},
                    "fromId": from_id,
                    "toId": to_id,
                }
            )

    return filename, json.dumps(
        {
            "style": {
                "node-color": "#ffffff",
                "border-color": "#000000",
                "caption-color": "#000000",
                "arrow-color": "#000000",
                "label-background-color": "#ffffff",
                "directionality": "directed",
                "arrow-width": 5,
            },
            "nodes": nodes,
            "relationships": edges,
        },
        indent=4,
    )


def generate_from_diagram_data(file_type, config_path=None):
    try:
        config = load_config(config_path) if config_path else None
    except (ImportError, OSError, ValueError) as exc:
        sys.exit(f"Error: could not use {config_path}: {exc}")
    diagram = build_diagram(config=config)
    for warning in diagram["warnings"]:
        print("Warning:", warning, file=sys.stderr)
    if file_type == "html":
        return "model_diagram.html", to_html(diagram)
    return "model_diagram_data.json", to_json(diagram)


def main():
    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description=textwrap.dedent(
            """
            Loads the given modules or files and generates a diagram of every neomodel
            node and relationship definition found. No database connection is needed.
            """
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "apps",
        metavar="<someapp/models/app.py>",
        type=str,
        nargs="+",
        help="python modules or files with neomodel schema declarations.",
    )

    parser.add_argument(
        "-T",
        "--file-type",
        metavar="<arrows|puml|html|json>",
        type=str,
        default="arrows",
        help="File type to produce. Accepts : [arrows, puml, html, json]. Default is arrows.",
    )

    parser.add_argument(
        "-D",
        "--write-to-dir",
        metavar="someapp/diagrams",
        type=str,
        default=".",
        help="Directory where to write output file. Default is current directory.",
    )

    parser.add_argument(
        "-c",
        "--config",
        metavar="diagram.toml",
        type=str,
        default=None,
        help="TOML file with drawing rules. Only with --file-type html or json.",
    )

    parser.add_argument(
        "--init-config",
        action="store_true",
        help="Print a first TOML file with drawing rules for these models, then exit.",
    )

    args = parser.parse_args()

    if args.config and args.file_type not in ("html", "json"):
        parser.error("--config can only be used with --file-type html or json")

    if args.init_config:
        # Keep stdout clean for the configuration itself.
        with contextlib.redirect_stdout(sys.stderr):
            for app in args.apps:
                load_python_module_or_file(app)
        print(draft_config())
        return

    for app in args.apps:
        load_python_module_or_file(app)

    classes = recursive_list_classes(StructuredNode, exclude_list=[SemiStructuredNode])
    classes += recursive_list_classes(
        AsyncStructuredNode, exclude_list=[AsyncSemiStructuredNode]
    )

    filename = ""
    output = ""
    if args.file_type == "puml":
        filename, output = generate_plantuml(classes)
    elif args.file_type == "arrows":
        filename, output = generate_arrows_json(classes)
    elif args.file_type in ("html", "json"):
        filename, output = generate_from_diagram_data(args.file_type, args.config)
    else:
        raise ValueError(f"Unsupported file type : {args.file_type}")

    # Save to a file
    with open(os.path.join(args.write_to_dir, filename), "w", encoding="utf-8") as file:
        file.write(output)
        print("Successfully wrote diagram to file : ", file.name)


if __name__ == "__main__":
    main()
