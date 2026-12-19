import os
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def test_health_is_public():
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


def test_api_key_enforced():
    with TestClient(app) as client:
        r = client.get("/workflows")
        assert r.status_code == 401
        r2 = client.get("/workflows", headers={"X-API-Key": settings.API_KEY})
        assert r2.status_code == 200
        assert len(r2.json()) >= 2


def test_extension_map_sends_only_keys_never_values(monkeypatch):
    captured_prompts = []

    class SpyLLM:
        provider_name = "spy"

        async def generate_json(self, system_prompt, user_prompt, max_tokens=1024):
            captured_prompts.append(user_prompt)
            from app.llm.client import LLMResponse
            return LLMResponse(
                text='{"mappings":[{"field_id":"rf-email","profile_key":"email","confidence":0.98}]}',
                model="spy-1",
                provider="spy",
                prompt_tokens=10,
                completion_tokens=10,
                total_tokens=20,
            )

    monkeypatch.setattr("app.routes.extension.get_llm_client", lambda: SpyLLM())

    with TestClient(app) as client:
        headers = {"X-API-Key": settings.API_KEY}
        # Create a profile with a unique secret-looking PII value
        secret_email = "top-secret-unique-999@private.example"
        p = client.post(
            "/profiles",
            headers=headers,
            json={"name": "Privacy Test Profile", "kind": "vendor", "data": {"email": secret_email, "phone": "555-PRIV-999"}},
        ).json()

        r = client.post(
            "/extension/map",
            headers=headers,
            json={
                "profile_id": p["id"],
                "page_url": "http://localhost:5001/react-form",
                "fields": [{"field_id": "rf-email", "label": "Work Email", "type": "email"}],
            },
        )
        assert r.status_code == 200
        assert len(captured_prompts) == 1
        # CRITICAL PRIVACY INVARIANT: Actual profile values MUST NEVER appear in the LLM prompt!
        assert secret_email not in captured_prompts[0]
        assert "555-PRIV-999" not in captured_prompts[0]
        assert '"email"' in captured_prompts[0]
        assert r.json()["mappings"][0]["profile_key"] == "email"
        # Clean up test profile
        client.delete(f"/profiles/{p['id']}", headers=headers)
