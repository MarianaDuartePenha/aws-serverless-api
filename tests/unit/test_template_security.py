"""Testes de segurança do template SAM (IaC verificável).

O template é lido como dado: bucket privado, criptografia, IAM sem curinga e API
com autorizador JWT viram asserções que quebram o CI se regredirem.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_TEXT = (ROOT / "template.yaml").read_text(encoding="utf-8")


class CfnLoader(yaml.SafeLoader):
    """Carrega YAML com tags do CloudFormation (``!Ref``, ``!Sub``, ...)."""


def _construct_unknown(loader: CfnLoader, tag_suffix: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


CfnLoader.add_multi_constructor("!", _construct_unknown)


@pytest.fixture(scope="module")
def template() -> dict[str, Any]:
    loaded = yaml.load(TEMPLATE_TEXT, Loader=CfnLoader)  # noqa: S506 - CfnLoader herda SafeLoader
    assert isinstance(loaded, dict)
    return loaded


def _resources(template: dict[str, Any]) -> dict[str, Any]:
    return template["Resources"]


def _functions(template: dict[str, Any]) -> dict[str, Any]:
    return {
        name: resource
        for name, resource in _resources(template).items()
        if resource.get("Type") == "AWS::Serverless::Function"
    }


def _statements(function: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = function["Properties"].get("Policies", [])
    statements: list[dict[str, Any]] = []
    for block in blocks:
        statements.extend(block.get("Statement", []))
    return statements


def _actions(function: dict[str, Any]) -> set[str]:
    actions: set[str] = set()
    for statement in _statements(function):
        raw = statement.get("Action")
        if isinstance(raw, str):
            actions.add(raw)
        else:
            actions.update(str(item) for item in raw)
    return actions


def _resources_in(function: dict[str, Any]) -> set[str]:
    resources: set[str] = set()
    for statement in _statements(function):
        raw = statement.get("Resource")
        if isinstance(raw, str):
            resources.add(raw)
        else:
            resources.update(str(item) for item in raw)
    return resources


def test_bucket_blocks_all_public_access(template: dict[str, Any]) -> None:
    properties = _resources(template)["ExportsBucket"]["Properties"]
    block = properties["PublicAccessBlockConfiguration"]
    assert block == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }


def test_bucket_is_encrypted_versioned_and_owner_enforced(template: dict[str, Any]) -> None:
    properties = _resources(template)["ExportsBucket"]["Properties"]
    sse = properties["BucketEncryption"]["ServerSideEncryptionConfiguration"][0]
    assert sse["ServerSideEncryptionByDefault"]["SSEAlgorithm"] in {"AES256", "aws:kms"}
    assert properties["VersioningConfiguration"]["Status"] == "Enabled"
    assert properties["OwnershipControls"]["Rules"][0]["ObjectOwnership"] == ("BucketOwnerEnforced")


def test_bucket_policy_denies_insecure_transport(template: dict[str, Any]) -> None:
    policy = _resources(template)["ExportsBucketPolicy"]["Properties"]["PolicyDocument"]
    denied = [
        statement
        for statement in policy["Statement"]
        if statement["Effect"] == "Deny"
        and statement["Condition"]["Bool"]["aws:SecureTransport"] in {"false", False}
    ]
    assert denied


def test_dynamodb_has_encryption_and_point_in_time_recovery(template: dict[str, Any]) -> None:
    properties = _resources(template)["OrdersTable"]["Properties"]
    assert properties["SSESpecification"]["SSEEnabled"] is True
    assert properties["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"] is True


def test_no_lambda_policy_uses_wildcard_action_or_resource(template: dict[str, Any]) -> None:
    for name, function in _functions(template).items():
        for action in _actions(function):
            assert action != "*", f"{name} usa Action curinga"
            assert not action.endswith(":*"), f"{name} usa serviço curinga: {action}"
        assert "*" not in _resources_in(function), f"{name} usa Resource curinga"


def test_orders_function_has_least_privilege(template: dict[str, Any]) -> None:
    actions = _actions(_functions(template)["OrdersFunction"])
    assert actions == {
        "dynamodb:PutItem",
        "dynamodb:GetItem",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
    }
    # O handler HTTP não pode ler o bucket nem varrer a tabela.
    assert "s3:PutObject" not in actions
    assert "dynamodb:Scan" not in actions


def test_export_function_only_scans_and_writes_prefix(template: dict[str, Any]) -> None:
    function = _functions(template)["ExportFunction"]
    actions = _actions(function)
    assert actions == {
        "dynamodb:Scan",
        "s3:PutObject",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
    }
    s3_resources = [resource for resource in _resources_in(function) if resource.startswith("$")]
    assert any("${ExportPrefix}*" in resource for resource in s3_resources)


def test_api_requires_jwt_by_default(template: dict[str, Any]) -> None:
    api = _resources(template)["OrdersApi"]["Properties"]
    assert api["Auth"]["DefaultAuthorizer"] == "OAuth2Authorizer"
    authorizer = api["Auth"]["Authorizers"]["OAuth2Authorizer"]
    assert authorizer["IdentitySource"] == "$request.header.Authorization"
    assert authorizer["JwtConfiguration"]["audience"]


def test_globals_use_aws_backend_and_current_runtime(template: dict[str, Any]) -> None:
    function_globals = template["Globals"]["Function"]
    assert function_globals["Environment"]["Variables"]["BACKEND"] == "aws"
    assert function_globals["Runtime"] == "python3.12"
    assert function_globals["Tracing"] == "Active"


def test_no_hardcoded_aws_account_id() -> None:
    assert re.search(r"\b\d{12}\b", TEMPLATE_TEXT) is None


def test_health_route_is_public(template: dict[str, Any]) -> None:
    events = _functions(template)["OrdersFunction"]["Properties"]["Events"]
    assert events["Health"]["Properties"]["Auth"]["Authorizer"] == "NONE"
