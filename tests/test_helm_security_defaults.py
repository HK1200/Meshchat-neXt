"""Static contracts for the Helm chart's API exposure boundary."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "helm" / "meshchatnext"


def test_helm_defaults_do_not_publish_api():
    values = yaml.safe_load((CHART / "values.yaml").read_text())
    assert values["service"]["enabled"] is False
    assert values["networkPolicy"]["enabled"] is True
    assert values["networkPolicy"]["ingressFrom"] == []

    policy = (CHART / "templates" / "networkpolicy.yaml").read_text()
    assert "policyTypes:\n        - Ingress" in policy
    assert "ingress: []" in policy


def test_published_service_requires_secret_and_allowlist():
    helpers = (CHART / "templates" / "_helpers.tpl").read_text()
    deployment = (CHART / "templates" / "deployment.yaml").read_text()
    service = (CHART / "templates" / "service.yaml").read_text()

    assert "auth.existingSecret is required" in helpers
    assert "networkPolicy.ingressFrom must identify intended clients" in helpers
    assert 'include "meshchatnext.validateExposure" .' in service
    assert "{{- if .Values.service.enabled }}" in service
    assert "name: MESHCHAT_AUTH_PASSWORD" in deployment
    assert "secretKeyRef:" in deployment


def test_chart_rejects_auth_bootstrap_bypasses():
    helpers = (CHART / "templates" / "_helpers.tpl").read_text()
    for variable in (
        "MESHCHAT_AUTH_PASSWORD",
        "MESHCHAT_AUTH_BYPASS",
        "MESHCHAT_RESET_PASSWORD",
    ):
        assert f'hasKey .Values.env "{variable}"' in helpers
