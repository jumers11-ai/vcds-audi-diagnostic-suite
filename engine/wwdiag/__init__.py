"""WWDIAG diagnostic engine.

Layers (bottom to top): comm -> protocols -> diagnostics -> rpc.
Cross-cutting: core (errors, safety, events, cancellation, context), data, files, logs.
"""

__version__ = "0.1.0"
PROTOCOL_VERSION = 1
