"""Unit and API tests for Multi-Platform Prospect Discovery (/prospect-discovery)."""

from __future__ import annotations

import asyncio
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app, get_prospect_service
from app.platforms.base import BasePlatform, PlatformStatus, RawSearchHit
from app.schemas.prospect import ParsedQueryIntent
from app.services.cache_service import TTLCache
from app.services.deduplication_service import DeduplicationService
from app.services.llm_service import LLMResult
from app.services.profile_extractor import ProfileExtractor
from app.services.prospect_service import ProspectService
from app.services.query_service import QueryService
from app.services.relevance_service import RelevanceService
from app.utils.validators import is_valid_email, is_valid_profile_url, normalize_and_validate_phone


class _HeuristicOnlyLLM:
    async def generate_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> LLMResult:
        return LLMResult(data=None, provider="heuristic", model="deterministic", used_fallback=True)


@pytest.mark.parametrize(
    "query,expected_city,expected_country",
    [
        ("Football lovers in Washington DC in USA", "Washington DC", "USA"),
        ("Digital marketing agency owners in New York USA", "New York", "USA"),
        ("Startup founders in London UK", "London", "UK"),
        ("Cricket lovers in Ahmedabad India", "Ahmedabad", "India"),
        ("Restaurant owners in Dubai UAE", "Dubai", "UAE"),
    ],
)
def test_nl_query_understanding_all_practical_cases(query: str, expected_city: str, expected_country: str):
    qs = QueryService(
        settings=Settings(LLM_PROVIDER="heuristic"),
        llm_service=_HeuristicOnlyLLM(),  # type: ignore[arg-type]
        cache=TTLCache(),
    )
    intent, provider = asyncio.run(qs.parse(query))
    assert provider == "heuristic"
    assert intent.location.city == expected_city
    assert intent.location.country == expected_country
    assert intent.interest
    assert intent.audience


def test_contact_and_profile_url_validators():
    assert is_valid_email("john.smith@footballclubdc.org") is True
    assert is_valid_email("fake@example.com") is False
    assert is_valid_email("icon@2x.png") is False
    assert normalize_and_validate_phone("+1 (202) 555-0147") == "+12025550147"
    assert normalize_and_validate_phone("1234567890") is None
    assert is_valid_profile_url("https://www.linkedin.com/in/johnsmith", "LinkedIn") is True
    assert is_valid_profile_url("https://www.google.com/search?q=football", "Google") is False


def test_deduplication_consolidates_same_person_across_platforms():
    hits = [
        RawSearchHit(
            platform="LinkedIn",
            title="John Smith - Football Coach | LinkedIn",
            url="https://www.linkedin.com/in/johnsmithdc",
            snippet="Washington DC football enthusiast. Contact john@dcfootball.org",
            handle="johnsmithdc",
        ),
        RawSearchHit(
            platform="Instagram",
            title="John Smith (@johnsmithdc) • Instagram",
            url="https://www.instagram.com/johnsmithdc/",
            snippet="Football lover in Washington DC, USA",
            handle="johnsmithdc",
        ),
        RawSearchHit(
            platform="YouTube",
            title="John Smith Football",
            url="https://www.youtube.com/@johnsmithdc",
            snippet="Football highlights from Washington DC. Email: john@dcfootball.org",
            handle="johnsmithdc",
        ),
        # Different person with same name in London should NOT be merged
        RawSearchHit(
            platform="X",
            title="John Smith on X",
            url="https://x.com/johnsmith_uk",
            snippet="Football fan in London UK",
            handle="johnsmith_uk",
        ),
    ]

    qs = QueryService(Settings(), llm_service=_HeuristicOnlyLLM(), cache=TTLCache())  # type: ignore[arg-type]
    intent, _ = asyncio.run(qs.parse("Football lovers in Washington DC in USA"))

    extracted = ProfileExtractor().extract(hits, intent)
    consolidated = DeduplicationService().consolidate(extracted)

    assert len(consolidated) == 2
    dc_john = next(p for p in consolidated if "Washington DC" in p.location)
    platforms = {s.platform for s in dc_john.social_link}
    assert {"LinkedIn", "Instagram", "YouTube", "Email"}.issubset(platforms)


class _MockLinkedInPlatform(BasePlatform):
    platform_name = "LinkedIn"

    async def discover(self, intent: ParsedQueryIntent, raw_query: str):
        return [
            RawSearchHit(
                platform="LinkedIn",
                title="Alex Rivera - DC Football Community Lead | LinkedIn",
                url="https://www.linkedin.com/in/alexriveradc",
                snippet="Football organizer in Washington DC, USA. Reach me at alex@dcfootball.org or https://wa.me/12025550199",
                handle="alexriveradc",
            )
        ], PlatformStatus(platform="LinkedIn", status="ok", results_count=1, detail="mock")


class _MockInstagramPlatform(BasePlatform):
    platform_name = "Instagram"

    async def discover(self, intent: ParsedQueryIntent, raw_query: str):
        return [
            RawSearchHit(
                platform="Instagram",
                title="Alex Rivera (@alexriveradc)",
                url="https://www.instagram.com/alexriveradc/",
                snippet="Washington DC football matches and fan meetups",
                handle="alexriveradc",
            )
        ], PlatformStatus(platform="Instagram", status="ok", results_count=1, detail="mock")


def test_prospect_discovery_endpoint_end_to_end():
    service = ProspectService(
        settings=Settings(LLM_PROVIDER="heuristic"),
        query_service=QueryService(Settings(), llm_service=_HeuristicOnlyLLM(), cache=TTLCache()),  # type: ignore[arg-type]
        platforms=[_MockLinkedInPlatform(), _MockInstagramPlatform()],
        extractor=ProfileExtractor(),
        relevance_service=RelevanceService(),
        deduplication_service=DeduplicationService(),
        cache=TTLCache(),
    )
    app.dependency_overrides[get_prospect_service] = lambda: service
    try:
        client = TestClient(app)
        resp = client.post(
            "/prospect-discovery",
            json={"query": "Football lovers in Washington DC in USA"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert data["total_prospects"] == 1
        prospect = data["prospects"][0]
        assert prospect["name"] == "Alex Rivera"
        platforms = {link["platform"] for link in prospect["social_link"]}
        assert {"LinkedIn", "Instagram", "Email", "WhatsApp"}.issubset(platforms)
    finally:
        app.dependency_overrides.clear()


def test_health_and_dashboard_routes():
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

    home = client.get("/")
    assert home.status_code == 200
