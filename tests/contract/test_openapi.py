"""OpenAPI 3.1 contract and fixture validation tests."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent.parent.parent
OPENAPI_ROOT = ROOT / "Niyojan.openapi.json"
OPENAPI_CONTRACTS = ROOT / "contracts" / "Niyojan.openapi.json"
FIXTURES_DIR = ROOT / "contracts" / "fixtures"


@pytest.fixture(scope="module")
def openapi_spec() -> dict:
    return json.loads(OPENAPI_ROOT.read_text(encoding="utf-8"))


@pytest.mark.contract
def test_openapi_spec_is_valid_3_1_and_synced(openapi_spec: dict) -> None:
    assert openapi_spec["openapi"] == "3.1.0"
    assert OPENAPI_CONTRACTS.exists(), "contracts/Niyojan.openapi.json missing"
    contracts_spec = json.loads(OPENAPI_CONTRACTS.read_text(encoding="utf-8"))
    assert openapi_spec == contracts_spec, "contracts/Niyojan.openapi.json drifted from root Niyojan.openapi.json"

    # Verify the public operations and their operation IDs.
    expected_ops = {
        ("/rounds", "post"): "create",
        ("/rounds/{roundId}", "get"): "snapshot",
        ("/rounds/{roundId}/ledger", "get"): "ledger",
        ("/rounds/{roundId}/needs/{site}", "put"): "editNeed",
        ("/rounds/{roundId}/proposals", "post"): "preview",
        ("/rounds/{roundId}/proposals/{proposalId}/approve", "post"): "approve",
        ("/rounds/{roundId}/loads/{loadId}/claim", "post"): "claim",
        ("/rounds/{roundId}/loads/{loadId}/pickup", "post"): "pickup",
        ("/rounds/{roundId}/loads/{loadId}/deliver", "post"): "deliver",
        ("/rounds/{roundId}/loads/{loadId}/return", "post"): "returnLoad",
        ("/rounds/{roundId}/loads/{loadId}/acknowledge", "post"): "acknowledgeLoad",
        ("/org/workspaces", "get"): "orgListWorkspaces",
        ("/org/workspaces", "post"): "orgCreateWorkspace",
        ("/org/workspaces/{orgId}/invites", "post"): "orgCreateInvite",
        ("/org/invites/accept", "post"): "orgAcceptInvite",
        ("/org/workspaces/{orgId}/members", "get"): "orgListMembers",
        ("/org/workspaces/{orgId}/members/{uid}", "patch"): "orgUpdateMember",
        ("/org/workspaces/{orgId}/locations", "get"): "orgListLocations",
        ("/org/workspaces/{orgId}/locations", "post"): "orgCreateLocation",
        ("/org/workspaces/{orgId}/inventory", "get"): "orgListInventory",
        ("/org/workspaces/{orgId}/locations/{locationId}/intake", "post"): "orgRecordIntake",
        ("/org/workspaces/{orgId}/requests", "get"): "orgListRequests",
        ("/org/workspaces/{orgId}/requests", "post"): "orgCreateRequest",
        ("/org/workspaces/{orgId}/requests/{requestId}", "put"): "orgUpdateRequest",
        ("/org/workspaces/{orgId}/requests/{requestId}/close", "post"): "orgCloseRequest",
        ("/org/workspaces/{orgId}/trips", "get"): "orgListTrips",
        ("/org/workspaces/{orgId}/trips", "post"): "orgCreateTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/cancel", "post"): "orgCancelTrip",
        ("/org/workspaces/{orgId}/requests/{requestId}/matches", "get"): "orgMatchRequest",
        ("/org/workspaces/{orgId}/trips/{tripId}/claim", "post"): "orgClaimTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/pickup", "post"): "orgPickupTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/release-expired", "post"): "orgReleaseExpiredClaim",
        ("/org/workspaces/{orgId}/trips/{tripId}/revise", "post"): "orgReviseTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/acknowledge", "post"): "orgAcknowledgeTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/deliver", "post"): "orgDeliverTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/receipt", "post"): "orgReceiptTrip",
        ("/org/workspaces/{orgId}/trips/{tripId}/reconcile", "post"): "orgReconcileTrip",
        ("/org/workspaces/{orgId}/exceptions", "get"): "orgListExceptions",
        ("/org/workspaces/{orgId}/handover-export", "get"): "orgHandoverExport",
    }
    found_ops = {}
    for path, methods in openapi_spec["paths"].items():
        for method, op in methods.items():
            if method in ("get", "post", "put", "delete", "patch"):
                found_ops[(path, method)] = op["operationId"]
    assert found_ops == expected_ops


@pytest.mark.contract
def test_sam_http_routes_match_openapi(openapi_spec: dict) -> None:
    class SamLoader(yaml.SafeLoader):
        pass

    def preserve_intrinsic(loader, tag, node):
        if isinstance(node, yaml.ScalarNode):
            value = loader.construct_scalar(node)
        elif isinstance(node, yaml.SequenceNode):
            value = loader.construct_sequence(node)
        else:
            value = loader.construct_mapping(node)
        return {tag: value}

    SamLoader.add_multi_constructor("!", preserve_intrinsic)
    template = yaml.load((ROOT / "infra" / "template.yaml").read_text(encoding="utf-8"), Loader=SamLoader)
    api_methods = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
    expected = {
        ("/v1" + path, method.upper())
        for path, operations in openapi_spec["paths"].items()
        for method in operations
        if method in api_methods
    }
    deployed = {
        (event["Properties"]["Path"], event["Properties"]["Method"].upper())
        for resource in template["Resources"].values()
        if resource["Type"] == "AWS::Serverless::Function"
        for event in resource["Properties"].get("Events", {}).values()
        if event["Type"] == "HttpApi"
        and event["Properties"].get("ApiId") == {"Ref": "NiyojanHttpApi"}
    }
    assert deployed == expected

    variables = template["Resources"]["NiyojanFunction"]["Properties"]["Environment"]["Variables"]
    assert variables["NIYOJAN_FIREBASE_PROJECT_ID"] == {"Ref": "FirebaseProjectId"}
    assert template["Parameters"]["FirebaseProjectId"]["Type"] == "String"


@pytest.mark.contract
def test_generated_ts_exists() -> None:
    ts_path = ROOT / "contracts" / "generated" / "api.ts"
    assert ts_path.exists(), "contracts/generated/api.ts missing"
    content = ts_path.read_text(encoding="utf-8")
    assert "Snapshot" in content
    assert "Proposal" in content
    assert "Receipt" in content


def _make_schema_validator(spec: dict, schema_name: str) -> Draft202012Validator:
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": f"#/components/schemas/{schema_name}",
        "components": spec["components"],
    }
    return Draft202012Validator(schema, format_checker=FormatChecker())


@pytest.mark.contract
def test_valid_and_invalid_contract_fixtures(openapi_spec: dict) -> None:
    if not FIXTURES_DIR.exists():
        pytest.skip("contracts/fixtures not yet populated")

    valid_dir = FIXTURES_DIR / "valid"
    invalid_dir = FIXTURES_DIR / "invalid"
    schema_map = {
        "create": "Create",
        "created": "Created",
        "edit": "Edit",
        "version": "Version",
        "action": "Action",
        "proposal": "Proposal",
        "snapshot": "Snapshot",
        "receipt": "Receipt",
        "events": "Events",
        "error": "Error",
    }

    if valid_dir.exists():
        valid_files = list(valid_dir.glob("*.json"))
        assert len(valid_files) > 0, "Expected valid fixtures in contracts/fixtures/valid"
        for f in valid_files:
            prefix = f.stem.split("-")[0].split("_")[0].lower()
            if prefix in schema_map:
                data = json.loads(f.read_text(encoding="utf-8"))
                validator = _make_schema_validator(openapi_spec, schema_map[prefix])
                validator.validate(data)

    if invalid_dir.exists():
        invalid_files = list(invalid_dir.glob("*.json"))
        assert len(invalid_files) > 0, "Expected invalid fixtures in contracts/fixtures/invalid"
        for f in invalid_files:
            prefix = f.stem.split("-")[0].split("_")[0].lower()
            if prefix in schema_map:
                data = json.loads(f.read_text(encoding="utf-8"))
                validator = _make_schema_validator(openapi_spec, schema_map[prefix])
                with pytest.raises(jsonschema.ValidationError):
                    validator.validate(data)
