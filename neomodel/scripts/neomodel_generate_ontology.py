"""
.. _neomodel_generate_ontology:

``neomodel_generate_ontology``
------------------------------

::

    usage: neomodel_generate_ontology [-h] [-f {json,yaml}] [-o FILE] [--id ID]
                                      [--name NAME] [--description DESCRIPTION]
                                      [--model-version VERSION] [--no-custom]
                                      <someapp/models/app.py> [...]

    Loads the given modules or files and exports every neomodel node and
    relationship definition found as a Neo4j Ontology Graph Specification
    document (https://neo4j.com/docs/ontology-graph-spec/), in JSON or YAML.

    No database connection is needed.

    options:
        -h, --help            show this help message and exit
        -f, --format {json,yaml}
                              Output format. Defaults to the --output file's
                              extension, or json.
        -o, --output FILE     File to write to. Defaults to stdout.
        --id ID               Model id (kebab-case). Default: neomodel-model.
        --name NAME           Human-readable model name.
        --description DESCRIPTION
                              Model description.
        --model-version VERSION
                              The model's own revision. Default: 1.0.0.
        --no-custom           Leave out the neomodel-specific metadata stored
                              under extensions.custom.neomodel.

    YAML output requires PyYAML: pip install neomodel[ontology]
"""

import argparse
import contextlib
import os
import sys
import textwrap

from neomodel.contrib.ontology import generate_ontology
from neomodel.scripts.utils import load_python_module_or_file


def _infer_format(output: str | None) -> str:
    if output:
        ext = os.path.splitext(output)[1].lower()
        if ext in (".yaml", ".yml"):
            return "yaml"
    return "json"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=textwrap.dedent(
            """
            Loads the given modules or files and exports every neomodel node and
            relationship definition found as a Neo4j Ontology Graph Specification
            document (https://neo4j.com/docs/ontology-graph-spec/), in JSON or YAML.

            No database connection is needed.
            YAML output requires PyYAML: pip install neomodel[ontology]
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
        "-f",
        "--format",
        choices=["json", "yaml"],
        default=None,
        help="Output format. Defaults to the --output file's extension, or json.",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="FILE",
        default=None,
        help="File to write to. Defaults to stdout.",
    )
    parser.add_argument(
        "--id",
        dest="model_id",
        default="neomodel-model",
        help="Model id (kebab-case). Default: neomodel-model.",
    )
    parser.add_argument("--name", default=None, help="Human-readable model name.")
    parser.add_argument("--description", default=None, help="Model description.")
    parser.add_argument(
        "--model-version",
        default="1.0.0",
        help="The model's own revision. Default: 1.0.0.",
    )
    parser.add_argument(
        "--no-custom",
        action="store_true",
        help="Leave out the neomodel-specific metadata stored under "
        "extensions.custom.neomodel.",
    )
    args = parser.parse_args()

    # Keep stdout clean for the document itself.
    with contextlib.redirect_stdout(sys.stderr):
        for app in args.apps:
            load_python_module_or_file(app)

    try:
        output = generate_ontology(
            fmt=args.format or _infer_format(args.output),
            model_id=args.model_id,
            name=args.name,
            description=args.description,
            version=args.model_version,
            include_custom=not args.no_custom,
        )
    except (ImportError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")

    if args.output:
        with open(args.output, "w", encoding="utf-8") as file:
            file.write(output)
        print(f"Successfully wrote ontology to file : {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(output)


if __name__ == "__main__":
    main()
