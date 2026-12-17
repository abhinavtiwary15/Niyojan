"""Strict Pydantic v2 models matching Niyojan.openapi.json."""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

SITE_PATTERN = re.compile(r"^[A-Z][A-Z0-9]{0,7}$")
SHA256_HEX_PATTERN = re.compile(r"^[a-f0-9]{64}$")
UTC_MS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def validate_uuid4(value: str) -> str:
    """Validate that value is a canonical UUID v4 string."""
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("Must be a 36-character UUID v4 string")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise ValueError("Invalid UUID format") from exc
    if parsed.version != 4 or str(parsed) != value.lower():
        raise ValueError("Must be a valid UUID v4")
    return value.lower()


def validate_site_code(value: str) -> str:
    """Validate site code matches ^[A-Z][A-Z0-9]{0,7}$."""
    if not isinstance(value, str) or not SITE_PATTERN.match(value):
        raise ValueError("Site code must match ^[A-Z][A-Z0-9]{0,7}$")
    return value


def validate_sha256_hex(value: str) -> str:
    """Validate lowercase 64-char SHA-256 hex digest."""
    if not isinstance(value, str) or not SHA256_HEX_PATTERN.match(value):
        raise ValueError("Digest must be 64 lowercase hex characters")
    return value


def validate_utc_ms(value: str) -> str:
    """Validate UTC RFC3339 timestamp with milliseconds."""
    if not isinstance(value, str) or not UTC_MS_PATTERN.match(value):
        raise ValueError("Timestamp must be UTC RFC3339 with milliseconds (Z)")
    return value


UuidStr = Annotated[str, AfterValidator(validate_uuid4)]
SiteCode = Annotated[str, AfterValidator(validate_site_code)]
Sha256Hex = Annotated[str, AfterValidator(validate_sha256_hex)]
UtcMsStr = Annotated[str, AfterValidator(validate_utc_ms)]

Int0To9999 = Annotated[int, Field(ge=0, le=9999)]
Int1To9999 = Annotated[int, Field(ge=1, le=9999)]
Int1To100 = Annotated[int, Field(ge=1, le=100)]
Int1To3 = Annotated[int, Field(ge=1, le=3)]
IntVersion = Annotated[int, Field(ge=0, le=2147483647)]

Actor = Literal["coordinator", "v1", "v2"]
LoadStatus = Literal["OPEN", "CLAIMED", "OUT", "RETURN_DUE", "CLOSED", "CANCELLED"]
LoadOwner = Literal["none", "v1", "v2"]
ProposalReason = Literal[
    "RELEASE", "ALLOCATE", "HELD", "IN_TRANSIT", "UNCHANGED", "PARTIAL"
]
ProposalBlocker = Literal[
    "CAPACITY",
    "LOW_STOCK",
    "BELOW_MINIMUM",
    "CAPACITY_BELOW_MINIMUM",
    "PACK_SIZE_PREVENTS_ALLOCATION",
    "IN_TRANSIT",
]
ResourceType = Literal["blankets", "hygiene_kits"]
EventKind = Literal[
    "CREATE", "EDIT", "APPROVE", "CLAIM", "PICKUP", "DELIVER", "RETURN", "ACK_INSTRUCTION"
]


class StrictModel(BaseModel):
    """Base model enforcing strict types and forbidding extra fields."""

    model_config = ConfigDict(strict=True, extra="forbid")


class PolicyWeights(StrictModel):
    p1: Int1To100 = Field(alias="1")
    p2: Int1To100 = Field(alias="2")
    p3: Int1To100 = Field(alias="3")


class PolicyInput(StrictModel):
    capacity: Optional[Int1To9999] = None
    weights: Optional[PolicyWeights] = None

    @field_validator("weights", mode="before")
    @classmethod
    def reject_null_weights(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("weights must not be null")
        return v


class PolicyModel(StrictModel):
    capacity: Optional[Int1To9999]
    weights: PolicyWeights


class SiteInput(StrictModel):
    site: SiteCode
    need: Int0To9999
    minimum: Int1To9999
    priority: Int1To3


class TokenHashes(StrictModel):
    coordinator: Sha256Hex
    v1: Sha256Hex
    v2: Sha256Hex

    @model_validator(mode="after")
    def ensure_distinct(self) -> "TokenHashes":
        if len({self.coordinator, self.v1, self.v2}) != 3:
            raise ValueError("Role token hashes must be distinct")
        return self


class InitialDemo(StrictModel):
    mode: Literal["demo"]


class InitialDesignV1(StrictModel):
    mode: Literal["design_v1"]


class InitialDesignV3Kits(StrictModel):
    mode: Literal["design_v3_kits"]


class InitialCustom(StrictModel):
    mode: Literal["custom"]
    received: Int0To9999
    sites: list[SiteInput] = Field(min_length=1, max_length=12)
    policy: Optional[PolicyInput] = None
    resourceType: Optional[ResourceType] = None

    @field_validator("resourceType", mode="before")
    @classmethod
    def reject_null_resource_type(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("resourceType must not be null")
        return v

    @model_validator(mode="after")
    def ensure_unique_sites(self) -> "InitialCustom":
        codes = [s.site for s in self.sites]
        if len(codes) != len(set(codes)):
            raise ValueError("Duplicate site codes are not allowed")
        return self


class CreateRequest(StrictModel):
    roundId: UuidStr
    tokenHashes: TokenHashes
    initial: Union[InitialDemo, InitialDesignV1, InitialDesignV3Kits, InitialCustom] = Field(
        discriminator="mode"
    )


class CreatedResponse(StrictModel):
    roundId: UuidStr
    expiresAt: UtcMsStr


class LoadModel(StrictModel):
    loadId: UuidStr
    site: SiteCode
    status: LoadStatus
    owner: LoadOwner
    revision: IntVersion
    units: Int0To9999
    toDeliver: Int0To9999
    toReturn: Int0To9999
    instructionRevision: Optional[IntVersion] = None
    acknowledgedRevision: Optional[IntVersion] = None
    acknowledgedBy: Optional[Literal["v1", "v2"]] = None
    acknowledgedAt: Optional[UtcMsStr] = None


class StockModel(StrictModel):
    received: Int0To9999
    available: Int0To9999
    reserved: Int0To9999
    inTransit: Int0To9999
    delivered: Int0To9999


class SnapshotSite(StrictModel):
    site: SiteCode
    need: Int0To9999
    minimum: Int1To9999
    priority: Int1To3
    confirmedAt: UtcMsStr
    delivered: Int0To9999


class SnapshotResponse(StrictModel):
    roundId: UuidStr
    actor: Actor
    version: IntVersion
    expiresAt: UtcMsStr
    simulated: Literal[True] = True
    stock: StockModel
    sites: list[SnapshotSite]
    loads: list[LoadModel]
    policy: PolicyModel
    resourceType: ResourceType
    packSize: Literal[1, 5]


class VersionRequest(StrictModel):
    version: IntVersion


class EditRequest(StrictModel):
    version: IntVersion
    need: Int0To9999


class ProposalChange(StrictModel):
    site: SiteCode
    before: Int0To9999
    after: Int0To9999
    remaining: Int0To9999
    shortBy: Int0To9999
    reason: ProposalReason
    blockers: list[ProposalBlocker] = Field(default_factory=list)


class ProposalResponse(StrictModel):
    proposalId: UuidStr
    baseVersion: IntVersion
    availableAfter: Int0To9999
    changes: list[ProposalChange]


class ActionRequest(StrictModel):
    revision: IntVersion


class ReceiptResponse(StrictModel):
    eventId: UuidStr
    version: IntVersion


MovementAction = Literal["RELEASE", "RESERVE"]


class MovementModel(StrictModel):
    action: MovementAction
    site: SiteCode
    units: Int1To9999
    availableAfter: Int0To9999


class EventModel(StrictModel):
    eventId: UuidStr
    version: IntVersion
    at: UtcMsStr
    actor: Actor
    kind: EventKind
    subject: str
    details: str = Field(max_length=2000)
    stock: StockModel
    movements: Optional[list[MovementModel]] = None


class EventsResponse(StrictModel):
    events: list[EventModel]
    nextBeforeVersion: Optional[IntVersion] = None


class ErrorResponse(StrictModel):
    code: str
    message: str
    requestId: str
