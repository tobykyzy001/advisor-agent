"""Research Hub Phase 2 多策略只读聚合与账本运行时（纯标准库）。"""

from .futures_adapter import read_futures, sandbox_futures, sync_futures
from .ledger_store import build_ledger, ledger_action, load_holdings_view
from .momentum_adapter import read_momentum, sandbox_momentum, sync_momentum
from .state import attach_phase2_state, builtin_phase2_state

__all__ = [
    "attach_phase2_state",
    "build_ledger",
    "builtin_phase2_state",
    "ledger_action",
    "load_holdings_view",
    "read_futures",
    "read_momentum",
    "sandbox_futures",
    "sandbox_momentum",
    "sync_futures",
    "sync_momentum",
]
