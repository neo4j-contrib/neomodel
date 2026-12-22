.. _ontology:

===================================
Ontology Graph Specification export
===================================

neomodel can export your node and relationship definitions as a
`Neo4j Ontology Graph Specification <https://neo4j.com/docs/ontology-graph-spec/>`_
document, in JSON or YAML. The spec describes a graph model (node kinds,
relationship types, properties, constraints and indexes) on its own, without
your application code, so other tools can read, validate or generate from it.

The export only reads your class definitions. It needs no database connection.
Documents use spec version ``1.1.0``
(``https://neo4j.com/docs/ontology-graph-spec/1.1.0/schema.json``).

JSON works out of the box. YAML needs PyYAML, which comes with the optional
``ontology`` extra::

    pip install neomodel[ontology]

Command line
============

Point ``neomodel_generate_ontology`` at the modules or files that declare your
models::

    $ neomodel_generate_ontology myapp/models.py --id my-app --name "My app" -o ontology.yaml

Options:

* ``-f, --format {json,yaml}``: output format. Defaults to the ``--output``
  file's extension (``.yaml`` / ``.yml`` give YAML), otherwise JSON.
* ``-o, --output FILE``: file to write to. Without it, the document goes to
  stdout and log lines go to stderr, so you can pipe it.
* ``--id``: the document id, in kebab-case. Defaults to ``neomodel-model``.
* ``--name``, ``--description``: optional model name and description.
* ``--model-version``: your model's own revision (not the spec version).
  Defaults to ``1.0.0``.
* ``--no-custom``: leave out the neomodel-specific metadata (see below).

Python API
==========

.. code-block:: python

    from neomodel.contrib.ontology import build_ontology, to_json, to_yaml

    import myapp.models  # noqa: F401 - loads the node classes

    ontology = build_ontology(model_id="my-app", name="My app")  # a plain dict
    print(to_yaml(ontology))

``build_ontology()`` exports every concrete node class currently loaded, sync
and async. Pass ``classes=[...]`` to export only some of them.
``generate_ontology(classes=None, fmt="json", **kwargs)`` builds and serialises
in one call.

How the model is mapped
=======================

Nodes
-----

Each concrete node class becomes a ``nodes`` entry keyed by its class name
(qualified with its module if two classes share a name). Abstract classes
(``__abstract_node__ = True``) are not exported, but their properties are
included in the classes that inherit them.

* ``__label__`` becomes the identifying label.
* Labels inherited from parent node classes become ``labels.implied``.
* ``__optional_labels__`` become ``labels.optional``.
* The class docstring becomes the ``description``.

Properties
----------

Property ids are the Python attribute names. When ``db_property`` is set, it
becomes the property ``name``.

.. list-table::
   :header-rows: 1

   * - neomodel property
     - Ontology type
   * - ``StringProperty``, ``RegexProperty``, ``EmailProperty``, ``UniqueIdProperty``
     - ``STRING``
   * - ``IntegerProperty``
     - ``INTEGER``
   * - ``FloatProperty``
     - ``FLOAT``
   * - ``BooleanProperty``
     - ``BOOLEAN``
   * - ``DateProperty``, ``DateTimeFormatProperty``, ``JSONProperty``
     - ``STRING`` (stored as text)
   * - ``DateTimeProperty``
     - ``FLOAT`` (unix epoch)
   * - ``DateTimeNeo4jFormatProperty``
     - ``ANY`` (zoned or local datetime, depending on the value)
   * - ``PointProperty``
     - ``POINT``
   * - ``ArrayProperty(base)``
     - ``LIST<base type>``, or ``LIST<ANY>`` without a base
   * - Any other property
     - ``ANY``

Types describe what neomodel actually stores in Neo4j. That is why a
``DateProperty`` is a ``STRING`` and not a ``DATE``.

* ``required=True`` sets ``must_exist: true``. neomodel checks this in your
  application, but tools that create the schema from the document may add an
  existence constraint for it.
* ``help_text`` becomes the ``description``.
* An ``AliasProperty`` is listed in the ``aliases`` of the property it points to.
* ``choices`` become ``one_of``, using the choice keys.
* ``RegexProperty`` and ``EmailProperty`` set ``pattern``.

Constraints and indexes
-----------------------

The export lists the same constraints and indexes as
``neomodel_install_labels``, with the same names:

* ``unique_index=True`` gives a ``UNIQUE`` constraint, ``constraint_unique_<label>_<property>``.
* ``index=True`` gives a ``RANGE`` index, ``index_<label>_<property>``.
* ``fulltext_index`` gives a ``FULLTEXT`` index with its analyzer and
  ``eventually_consistent`` options.
* ``vector_index`` gives a ``VECTOR`` index with its dimensions and similarity
  function.

Relationship properties work the same way, using the relationship type in
place of the label. Relationship constraints and indexes apply to the whole
type, so each one is listed only once, even if the type links several node pairs.

Relationships
-------------

Each relationship definition becomes a ``relationships`` entry going from the
start node to the end node. The direction comes from ``RelationshipTo`` or
``RelationshipFrom``. If the same relationship is declared on both ends (a
``RelationshipTo`` on one class and the matching ``RelationshipFrom`` on the
other), it is exported once. The properties of its ``model`` (a
``StructuredRel``) become the relationship's properties.

Cardinality limits how many relationships each node of the declaring class can
have. The limit is set on that class's end of the relationship:

==================  ========================
Cardinality         Count on declaring end
==================  ========================
``ZeroOrMore``      none
``ZeroOrOne``       ``max_count: 1``
``OneOrMore``       ``min_count: 1``
``One``             ``count: 1``
==================  ========================

A relationship that a subclass inherits from another exported node class is not
exported again. Nodes of the subclass also carry the parent's label, so the
parent's entry covers them. This also applies when the parent itself gets the
relationship from an abstract class or a plain Python mixin; those are not
exported, so each topmost exported class that uses them has its own entry. If
the target class is not part of the export, the target end uses ``label``
instead of ``node``.

.. note::

    The spec has no undirected relationships. An undirected ``Relationship``
    is exported going from the declaring class to its target, marked with
    ``extensions.custom.neomodel.direction: EITHER``, and a warning is shown.

neomodel-specific metadata
--------------------------

Some neomodel details have no place in the spec: the Python class, the
cardinality and ``exclusion_group`` of each relationship declaration,
``max_length``, choice labels, defaults, the ``DateTimeFormatProperty`` format
and the point CRS. These go under ``extensions.custom.neomodel``, the spec's
place for tool-specific data, so the document stays valid. Use
``--no-custom`` or ``include_custom=False`` to leave them out.
