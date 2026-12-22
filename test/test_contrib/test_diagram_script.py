"""
In-process tests for the neomodel_generate_diagram script.

test/test_scripts.py runs the installed command in a subprocess, which coverage
does not see. These call main() and the generators directly. No database needed.
"""

import json
import sys

import pytest

from neomodel import StructuredNode
from neomodel.scripts import neomodel_generate_diagram as script

APP = "test/diagram_classes.py"


@pytest.fixture(scope="module")
def classes():
    from test import diagram_classes

    return [
        cls
        for cls in vars(diagram_classes).values()
        if isinstance(cls, type) and cls.__module__ == diagram_classes.__name__
    ]


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["neomodel_generate_diagram", APP, *args])
    script.main()


def test_arrows(classes):
    filename, output = script.generate_arrows_json(classes)
    assert filename == "model_diagram.json"
    drawn = json.loads(output)
    nodes = {node["labels"][0]: node for node in drawn["nodes"]}
    assert {"Document", "Author", "Office"} <= nodes.keys()
    assert nodes["Office"]["properties"]["location"].startswith("point")
    types = {rel["type"] for rel in drawn["relationships"]}
    assert {"HAS_AUTHOR", "APPROVED"} <= types


def test_plantuml(classes):
    filename, output = script.generate_plantuml(classes)
    assert filename == "model_diagram.puml"
    assert output.startswith("@startuml")
    assert "point" in output


def test_main_writes_each_file_type(monkeypatch, tmp_path, classes):
    # The arrows and puml writers only handle the classes of the app.
    monkeypatch.setattr(script, "recursive_list_classes", lambda *a, **k: classes)
    for file_type, name in [
        ("arrows", "model_diagram.json"),
        ("puml", "model_diagram.puml"),
        ("json", "model_diagram_data.json"),
        ("html", "model_diagram.html"),
    ]:
        run(monkeypatch, "-T", file_type, "-D", str(tmp_path))
        assert (tmp_path / name).stat().st_size > 0, file_type
    data = json.loads((tmp_path / "model_diagram_data.json").read_text())
    assert data["format"] == 1


def test_main_with_config(monkeypatch, tmp_path, capsys):
    config = tmp_path / "diagram.toml"
    config.write_text('[diagram]\ntitle = "Campus"\n[hubs]\nclasses = ["Ghost"]\n')
    run(monkeypatch, "-T", "json", "-c", str(config), "-D", str(tmp_path))
    data = json.loads((tmp_path / "model_diagram_data.json").read_text())
    assert data["title"] == "Campus"
    assert "Warning: hub 'Ghost' is not an object" in capsys.readouterr().err


def test_main_init_config(monkeypatch, capsys):
    run(monkeypatch, "--init-config")
    out, err = capsys.readouterr()
    assert out.startswith("[diagram]")
    assert "Loaded" in err


def test_main_refuses_config_for_other_types(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as exit_info:
        run(monkeypatch, "-T", "puml", "-c", str(tmp_path / "diagram.toml"))
    assert exit_info.value.code == 2
    assert "--file-type html or json" in capsys.readouterr().err


def test_main_reports_a_broken_config(monkeypatch, tmp_path):
    config = tmp_path / "diagram.toml"
    config.write_text("[nope]\n")
    with pytest.raises(SystemExit) as exit_info:
        run(monkeypatch, "-T", "json", "-c", str(config), "-D", str(tmp_path))
    assert "Unknown table [nope]" in str(exit_info.value.code)


def test_main_unknown_file_type(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="Unsupported file type"):
        run(monkeypatch, "-T", "svg", "-D", str(tmp_path))


def test_subclasses_of_excluded_classes_are_listed():
    from neomodel.contrib import SemiStructuredNode
    from neomodel.scripts.utils import recursive_list_classes

    loose = type("DiagLoose", (SemiStructuredNode,), {"__module__": "diag.extra"})
    looser = type("DiagLooser", (loose,), {"__module__": "diag.extra"})
    found = recursive_list_classes(StructuredNode, exclude_list=[SemiStructuredNode])
    assert SemiStructuredNode not in found
    assert found.index(loose) < found.index(looser)
