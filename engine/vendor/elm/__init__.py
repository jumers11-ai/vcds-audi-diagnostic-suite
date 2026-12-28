"""Packaging glue added by WWDIAG — not part of the upstream ELM327-emulator release.

The imported repository contained the emulator's modules flattened into ``obd/`` without
``__init__.py``, ``__version__.py``, ``__main__.py`` and ``plugins/``; run as shipped it fails with
``No module named 'obd.__version__'``.  With these four small files the *unchanged* upstream modules
(``elm.py``, ``interpreter.py``, ``obd_message.py``, ``plugins/task_ecu_11F1.py``) run as package ``elm``.

The interpreter (interactive shell) is deliberately NOT imported here: it needs python-daemon and
lockfile, which library use does not.  ``python -m elm`` still works and imports it lazily.
"""

from .elm import EcuTasks, Elm, Tasks  # noqa: F401
