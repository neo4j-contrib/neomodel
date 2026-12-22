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

See the `Complete example`_ for a larger model.

Every list accepts the wildcards ``*``, ``?`` and ``[...]``, except ``classes``
in ``[merge.*]`` and ``[hubs]``, and ``match``.

``[diagram]``
-------------

* ``title``, ``note``: text for the diagram, shown at the top of the page.
* ``hide``: relationship types to leave out.

.. image:: _static/diagram/hide.svg
   :alt: Hiding CREATED_BY removes its lines. The objects stay.

* ``plain_models``: relationship models that are not worth showing, for example
  a base model used on every relationship.

.. image:: _static/diagram/plain_models.svg
   :alt: The properties of AuditRel are no longer listed on the relationship.

``[merge.<rule>]``
------------------

Shows several classes as one object. Rules apply in the order of the file, and a
class belongs to the first rule that takes it.

* ``match``: class names containing ``{name}``. The rule above turns
  ``ProductRoot`` and ``ProductValue`` into ``Product``.
* ``hide``: relationship types to hide between the merged classes. Any other
  relationship between them stays visible, as a link from the object to itself.

.. image:: _static/diagram/merge.svg
   :alt: Two classes become one object. With hide, the links between them disappear.

* ``classes``: the exact classes to merge, instead of ``match``.
* ``name``: the object's name. Defaults to ``{name}``, or to the rule's own name
  with ``classes``.

.. image:: _static/diagram/classes.svg
   :alt: CardPayment and Invoice become one object named Payment.

* ``only``: limits ``match`` to these values of ``{name}``.

.. image:: _static/diagram/only.svg
   :alt: Only the Product classes are merged. The Category classes stay separate.

* ``min``: how many of the classes must exist. Defaults to all of them, and is
  never less than two. Here the rule matches ``{name}Root``, ``{name}Value`` and
  ``{name}Draft``, but there is no ``CategoryDraft``.

.. image:: _static/diagram/min.svg
   :alt: With min set to 2, Category is merged although it has only two of the three classes.

* ``version``: classes that stand for one version of the object. Links that end
  on one of them are marked, because pointing to a fixed version is not the same
  as pointing to the object. Here an order contains one version of a product.

.. image:: _static/diagram/version.svg
   :alt: A small v marks the end of the CONTAINS link.

Abstract classes are merged with each other, but never with concrete ones.

``[groups.<name>]``
-------------------

Sorts objects into groups.

* ``classes``: class names.
* ``modules``: module names, such as ``shop.catalog`` or ``*.catalog``.

Here ``Store`` is defined in the module ``shop.people``, and a rule moves it to the
group of ``shop.sales``:

.. code-block:: toml

    [groups.People]
    modules = ["shop.people"]

    [groups.Catalog]
    modules = ["shop.catalog"]

    [groups.Sales]
    classes = ["Store"]
    modules = ["shop.sales"]

.. image:: _static/diagram/groups.svg
   :alt: Store moves from the group People to the group Sales.

Use ``/`` in the name to nest a group in another, such as
``[groups."Catalog/Products"]`` and ``[groups."Catalog/Supply"]``:

.. image:: _static/diagram/nested_groups.svg
   :alt: The overview shows Products and Supply inside Catalog.

``classes`` wins over ``modules``, then the first group in the file wins. Without
any group, each module is a group. If you define some groups, the remaining
objects are placed by module and reported in a warning.

``[hubs]``
----------

* ``classes``: names of objects linked to so many others that their links are
  better folded away. For a merged object, use its merged name.

Links from other groups become a line of text on the other object. Links inside
the hub's own group are still drawn. Here the hub is ``Store``:

.. image:: _static/diagram/hubs.svg
   :alt: Order and Product list their link to Store as text instead of a line.

The document lists candidates under ``suggested_hubs``. An object can have many
links because it is central to the model, so the choice is yours.

Complete example
----------------

This file uses every option. It is a shortened version of the rules for
`OpenStudyBuilder <https://github.com/NovoNordisk-OpenSource/openstudybuilder-solution>`_,
an open source application with more than 250 node classes.

.. code-block:: toml

    [diagram]
    title = "OpenStudyBuilder schema"
    note = "Simplified. See the Physical view for every class."
    hide = ["BEFORE", "AFTER"]          # links to the audit trail
    plain_models = ["ClinicalMdrRel"]   # base relationship model, adds no information

    # --- Merge rules: the first rule that takes a class wins, so exceptions go first

    # Five classes -> one object: CTTermRoot, CTTermNameRoot, CTTermNameValue... -> CTTerm
    [merge.terminology]
    match = [
        "{name}Root",
        "{name}NameRoot",
        "{name}NameValue",
        "{name}AttributesRoot",
        "{name}AttributesValue",
    ]
    hide = ["HAS_NAME_ROOT", "HAS_ATTRIBUTES_ROOT", "HAS_VERSION", "LATEST*"]
    version = ["*Value"]

    # "{name}" alone matches any class, so "only" says which names to look at.
    # DatasetClass has no SponsorModel class: "min" accepts two classes out of three.
    [merge.data_models]
    match = ["{name}", "{name}Instance", "SponsorModel{name}Instance"]
    only = ["Dataset*", "VariableClass"]
    min = 2
    hide = ["HAS_INSTANCE", "HAS_VERSION"]

    # Exact classes and a chosen name, because a class called Odm already exists.
    [merge.odm]
    classes = ["OdmRoot", "OdmValue"]
    name = "OdmObject"
    hide = ["HAS_VERSION", "LATEST*"]
    version = ["OdmValue"]

    # The general rule: ActivityRoot + ActivityValue -> Activity, and so on.
    [merge.versioned]
    match = ["{name}Root", "{name}Value"]
    hide = ["HAS_VERSION", "HAS_SCHEMA_VERSION", "LATEST*"]
    version = ["*Value"]

    # --- Groups: "classes" wins over "modules", then the first group wins

    [groups."Library/Activities"]
    modules = ["*.activities", "*.biomedical_concepts"]

    [groups."Library/Data collection"]
    modules = ["*.odm"]

    [groups."Library/Other concepts"]
    classes = ["Library", "Conjunction"]
    modules = ["*.concepts", "*.compounds", "*.syntax"]

    [groups."Study/Schedule of activities"]
    classes = ["StudyActivity*", "StudySoA*"]   # taken out of the modules below

    [groups."Study/Study design"]
    modules = ["*.study", "*.study_*"]

    [groups.Terminology]                        # a group does not need subgroups
    modules = ["*.controlled_terminology", "*.dictionary", "*.standard_data_model"]

    [groups.Other]
    modules = ["*"]                             # everything left over, without a warning

    # --- Hubs: named as in the diagram, so "Study" and not "StudyRoot"

    [hubs]
    classes = ["Study", "Library", "CTTermContext"]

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
