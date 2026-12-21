.. _diagram:

===============
Schema diagrams
===============

neomodel can draw your node and relationship definitions as an interactive HTML
page. It shows properties, labels, inheritance, relationships and cardinalities.

For a large model, drawing rules in a TOML file can simplify the result. They
merge several classes into one object, sort objects into named groups and mark
the objects that are linked to almost everything. The rules only change the
diagram, never your models or your database.

Only your class definitions are read. No database connection is needed.

Command line
============

::

    $ neomodel_generate_diagram myapp/models.py --file-type html --write-to-dir docs

This writes ``docs/model_diagram.html``. To use drawing rules, let neomodel write
a first version, edit it, then pass it with ``--config``::

    $ neomodel_generate_diagram myapp/models.py --init-config > diagram.toml
    $ neomodel_generate_diagram myapp/models.py -T html --config diagram.toml

The first version contains one group per module. If your model has several
``<Name>Root`` / ``<Name>Value`` pairs, it also contains a rule to merge them.

Problems that do not prevent the export, such as a rule that matches nothing,
are printed as warnings. An unknown table or key in the TOML file is an error.

With ``--file-type json``, the same content is written to
``model_diagram_data.json`` for other tools to use. See `The document`_. The
``arrows`` and ``puml`` file types do not use the drawing rules.

On Python 3.10, reading a TOML file needs an extra package::

    pip install neomodel[diagram]

The page
========

The page is a single file. It works offline and loads nothing from the internet.
Anyone who has the file can read your whole schema, including the descriptions
from docstrings and ``help_text``.

* **Overview** shows the groups and how many links connect them. Each group also
  has its own tab, where the other groups are shown as single shapes.
* **Logical** shows merged objects, **Physical** shows every class. These buttons
  only appear if a rule merges something.
* Select an object to see its details and highlight its links. Shift-select
  several, then focus on them to see only those and their neighbours.
* **Hub links** shows or folds the links of hubs. When folded, they are listed on
  the cards instead.
* The address keeps the current tab, so you can link to
  ``model_diagram.html#library``.

The layout is computed by `elkjs <https://github.com/kieler/elkjs>`_, which is
included in every page and makes it about 1.7 MB. elkjs is not covered by
neomodel's MIT licence, but by the
`Eclipse Public License 2.0 <https://www.eclipse.org/legal/epl-2.0/>`_.

Python API
==========

.. code-block:: python

    from neomodel.contrib.diagram import build_diagram, load_config, to_html

    import myapp.models  # noqa: F401 - loads the node classes

    diagram = build_diagram(config=load_config("diagram.toml"))  # a plain dict

    with open("diagram.html", "w", encoding="utf-8") as page:
        page.write(to_html(diagram))

``build_diagram()`` includes every node class currently loaded, sync and async.
Pass ``classes=[...]`` to include only some of them. ``config`` is optional, and
can be any ``dict`` with the same structure as the TOML file.
``to_json()`` returns the diagram as JSON text, and ``draft_config()`` returns the
first version of the rules.

Drawing rules
=============

.. code-block:: toml

    [diagram]
    title = "Shop"
    hide = ["CREATED_BY"]

    [merge.versioned]
    match = ["{name}Root", "{name}Value"]
    hide = ["HAS_VERSION", "LATEST*"]
    version = ["*Value"]

    [groups."Catalog/Products"]
    modules = ["shop.catalog"]

    [groups.People]
    classes = ["Customer", "Employee*"]

    [hubs]
    classes = ["Store"]

Every list accepts the wildcards ``*``, ``?`` and ``[...]``, except ``classes``
in ``[merge.*]`` and ``[hubs]``, and ``match``.

``[diagram]``
-------------

* ``title``, ``note``: text for the diagram.
* ``hide``: relationship types to leave out.
* ``plain_models``: relationship models that are not worth showing, for example
  a base model used on every relationship.

``[merge.<rule>]``
------------------

Shows several classes as one object. Rules apply in the order of the file, and a
class belongs to the first rule that takes it.

* ``match``: class names containing ``{name}``. The rule above turns
  ``ProductRoot`` and ``ProductValue`` into ``Product``.
* ``classes``: the exact classes to merge, instead of ``match``.
* ``name``: the object's name. Defaults to ``{name}``, or to the rule's own name
  with ``classes``.
* ``only``: limits ``match`` to these values of ``{name}``.
* ``min``: how many of the classes must exist. Defaults to all of them, and is
  never less than two.
* ``hide``: relationship types to hide between the merged classes. Any other
  relationship between them stays visible, as a link from the object to itself.
* ``version``: classes that stand for one version of the object. Links that end
  on one of them are marked, because pointing to a fixed version is not the same
  as pointing to the object.

Abstract classes are merged with each other, but never with concrete ones.

``[groups.<name>]``
-------------------

Sorts objects into groups. Use ``/`` in the name to nest a group in another.

* ``classes``: class names.
* ``modules``: module names, such as ``shop.catalog`` or ``*.catalog``.

``classes`` wins over ``modules``, then the first group in the file wins. Without
any group, each module is a group. If you define some groups, the remaining
objects are placed by module and reported in a warning.

``[hubs]``
----------

* ``classes``: names of objects linked to so many others that their links are
  better folded away. For a merged object, use its merged name.

The document lists candidates under ``suggested_hubs``. An object can have many
links because it is central to the model, so the choice is yours.

The document
============

``build_diagram()`` and the ``json`` file type describe the diagram as follows, so
that a tool can draw it without knowing anything about neomodel.

* ``format``: version of this structure, currently ``1``.
* ``groups``: group names, in display order.
* ``objects``: what to draw, by name. Each has its ``group``, the ``classes`` it
  stands for, the objects it ``extends``, and the ``internal`` relationships
  hidden by a merge. ``abstract`` and ``hub`` are flags.
* ``links``: one entry per pair of linked objects, with its ``relationships``.
* ``classes``: every class, with its labels, its bases and the properties it adds
  to those of its parents.
* ``relationship_models``: the properties of each ``StructuredRel``.
* ``suggested_hubs``, ``stats``, ``warnings``.

Relationships
-------------

* ``from`` and ``to`` are classes. If both classes declare the relationship, it
  appears once. A relationship inherited from a parent class appears only on the
  parent.
* ``to_count`` is how many ``to`` nodes each ``from`` node can have (``1``,
  ``0..1``, ``1..*`` or ``0..*``), and ``from_count`` is the reverse. A count is
  ``null`` if that side does not declare the relationship.
* ``directed`` is false for an undirected ``Relationship``.
* ``model`` is the relationship model. If the two sides name different ones, the
  more specific model is used.
* ``exclusion_group`` names the group, and the class it applies to.
* ``from_version`` and ``to_version`` are true if that end is one version of a
  merged object.

Abstract classes
----------------

An abstract class goes in the same group as its subclasses. If its subclasses are
in several groups and it declares no relationship, it is not an object. It is
then listed under ``shared_bases`` of the objects that extend it.
