"""Base class expected by the imported python-udsoncan test file.

The upstream project keeps this helper outside the released package, and the repository snapshot did not
include it, which made `test_connection.py` fail at import. It is a plain `unittest.TestCase` subclass;
the test file only subclasses it and calls `UdsTest.__init__`. Shim written for WWDIAG (MIT-compatible, trivial).
"""

import unittest


class UdsTest(unittest.TestCase):
    def __init__(self, *args, **kwargs):
        unittest.TestCase.__init__(self, *args, **kwargs)
