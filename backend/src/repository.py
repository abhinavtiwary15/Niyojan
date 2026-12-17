"""Repository protocol, DynamoDB low-level implementation, and InMemory implementation."""

from __future__ import annotations

import random
import threading
import time
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError

from domain.invariants import (
    DomainError,
    EventRecord,
    ProposalState,
    RoundState,
)


class TransactionConflictError(Exception):
    """Raised when a conditional transaction fails due to state/version/key condition."""


def _restore_response_numbers(value: Any) -> Any:
    """Restore the integer fields in a stored API response."""
    if isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise ValueError("Invalid numeric field in stored API response")
        return int(value)
    if isinstance(value, dict):
        return {key: _restore_response_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_restore_response_numbers(item) for item in value]
    return value


@dataclass
class IdempotencyRecord:
    round_id: str
    actor: str
    key: str
    fingerprint: str
    status_code: int
    body: dict[str, Any]
    ttl_epoch: int


class RoundRepository(Protocol):
    def get_state(self, round_id: str) -> RoundState | None: ...

    def get_proposal(self, round_id: str, proposal_id: str) -> ProposalState | None: ...

    def get_idempotency(
        self, round_id: str, actor: str, key: str
    ) -> IdempotencyRecord | None: ...

    def list_events(
        self, round_id: str, before_version: int | None, limit: int = 25
    ) -> tuple[list[EventRecord], int | None]: ...

    def create_round(
        self, state: RoundState, event: EventRecord
    ) -> tuple[bool, RoundState]: ...

    def save_proposal(
        self,
        round_id: str,
        expected_version: int,
        now_epoch: int,
        proposal: ProposalState,
        req_record: IdempotencyRecord,
    ) -> None: ...

    def commit_transition(
        self,
        expected_version: int,
        now_epoch: int,
        new_state: RoundState,
        event: EventRecord,
        req_record: IdempotencyRecord | None = None,
        updated_plan: ProposalState | None = None,
    ) -> None: ...


def _pk(round_id: str) -> str:
    return f"ROUND#{round_id}"


def _evt_sk(version: int) -> str:
    return f"EVT#{version:010d}"


def _plan_sk(proposal_id: str) -> str:
    return f"PLAN#{proposal_id}"


def _req_sk(actor: str, key: str) -> str:
    return f"REQ#{actor}#{key}"


class InMemoryRepository:
    """Thread-safe in-memory repository mirroring DynamoDB conditional transactions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._states: dict[str, RoundState] = {}
        self._proposals: dict[tuple[str, str], ProposalState] = {}
        self._events: dict[str, dict[int, EventRecord]] = {}
        self._idempotency: dict[tuple[str, str, str], IdempotencyRecord] = {}
        self._fail_next_commit: bool = False

    def inject_commit_failure(self) -> None:
        """Test helper: force the next transactional write to fail atomically."""
        with self._lock:
            self._fail_next_commit = True

    def get_state(self, round_id: str) -> RoundState | None:
        with self._lock:
            state = self._states.get(round_id)
            return deepcopy(state) if state is not None else None

    def get_proposal(self, round_id: str, proposal_id: str) -> ProposalState | None:
        with self._lock:
            plan = self._proposals.get((round_id, proposal_id))
            return deepcopy(plan) if plan is not None else None

    def get_idempotency(
        self, round_id: str, actor: str, key: str
    ) -> IdempotencyRecord | None:
        with self._lock:
            rec = self._idempotency.get((round_id, actor, key))
            return deepcopy(rec) if rec is not None else None

    def list_events(
        self, round_id: str, before_version: int | None, limit: int = 25
    ) -> tuple[list[EventRecord], int | None]:
        with self._lock:
            round_events = self._events.get(round_id, {})
            versions = sorted(round_events.keys(), reverse=True)
            if before_version is not None:
                versions = [v for v in versions if v < before_version]
            page_versions = versions[:limit]
            has_more = len(versions) > limit
            events = [deepcopy(round_events[v]) for v in page_versions]
            next_cursor = page_versions[-1] if has_more and page_versions else None
            return events, next_cursor

    def create_round(
        self, state: RoundState, event: EventRecord
    ) -> tuple[bool, RoundState]:
        with self._lock:
            if self._fail_next_commit:
                self._fail_next_commit = False
                raise TransactionConflictError("Injected transaction failure")
            existing = self._states.get(state.round_id)
            if existing is not None:
                return False, deepcopy(existing)
            self._states[state.round_id] = deepcopy(state)
            self._events.setdefault(state.round_id, {})[event.version] = deepcopy(event)
            return True, deepcopy(state)

    def save_proposal(
        self,
        round_id: str,
        expected_version: int,
        now_epoch: int,
        proposal: ProposalState,
        req_record: IdempotencyRecord,
    ) -> None:
        with self._lock:
            if self._fail_next_commit:
                self._fail_next_commit = False
                raise TransactionConflictError("Injected transaction failure")
            current = self._states.get(round_id)
            if current is None:
                raise TransactionConflictError("Round missing")
            if current.version != expected_version or current.ttl_epoch <= now_epoch:
                raise TransactionConflictError("Version or TTL condition failed")
            if (round_id, proposal.proposal_id) in self._proposals:
                raise TransactionConflictError("Proposal already exists")
            req_key = (req_record.round_id, req_record.actor, req_record.key)
            if req_key in self._idempotency:
                raise TransactionConflictError("Idempotency key already exists")

            self._proposals[(round_id, proposal.proposal_id)] = deepcopy(proposal)
            self._idempotency[req_key] = deepcopy(req_record)

    def commit_transition(
        self,
        expected_version: int,
        now_epoch: int,
        new_state: RoundState,
        event: EventRecord,
        req_record: IdempotencyRecord | None = None,
        updated_plan: ProposalState | None = None,
    ) -> None:
        with self._lock:
            if self._fail_next_commit:
                self._fail_next_commit = False
                raise TransactionConflictError("Injected transaction failure")
            current = self._states.get(new_state.round_id)
            if current is None:
                raise TransactionConflictError("Round missing")
            if current.version != expected_version or current.ttl_epoch <= now_epoch:
                raise TransactionConflictError("Version or TTL condition failed")

            round_events = self._events.setdefault(new_state.round_id, {})
            if event.version in round_events:
                raise TransactionConflictError("Event version already exists")

            if req_record is not None:
                req_key = (req_record.round_id, req_record.actor, req_record.key)
                if req_key in self._idempotency:
                    raise TransactionConflictError("Idempotency key already exists")

            if updated_plan is not None:
                plan_key = (new_state.round_id, updated_plan.proposal_id)
                existing_plan = self._proposals.get(plan_key)
                if (
                    existing_plan is None
                    or existing_plan.status != "PENDING"
                    or existing_plan.base_version != updated_plan.base_version
                ):
                    raise TransactionConflictError("Plan condition failed")

            # All conditions passed; apply atomically
            self._states[new_state.round_id] = deepcopy(new_state)
            round_events[event.version] = deepcopy(event)
            if req_record is not None:
                req_key = (req_record.round_id, req_record.actor, req_record.key)
                self._idempotency[req_key] = deepcopy(req_record)
            if updated_plan is not None:
                self._proposals[(new_state.round_id, updated_plan.proposal_id)] = deepcopy(
                    updated_plan
                )


class DynamoDBRepository:
    """Low-level boto3 DynamoDB single-table repository."""

    MAX_RETRIES = 3
    DEFAULT_BOTO_CONFIG = Config(
        connect_timeout=1.5,
        read_timeout=2.0,
        retries={"max_attempts": 1, "mode": "standard"},
    )

    def __init__(self, table_name: str, client: Any = None) -> None:
        self._table_name = table_name
        self._client = client or boto3.client("dynamodb", config=self.DEFAULT_BOTO_CONFIG)
        self._ser = TypeSerializer()
        self._deser = TypeDeserializer()

    def _to_av(self, item: dict[str, Any]) -> dict[str, Any]:
        return {k: self._ser.serialize(v) for k, v in item.items()}

    def _from_av(self, av_item: dict[str, Any]) -> dict[str, Any]:
        return {k: self._deser.deserialize(v) for k, v in av_item.items()}

    def _transact_write_with_retries(self, items: list[dict[str, Any]]) -> None:
        for attempt in range(self.MAX_RETRIES + 1):
            try:
                self._client.transact_write_items(TransactItems=items)
                return
            except ClientError as exc:
                err_code = exc.response.get("Error", {}).get("Code", "")
                if err_code == "TransactionCanceledException":
                    reasons = exc.response.get("CancellationReasons", [])
                    codes = [r.get("Code", "") for r in reasons]
                    if "TransactionConflict" in codes and attempt < self.MAX_RETRIES:
                        time.sleep(random.uniform(0.015, 0.05) * (attempt + 1))
                        continue
                    if "ConditionalCheckFailed" in codes:
                        raise TransactionConflictError("Conditional check failed") from exc
                    if "TransactionConflict" in codes:
                        raise DomainError(
                            503,
                            "BUSY",
                            "Service is busy due to concurrent updates. Please retry.",
                        ) from exc
                    raise
                if err_code in (
                    "ProvisionedThroughputExceededException",
                    "ThrottlingException",
                    "InternalServerError",
                    "RequestLimitExceeded",
                ):
                    if attempt < self.MAX_RETRIES:
                        time.sleep(random.uniform(0.02, 0.06) * (attempt + 1))
                        continue
                    raise DomainError(
                        503,
                        "BUSY",
                        "Service is temporarily busy. Please retry with the same key.",
                    ) from exc
                raise

    def get_state(self, round_id: str) -> RoundState | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key={"PK": {"S": _pk(round_id)}, "SK": {"S": "STATE"}},
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        if not raw:
            return None
        data = self._from_av(raw)
        return RoundState.from_dict(data)

    def get_proposal(self, round_id: str, proposal_id: str) -> ProposalState | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key={"PK": {"S": _pk(round_id)}, "SK": {"S": _plan_sk(proposal_id)}},
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        if not raw:
            return None
        return ProposalState.from_dict(self._from_av(raw))

    def get_idempotency(
        self, round_id: str, actor: str, key: str
    ) -> IdempotencyRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key={"PK": {"S": _pk(round_id)}, "SK": {"S": _req_sk(actor, key)}},
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        if not raw:
            return None
        data = self._from_av(raw)
        return IdempotencyRecord(
            round_id=data["roundId"],
            actor=data["actor"],
            key=data["key"],
            fingerprint=data["fingerprint"],
            status_code=int(data["statusCode"]),
            body=_restore_response_numbers(data["body"]),
            ttl_epoch=int(data["ttlEpoch"]),
        )

    def list_events(
        self, round_id: str, before_version: int | None, limit: int = 25
    ) -> tuple[list[EventRecord], int | None]:
        query_kwargs: dict[str, Any] = {
            "TableName": self._table_name,
            "ConsistentRead": True,
            "ScanIndexForward": False,
            "Limit": limit + 1,
        }
        if before_version is not None:
            query_kwargs["KeyConditionExpression"] = "PK = :pk AND SK BETWEEN :sk_min AND :sk_max"
            query_kwargs["ExpressionAttributeValues"] = {
                ":pk": {"S": _pk(round_id)},
                ":sk_min": {"S": "EVT#0000000000"},
                ":sk_max": {"S": _evt_sk(before_version - 1) if before_version > 0 else "EVT#"},
            }
            if before_version <= 0:
                return [], None
        else:
            query_kwargs["KeyConditionExpression"] = "PK = :pk AND begins_with(SK, :prefix)"
            query_kwargs["ExpressionAttributeValues"] = {
                ":pk": {"S": _pk(round_id)},
                ":prefix": {"S": "EVT#"},
            }

        resp = self._client.query(**query_kwargs)
        items = resp.get("Items", [])
        has_more = len(items) > limit
        page_items = items[:limit]

        events: list[EventRecord] = []
        for raw in page_items:
            d = self._from_av(raw)
            events.append(
                EventRecord(
                    event_id=d["eventId"],
                    version=int(d["version"]),
                    at=d["at"],
                    actor=d["actor"],
                    kind=d["kind"],
                    subject=d["subject"],
                    details=d["details"],
                    stock={k: int(v) for k, v in d["stock"].items()},
                    movements=[
                        {
                            "action": m["action"],
                            "site": m["site"],
                            "units": int(m["units"]),
                            "availableAfter": int(m["availableAfter"]),
                        }
                        for m in d["movements"]
                    ]
                    if "movements" in d and d["movements"] is not None
                    else None,
                )
            )
        next_cursor = events[-1].version if has_more and events else None
        return events, next_cursor

    def create_round(
        self, state: RoundState, event: EventRecord
    ) -> tuple[bool, RoundState]:
        state_item = state.to_dict()
        state_item["PK"] = _pk(state.round_id)
        state_item["SK"] = "STATE"

        evt_item = event.to_dict()
        evt_item["PK"] = _pk(state.round_id)
        evt_item["SK"] = _evt_sk(event.version)
        evt_item["ttlEpoch"] = state.ttl_epoch

        try:
            self._transact_write_with_retries(
                [
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": self._to_av(state_item),
                            "ConditionExpression": "attribute_not_exists(PK)",
                        }
                    },
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": self._to_av(evt_item),
                            "ConditionExpression": "attribute_not_exists(PK)",
                        }
                    },
                ]
            )
            return True, state
        except TransactionConflictError:
            existing = self.get_state(state.round_id)
            if existing is None:
                raise DomainError(503, "BUSY", "Round creation conflict; please retry.")
            return False, existing

    def save_proposal(
        self,
        round_id: str,
        expected_version: int,
        now_epoch: int,
        proposal: ProposalState,
        req_record: IdempotencyRecord,
    ) -> None:
        plan_item = proposal.to_dict()
        plan_item["PK"] = _pk(round_id)
        plan_item["SK"] = _plan_sk(proposal.proposal_id)

        req_item = {
            "PK": _pk(round_id),
            "SK": _req_sk(req_record.actor, req_record.key),
            "roundId": req_record.round_id,
            "actor": req_record.actor,
            "key": req_record.key,
            "fingerprint": req_record.fingerprint,
            "statusCode": req_record.status_code,
            "body": req_record.body,
            "ttlEpoch": req_record.ttl_epoch,
        }

        self._transact_write_with_retries(
            [
                {
                    "ConditionCheck": {
                        "TableName": self._table_name,
                        "Key": {"PK": {"S": _pk(round_id)}, "SK": {"S": "STATE"}},
                        "ConditionExpression": "version = :v AND ttlEpoch > :now_epoch",
                        "ExpressionAttributeValues": {
                            ":v": {"N": str(expected_version)},
                            ":now_epoch": {"N": str(now_epoch)},
                        },
                    }
                },
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(plan_item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(req_item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
            ]
        )

    def commit_transition(
        self,
        expected_version: int,
        now_epoch: int,
        new_state: RoundState,
        event: EventRecord,
        req_record: IdempotencyRecord | None = None,
        updated_plan: ProposalState | None = None,
    ) -> None:
        state_item = new_state.to_dict()
        state_item["PK"] = _pk(new_state.round_id)
        state_item["SK"] = "STATE"

        evt_item = event.to_dict()
        evt_item["PK"] = _pk(new_state.round_id)
        evt_item["SK"] = _evt_sk(event.version)
        evt_item["ttlEpoch"] = new_state.ttl_epoch

        tx_items: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(state_item),
                    "ConditionExpression": "version = :v AND ttlEpoch > :now_epoch",
                    "ExpressionAttributeValues": {
                        ":v": {"N": str(expected_version)},
                        ":now_epoch": {"N": str(now_epoch)},
                    },
                }
            },
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(evt_item),
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            },
        ]

        if req_record is not None:
            req_item = {
                "PK": _pk(new_state.round_id),
                "SK": _req_sk(req_record.actor, req_record.key),
                "roundId": req_record.round_id,
                "actor": req_record.actor,
                "key": req_record.key,
                "fingerprint": req_record.fingerprint,
                "statusCode": req_record.status_code,
                "body": req_record.body,
                "ttlEpoch": req_record.ttl_epoch,
            }
            tx_items.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(req_item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            )

        if updated_plan is not None:
            plan_item = updated_plan.to_dict()
            plan_item["PK"] = _pk(new_state.round_id)
            plan_item["SK"] = _plan_sk(updated_plan.proposal_id)
            tx_items.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(plan_item),
                        "ConditionExpression": "#st = :pending AND baseVersion = :base_ver",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": {
                            ":pending": {"S": "PENDING"},
                            ":base_ver": {"N": str(updated_plan.base_version)},
                        },
                    }
                }
            )

        self._transact_write_with_retries(tx_items)
