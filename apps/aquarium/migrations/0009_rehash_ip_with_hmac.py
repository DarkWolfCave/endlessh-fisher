"""Replace plain SHA-256 IP hashes with keyed HMAC hashes (security fix).

A plain SHA-256 of an IPv4 address is reversible by trying all addresses.
The new hash is keyed with a sub-key of SECRET_KEY. Raw IPs are stored in
ip_address, so every hash is recomputed (no data loss). Counts such as
unique_ips do not change: the mapping IP -> hash stays one-to-one.
Reverse: back to plain SHA-256, so a rollback keeps "same IP" lookups working.
"""

import hashlib

from django.db import migrations


def forwards(apps, schema_editor):
    from apps.aquarium.ip_rehash import rehash_caught_bots
    from apps.core.security import hash_ip

    rehash_caught_bots(apps.get_model("aquarium", "CaughtBot"), hash_ip)


def backwards(apps, schema_editor):
    from apps.aquarium.ip_rehash import rehash_caught_bots

    rehash_caught_bots(
        apps.get_model("aquarium", "CaughtBot"),
        lambda ip: hashlib.sha256(ip.encode()).hexdigest(),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("aquarium", "0008_extend_geohash_max_length"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
