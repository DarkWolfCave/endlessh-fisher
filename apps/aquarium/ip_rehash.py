"""Recompute CaughtBot.ip_hash from the stored ip_address.

Used by migration 0009 (plain SHA-256 -> keyed HMAC) and by the
``rehash_ips`` management command (after a SECRET_KEY change). Hashes are a
1:1 function of the IP, so distinct counts (unique_ips) stay the same.
"""

from collections.abc import Callable


def rehash_caught_bots(model, hasher: Callable[[str], str], batch_size: int = 2000) -> int:
    """Rewrite ip_hash of every row with hasher(ip_address). Returns rows changed."""
    changed = 0
    batch = []
    qs = model.objects.only("pk", "ip_address", "ip_hash").order_by("pk")
    for bot in qs.iterator(chunk_size=batch_size):
        new_hash = hasher(str(bot.ip_address))
        if bot.ip_hash != new_hash:
            bot.ip_hash = new_hash
            batch.append(bot)
        if len(batch) >= batch_size:
            model.objects.bulk_update(batch, ["ip_hash"])
            changed += len(batch)
            batch = []
    if batch:
        model.objects.bulk_update(batch, ["ip_hash"])
        changed += len(batch)
    return changed
