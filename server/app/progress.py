"""Progress maths for the indexer snapshot. Pure: the caller supplies every number."""
import math
from collections.abc import Sequence

HISTORY_POINTS = 60


def snapshot(*, status: str, total_detected: int, total_valid: int, indexed: int, failed: int,
             active_seconds: float, batch_size: int, current_batch: int = 0,
             history: Sequence[dict] = (), last_error: str | None = None) -> dict:
    """`active_seconds` counts time in `running` only, so a pause does not drag the rate down."""
    processed = indexed + failed
    # percent counts failures too (a run with failures still ends at 100); the denominator is
    # total_valid, the records that were actually sent
    rate = indexed / active_seconds if active_seconds > 0 else 0.0
    return {
        "status": status,
        "total_detected": total_detected,
        "total_valid": total_valid,
        "indexed": indexed,
        "failed": failed,
        "percent": min(round(processed / total_valid * 100, 2), 100.0) if total_valid else 0.0,
        "docs_per_second": round(rate, 2),
        # no rate yet means no honest estimate: None, not infinity
        "eta_seconds": round(max(total_valid - processed, 0) / rate, 1) if rate else None,
        "current_batch": current_batch,
        "total_batches": math.ceil(total_valid / batch_size),
        "batch_size": batch_size,
        "elapsed_seconds": active_seconds,
        "throughput_history": list(history[-HISTORY_POINTS:]),
        "last_error": last_error,
    }


def throughput_point(prev_indexed: int, prev_t: float, indexed: int, t: float) -> dict:
    """Rate between two snapshots (not the running average, so a slowdown shows)."""
    dt = t - prev_t
    return {"t": t, "dps": round((indexed - prev_indexed) / dt, 2) if dt > 0 else 0}
