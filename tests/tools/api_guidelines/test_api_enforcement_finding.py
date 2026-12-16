from __future__ import annotations

from tools.api_guidelines.findings import ApiEnforcementFinding
from tools.api_guidelines.rules import RULES, ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus


def test_a_row_gets_its_signature_and_text_from_the_rule() -> None:
    finding = ApiEnforcementFinding(
        rule=ApiRule.S039,
        path="tests/apidocs/openapi-derefed.json",
        line=None,
        scope="GET /api/0/organizations/{org}/",
        key="200:role",
        publish_status=PublishStatus.PUBLIC,
    )

    row = finding.to_row()

    signature = BaselineSignature(
        rule=ApiRule.S039,
        path="tests/apidocs/openapi-derefed.json",
        scope="GET /api/0/organizations/{org}/",
        key="200:role",
    )
    config = RULES[ApiRule.S039]
    assert row["signature"] == signature.encoded()
    assert row["title"] == config.title
    assert row["fix"] == config.fix
    assert row["docs_url"] == config.docs_url
