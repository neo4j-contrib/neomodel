======================
Neomodel documentation
======================

An Object Graph Mapper (OGM) for the Neo4j_ graph database, built on the awesome neo4j_driver_

- Familiar Django model style definitions.
- Powerful query API.
- Enforce your schema through cardinality restrictions.
- Full transaction support.
- Thread safe.
- Async support.
- pre/post save/delete hooks.
- Django integration via django_neomodel_

.. _neo4j: https://www.neo4j.org
.. _neo4j_driver: https://github.com/neo4j/neo4j-python-driver
.. _django_neomodel: https://github.com/neo4j-contrib/django-neomodel

Requirements
============

For releases 5.x :

- Python 3.7+
- neo4j 5.x, 4.4 (LTS)

For releases 4.x :

- Python 3.7 -> 3.10
- Neo4j 4.x (including 4.4 LTS for neomodel version 4.0.10)

Installation
============

Install from pypi (recommended)::

    $ pip install neomodel

To install from github::

    $ pip install git+git://github.com/neo4j-contrib/neomodel.git@HEAD#egg=neomodel-dev

.. attention::

    **New in 7.1**

    - **Interactive model diagrams**: ``neomodel_generate_diagram`` can draw your models as a single HTML page that works offline. See :ref:`diagram`.
    - **Ontology export**: ``neomodel_generate_ontology`` exports your models as a Neo4j Ontology Graph Specification document, in JSON or YAML. See :ref:`ontology`.
    - **Cypher 25 semantic search**: vector and full-text filters use the Cypher 25 ``SEARCH`` clause when the server supports it, with no code changes. See :ref:`Semantic Indexes`.

    **Breaking changes in 7.1**

    - Vector and full-text filters now always return the similarity score as the last element of each result tuple, including when combined with relationship filters.
    - Spatial properties require Shapely 2.0 or later. See :ref:`spatial_properties`.

    **New in 7.0**

    - **Full typing support**: node sets are generic over their node class, and instance properties resolve to their Python values, so ``MyNode.nodes.get()`` and ``node.some_property`` are correctly typed in IDEs and type checkers.
    - **Django-style bulk operations** on the node set: ``MyNode.nodes.bulk_create()``, ``bulk_create_or_update()``, ``bulk_get_or_create()`` and ``bulk_save()``. See :ref:`batch`.
    - **Mutually exclusive relationships**, with the ``exclusion_group`` parameter. See :doc:`relationships`.
    - **Array membership filters** for ``ArrayProperty``: ``includes``, ``includes_all`` and ``includes_any``. See :ref:`Filtering and ordering`.
    - **Optional Pydantic bridge**, to generate Pydantic v2 models from node classes and convert between them. See :ref:`pydantic`.
    - **Lazy node-class discovery**: redefining a class, for example on a hot reload, now always works. See :ref:`automatic_class_resolution`.

    **Breaking changes in 7.0**

    - ``RelationshipManager.match()`` and ``Traversal.match()`` now return a ``NodeSet`` instead of a ``Traversal``, which gives access to the full query API (``get``, ``first``, ``filter``, ``order_by``...).
    - ``config.DATABASE_URL`` no longer defaults to ``bolt://neo4j:foobarbaz@localhost:7687``. Configure a connection explicitly, otherwise running a query raises an error. See :ref:`configuration_options_doc`.

    **Deprecated in 7.0**

    - ``create()``, ``create_or_update()`` and ``get_or_create()`` on the node class are replaced by the bulk operations above, and will be removed in 8.0.
    - ``config.allow_reload`` is no longer needed. See :ref:`allowing_class_reloading`.

    For all versions, see the `Changelog <https://github.com/neo4j-contrib/neomodel/blob/master/Changelog>`_.


Contents
========

.. toctree::
   :maxdepth: 2

   getting_started
   relationships
   properties
   spatial_properties
   schema_management
   filtering_ordering
   traversal
   advanced_query_operations
   semantic_indexes
   cypher
   transactions
   hooks
   batch
   pydantic
   diagram
   ontology
   configuration
   extending
   module_documentation
   module_documentation_sync
   module_documentation_async

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
