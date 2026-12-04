"""Unit and API tests for Website Link Analysis (/link-analysis)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app, get_link_analysis_service
from app.services.cache_service import TTLCache
from app.services.link_analysis_service import LinkAnalysisService
from app.services.llm_service import LLMResult
from app.services.website_extractor import ExtractedWebsite, WebsiteExtractor
from app.utils.validators import InvalidURLError, SSRFProtectionError, validate_public_url

SAMPLE_HTML = """
<!DOCTYPE html>
<html>
<head>
  <title>Acme Cloud Billing - Automated SaaS Invoicing</title>
  <meta name="description" content="Acme Cloud Billing helps SaaS startups automate recurring invoicing, dunning, and tax compliance globally." />
  <meta name="keywords" content="billing, invoicing, saas, payments" />
  <meta property="og:site_name" content="Acme Cloud Billing" />
</head>
<body>
  <header>
    <nav>
      <a href="/billing">Automated Billing</a>
      <a href="/tax">Global Tax Engine</a>
      <a href="/analytics">Revenue Analytics</a>
    </nav>
  </header>
  <main>
    <h1>Modern Subscription Billing for SaaS Teams</h1>
    <h2>Automated Recurring Invoices</h2>
    <h2>Smart Dunning &amp; Churn Recovery</h2>
    <p>Contact us at hello@acmecloud.io or follow us on LinkedIn.</p>
    <a href="https://www.linkedin.com/company/acme-cloud-billing">LinkedIn</a>
    <a href="mailto:hello@acmecloud.io">Email</a>
  </main>
  <script>console.log("should be stripped");</script>
</body>
</html>
"""


def test_ssrf_protection_blocks_internal_targets():
    for bad_url in [
        "http://localhost:8000",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.10/config",
        "http://10.0.0.5/",
        "http://internal-service.local/secret",
    ]:
        with pytest.raises(SSRFProtectionError):
            validate_public_url(bad_url, resolve_dns=False)


def test_invalid_url_schemes_rejected():
    for bad_url in ["", "ftp://example.com/file", "not_a_domain"]:
        with pytest.raises(InvalidURLError):
            validate_public_url(bad_url, resolve_dns=False)


def test_html_parser_extracts_clean_signals():
    extractor = WebsiteExtractor(Settings(LLM_PROVIDER="heuristic"))
    extracted = extractor.parse_html(
        requested_url="https://acmecloud.io",
        final_url="https://acmecloud.io/",
        html=SAMPLE_HTML,
    )
    assert extracted.domain == "acmecloud.io"
    assert extracted.og_site_name == "Acme Cloud Billing"
    assert "Modern Subscription Billing for SaaS Teams" in extracted.h1s
    assert "Automated Billing" in extracted.nav_links
    assert "hello@acmecloud.io" in extracted.emails
    assert "should be stripped" not in extracted.body_text


class _StubExtractor:
    async def extract(self, raw_url: str) -> ExtractedWebsite:
        validate_public_url(raw_url, resolve_dns=False)
        return WebsiteExtractor(Settings()).parse_html(
            requested_url=raw_url,
            final_url="https://acmecloud.io/",
            html=SAMPLE_HTML,
        )


class _StubLLM:
    async def generate_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> LLMResult:
        return LLMResult(
            data=None,
            provider="heuristic",
            model="deterministic-local-analyzer",
            used_fallback=True,
        )


def test_link_analysis_endpoint_returns_five_sections():
    service = LinkAnalysisService(
        settings=Settings(LLM_PROVIDER="heuristic"),
        extractor=_StubExtractor(),  # type: ignore[arg-type]
        llm_service=_StubLLM(),  # type: ignore[arg-type]
        cache=TTLCache(),
    )
    app.dependency_overrides[get_link_analysis_service] = lambda: service
    try:
        client = TestClient(app)
        resp = client.post("/link-analysis", json={"url": "https://acmecloud.io"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["brand"]["name"] == "Acme Cloud Billing"
        analysis = body["analysis"]
        assert len(analysis["competitor_analysis"]["competitors"]) >= 3
        assert len(analysis["target_search_queries"]) == 5
        assert analysis["seo_improvements"]["primary_keyword"]
        assert len(analysis["top_services"]) >= 1
        assert len(analysis["target_audience"]["primary_audience"]) >= 1
    finally:
        app.dependency_overrides.clear()


def test_link_analysis_endpoint_blocks_ssrf_with_400():
    client = TestClient(app)
    resp = client.post("/link-analysis", json={"url": "http://127.0.0.1:4000/health"})
    assert resp.status_code == 400
    body = resp.json()
    assert body["success"] is False
    assert "Blocked" in body["error"]
