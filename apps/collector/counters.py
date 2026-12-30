"""Guards for endlessh counters that reset when endlessh restarts.

endlessh_client_trapped_time_seconds and endlessh_client_open_count are
per-IP counters kept in endlessh's memory. A restart sets them back to 0,
and the sync takes the latest value via Flux last(). Without a guard a
caught bot would lose its accumulated time and its fish would shrink
(e.g. a whale turning back into a minnow).
"""


def keep_highest(stored: float | int | None, latest: float | int | None) -> float | int:
    """Never let a synced counter go below the value already stored.

    A lower Influx value means the counter was reset; the stored value is kept.
    Known limit: time a bot spends trapped after the reset is only counted once
    the new counter passes the stored value (under-count, never a shrink).
    """
    latest = latest or 0
    if stored is None:
        return latest
    return max(stored, latest)
