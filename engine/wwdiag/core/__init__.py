"""Cross-cutting building blocks: errors, safety, events, cancellation, context."""

from .cancel import CancelToken, OperationCancelled
from .errors import StructuredError, WwdiagError, from_exception
from .events import EventBus
from .safety import OperationSafety, SafetyGate, classify_kwp1281, classify_obd, classify_uds

__all__ = [
    "CancelToken", "OperationCancelled", "StructuredError", "WwdiagError", "from_exception",
    "EventBus", "OperationSafety", "SafetyGate", "classify_kwp1281", "classify_obd", "classify_uds",
]
