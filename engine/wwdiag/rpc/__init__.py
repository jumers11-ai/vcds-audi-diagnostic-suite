"""Application boundary: JSON-RPC 2.0 over stdio (NDJSON) between the desktop UI and the engine."""

from .app import EngineApp
from .server import RpcServer

__all__ = ["EngineApp", "RpcServer"]
