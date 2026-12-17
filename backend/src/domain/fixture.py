"""Round initialization: Night Hub 30-blanket demo fixture and custom rounds."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Callable

from models import CreateRequest, InitialDemo, InitialDesignV1, InitialDesignV3Kits
from domain.invariants import (
    DEFAULT_POLICY_WEIGHTS,
    EventRecord,
    LoadState,
    PACK_SIZES,
    PolicyConfig,
    RoundState,
    SiteState,
    validate_invariants,
)

ROUND_TTL_HOURS = 8


def format_utc_ms(dt: datetime) -> str:
    """Format a timezone-aware datetime as UTC RFC3339 with millisecond precision."""
    utc_dt = dt.astimezone(timezone.utc)
    ms = utc_dt.microsecond // 1000
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms:03d}Z"


def parse_utc_ms(value: str) -> datetime:
    """Parse UTC RFC3339 timestamp string into aware datetime."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def initialize_round(
    req: CreateRequest,
    creation_fingerprint: str,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
    *,
    ttl_hours: int = ROUND_TTL_HOURS,
) -> tuple[RoundState, EventRecord]:
    """Create initial RoundState and CREATE event for demo or custom round."""
    now = now_fn().astimezone(timezone.utc)
    raw_expires = now + timedelta(hours=ttl_hours)
    ttl_epoch = math.ceil(raw_expires.timestamp())
    expires_dt = datetime.fromtimestamp(ttl_epoch, tz=timezone.utc)
    expires_at = format_utc_ms(expires_dt)
    now_str = format_utc_ms(now)

    role_digests = {
        "coordinator": req.tokenHashes.coordinator,
        "v1": req.tokenHashes.v1,
        "v2": req.tokenHashes.v2,
    }

    if isinstance(req.initial, InitialDemo):
        t_a = format_utc_ms(now - timedelta(minutes=2))
        t_b = format_utc_ms(now - timedelta(minutes=1))
        t_c = now_str

        sites = {
            "A": SiteState(site="A", need=20, minimum=5, priority=1, confirmed_at=t_a, delivered=0),
            "B": SiteState(site="B", need=15, minimum=15, priority=1, confirmed_at=t_b, delivered=0),
            "C": SiteState(site="C", need=12, minimum=12, priority=2, confirmed_at=t_c, delivered=0),
        }
        load_a_id = uuid_fn()
        loads = {
            load_a_id: LoadState(
                load_id=load_a_id,
                site="A",
                status="OPEN",
                owner="none",
                revision=1,
                units=20,
                to_deliver=0,
                to_return=0,
            )
        }
        state = RoundState(
            round_id=req.roundId,
            schema_version=1,
            version=1,
            received=30,
            available=10,
            sites=sites,
            loads=loads,
            creation_fingerprint=creation_fingerprint,
            expires_at=expires_at,
            ttl_epoch=ttl_epoch,
            role_digests=role_digests,
        )
        details = "Seeded Night Hub demo round (30 blankets; A OPEN 20, B needs 15, C needs 12)."
    elif isinstance(req.initial, InitialDesignV1):
        t_a = format_utc_ms(now - timedelta(minutes=2))
        t_b = format_utc_ms(now - timedelta(minutes=1))

        sites = {
            "A": SiteState(site="A", need=20, minimum=5, priority=1, confirmed_at=t_a, delivered=0),
            "B": SiteState(site="B", need=15, minimum=15, priority=1, confirmed_at=t_b, delivered=0),
        }
        load_a_id = uuid_fn()
        loads = {
            load_a_id: LoadState(
                load_id=load_a_id,
                site="A",
                status="OPEN",
                owner="none",
                revision=1,
                units=20,
                to_deliver=0,
                to_return=0,
            )
        }
        state = RoundState(
            round_id=req.roundId,
            schema_version=1,
            version=1,
            received=30,
            available=10,
            sites=sites,
            loads=loads,
            creation_fingerprint=creation_fingerprint,
            expires_at=expires_at,
            ttl_epoch=ttl_epoch,
            role_digests=role_digests,
        )
        details = "Seeded V1 Night Round (30 blankets; Site A OPEN 20, Site B needs 15)."
    elif isinstance(req.initial, InitialDesignV3Kits):
        t_a = format_utc_ms(now - timedelta(minutes=2))
        t_b = format_utc_ms(now - timedelta(minutes=1))

        sites = {
            "A": SiteState(site="A", need=20, minimum=5, priority=1, confirmed_at=t_a, delivered=0),
            "B": SiteState(site="B", need=15, minimum=15, priority=1, confirmed_at=t_b, delivered=0),
        }
        load_a_id = uuid_fn()
        loads = {
            load_a_id: LoadState(
                load_id=load_a_id,
                site="A",
                status="OPEN",
                owner="none",
                revision=1,
                units=20,
                to_deliver=0,
                to_return=0,
            )
        }
        state = RoundState(
            round_id=req.roundId,
            schema_version=1,
            version=1,
            received=40,
            available=20,
            sites=sites,
            loads=loads,
            creation_fingerprint=creation_fingerprint,
            expires_at=expires_at,
            ttl_epoch=ttl_epoch,
            role_digests=role_digests,
            resource_type="hygiene_kits",
            pack_size=5,
        )
        details = "Seeded V3 hygiene-kit round (40 kits, pack size 5; Site A OPEN 20, Site B needs 15)."
    else:
        sites = {
            s.site: SiteState(
                site=s.site,
                need=s.need,
                minimum=s.minimum,
                priority=s.priority,
                confirmed_at=now_str,
                delivered=0,
            )
            for s in req.initial.sites
        }
        if req.initial.policy is not None:
            w = req.initial.policy.weights
            weights = (
                {"1": w.p1, "2": w.p2, "3": w.p3}
                if w is not None
                else dict(DEFAULT_POLICY_WEIGHTS)
            )
            policy = PolicyConfig(
                capacity=req.initial.policy.capacity,
                weights=weights,
            )
        else:
            policy = PolicyConfig()

        resource_type = req.initial.resourceType or "blankets"
        pack_size = PACK_SIZES[resource_type]

        state = RoundState(
            round_id=req.roundId,
            schema_version=1,
            version=1,
            received=req.initial.received,
            available=req.initial.received,
            sites=sites,
            loads={},
            creation_fingerprint=creation_fingerprint,
            expires_at=expires_at,
            ttl_epoch=ttl_epoch,
            role_digests=role_digests,
            policy=policy,
            resource_type=resource_type,
            pack_size=pack_size,
        )
        details = f"Created custom round ({req.initial.received} units, {len(sites)} sites)."

    stock = validate_invariants(state)
    event = EventRecord(
        event_id=uuid_fn(),
        version=1,
        at=now_str,
        actor="coordinator",
        kind="CREATE",
        subject=f"round:{req.roundId}",
        details=details,
        stock=stock,
    )
    return state, event
