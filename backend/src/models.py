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


OrgRole = Literal["organizer", "coordinator", "intake", "shelter", "volunteer"]
OrgMemberStatus = Literal["ACTIVE", "REMOVED"]


class CreateOrgWorkspaceRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100)


class CreateOrgInviteRequest(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    role: OrgRole
    locationIds: list[str] = Field(default_factory=list, max_length=25)
    shelterId: Optional[str] = Field(default=None, max_length=64)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[1]:
            raise ValueError("Invalid email address")
        return cleaned


class AcceptOrgInviteRequest(StrictModel):
    inviteToken: str = Field(min_length=16, max_length=256)


class UpdateOrgMemberRequest(StrictModel):
    role: Optional[OrgRole] = None
    status: Optional[OrgMemberStatus] = None
    locationIds: Optional[list[str]] = Field(default=None, max_length=25)
    shelterId: Optional[str] = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def ensure_any_field(self) -> "UpdateOrgMemberRequest":
        if (
            self.role is None
            and self.status is None
            and self.locationIds is None
            and "shelterId" not in self.model_fields_set
        ):
            raise ValueError("At least one field must be provided")
        return self


OrgLocationType = Literal["hub", "shelter"]
OrgVariant = Literal["blanket", "jacket:S", "jacket:M", "jacket:L", "hygiene_kit:pack5"]
OrgIntakeCondition = Literal["new", "good", "damaged"]
OrgUrgency = Literal["low", "normal", "high", "critical"]
OrgRequestStatus = Literal["OPEN", "CLOSED"]
OrgTripStatus = Literal[
    "RESERVED",
    "OPEN",
    "CLAIMED",
    "IN_TRANSIT",
    "RETURN_DUE",
    "DELIVERED_PENDING_RECEIPT",
    "DISPUTED_PENDING_RECONCILIATION",
    "CLOSED",
    "COMPLETED",
    "CANCELLED",
]


class CreateOrgLocationRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100)
    type: OrgLocationType
    openHours: str = Field(min_length=1, max_length=120)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)


class OrgIntakeRequest(StrictModel):
    variant: OrgVariant
    quantity: Int1To9999
    condition: OrgIntakeCondition
    notes: Optional[str] = Field(default=None, max_length=500)


class OrgRequestLineInput(StrictModel):
    variant: OrgVariant
    requested: Int0To9999


class CreateOrgRequestPayload(StrictModel):
    shelterId: UuidStr
    urgency: OrgUrgency = "normal"
    deliveryWindow: str = Field(min_length=1, max_length=120)
    confirmedAt: Optional[UtcMsStr] = None
    lines: list[OrgRequestLineInput] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def validate_lines(self) -> "CreateOrgRequestPayload":
        seen: set[str] = set()
        has_positive = False
        for line in self.lines:
            if line.variant in seen:
                raise ValueError(f"Duplicate variant in request lines: {line.variant}")
            seen.add(line.variant)
            if line.requested > 0:
                has_positive = True
        if not has_positive:
            raise ValueError("At least one request line must have requested > 0")
        return self


class UpdateOrgRequestPayload(StrictModel):
    version: IntVersion
    urgency: Optional[OrgUrgency] = None
    deliveryWindow: Optional[str] = Field(default=None, min_length=1, max_length=120)
    confirmedAt: Optional[UtcMsStr] = None
    lines: Optional[list[OrgRequestLineInput]] = Field(default=None, min_length=1, max_length=10)

    @model_validator(mode="after")
    def validate_update(self) -> "UpdateOrgRequestPayload":
        if (
            self.urgency is None
            and self.deliveryWindow is None
            and "confirmedAt" not in self.model_fields_set
            and self.lines is None
        ):
            raise ValueError("At least one field must be provided")
        if self.lines is not None:
            seen: set[str] = set()
            for line in self.lines:
                if line.variant in seen:
                    raise ValueError(f"Duplicate variant in request lines: {line.variant}")
                seen.add(line.variant)
        return self


class CloseOrgRequestPayload(StrictModel):
    version: IntVersion


class OrgTripLineInput(StrictModel):
    variant: OrgVariant
    quantity: Int1To9999
    substitutionOf: Optional[OrgVariant] = None
    substitutionConsentBy: Optional[str] = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_line(self) -> "OrgTripLineInput":
        if self.variant == "hygiene_kit:pack5" and self.quantity % 5 != 0:
            raise ValueError("hygiene_kit:pack5 quantity must be a multiple of 5")
        if self.substitutionOf is not None:
            if self.substitutionOf == self.variant:
                raise ValueError("substitutionOf must differ from variant")
            if not self.substitutionConsentBy or not self.substitutionConsentBy.strip():
                raise ValueError("substitutionConsentBy is required when substitutionOf is set")
            self.substitutionConsentBy = self.substitutionConsentBy.strip()
        elif self.substitutionConsentBy is not None:
            raise ValueError("substitutionConsentBy requires substitutionOf")
        return self


class CreateOrgTripPayload(StrictModel):
    hubId: UuidStr
    shelterId: UuidStr
    requestId: Optional[UuidStr] = None
    volunteerUid: Optional[str] = Field(default=None, min_length=1, max_length=128)
    collectionWindow: Optional[str] = Field(default=None, min_length=1, max_length=120)
    lines: list[OrgTripLineInput] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def validate_lines(self) -> "CreateOrgTripPayload":
        seen: set[str] = set()
        for line in self.lines:
            if line.variant in seen:
                raise ValueError(f"Duplicate variant in trip lines: {line.variant}")
            seen.add(line.variant)
        return self


class ClaimOrgTripPayload(StrictModel):
    claimTtlMinutes: int = Field(default=30, ge=1, le=1440)


class PickupOrgTripPayload(StrictModel):
    revision: Optional[IntVersion] = None


class ReviseOrgTripLineInput(StrictModel):
    variant: OrgVariant
    toDeliver: Int0To9999


class ReviseOrgTripPayload(StrictModel):
    version: Optional[IntVersion] = None
    lines: list[ReviseOrgTripLineInput] = Field(min_length=1, max_length=10)


class AcknowledgeOrgTripPayload(StrictModel):
    revision: IntVersion


class DeliverOrgTripLineInput(StrictModel):
    variant: OrgVariant
    delivered: Int0To9999
    returned: Int0To9999
    damaged: Int0To9999 = 0


class DeliverOrgTripPayload(StrictModel):
    revision: IntVersion
    lines: list[DeliverOrgTripLineInput] = Field(min_length=1, max_length=10)


class ReceiptOrgTripLineInput(StrictModel):
    variant: OrgVariant
    accepted: Int0To9999
    damaged: Int0To9999 = 0
    refused: Int0To9999 = 0
    notes: Optional[str] = Field(default=None, max_length=500)


class ReceiptOrgTripPayload(StrictModel):
    lines: list[ReceiptOrgTripLineInput] = Field(min_length=1, max_length=10)


class ReconcileOrgTripLineInput(StrictModel):
    variant: OrgVariant
    returnedUsable: Int0To9999 = 0
    quarantined: Int0To9999 = 0
    writtenOff: Int0To9999 = 0


class ReconcileOrgTripPayload(StrictModel):
    lines: list[ReconcileOrgTripLineInput] = Field(min_length=1, max_length=10)


class ErrorResponse(StrictModel):
    code: str
    message: str
    requestId: str
