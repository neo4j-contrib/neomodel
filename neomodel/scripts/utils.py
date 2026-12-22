import sys
from importlib import import_module
from os import path


def load_python_module_or_file(name):
    """
    Imports an existing python module or file into the current workspace.

    In both cases, *the resource must exist*.

    :param name: A string that refers either to a Python module or a source coe
                 file to load in the current workspace.
    :type name: str
    """
    # Is a file
    if name.lower().endswith(".py"):
        basedir = path.dirname(path.abspath(name))
        # Add base directory to pythonpath
        sys.path.append(basedir)
        module_name = path.basename(name)[:-3]

    else:  # A module
        # Add current directory to pythonpath
        sys.path.append(path.abspath(path.curdir))

        module_name = name

    if module_name.startswith("."):
        pkg = module_name.split(".")[1]
    else:
        pkg = None

    import_module(module_name, package=pkg)
    print(f"Loaded {name}")


def recursive_list_classes(cls, exclude_list=None):
    """
    Return every subclass of ``cls``, at any depth: direct subclasses first.

    Classes in ``exclude_list`` are left out, but their own subclasses are not.
    """
    exclude_list = exclude_list or []
    found = []
    # Depth-first, without recursion: each class lists its direct subclasses,
    # then each of those is expanded in turn.
    todo = [cls]
    while todo:
        subclasses = todo.pop().__subclasses__()
        found += [s for s in subclasses if s not in exclude_list]
        todo += reversed(subclasses)
    return found
