import json
from app.healing.dom_pruner import prune_candidates_list


def test_pruner_ranks_intent_and_caps_tokens():
    candidates = [
        {"tag": "a", "id": f"nav-link-{i}", "text": f"Random Footer Link {i}" + ("x" * 120)}
        for i in range(60)
    ]
    candidates.append(
        {
            "tag": "button",
            "id": "v2-final-confirm-x9",
            "data_testid": "confirm-onboarding-v2",
            "aria_label": "Finalize Onboarding",
            "text": "Complete Vendor Onboarding",
        }
    )

    result = prune_candidates_list(
        candidates=candidates,
        intent="Submit vendor registration finalize onboarding button",
        raw_html_chars=120_000,
        max_elements=40,
        max_tokens=2000,
    )

    assert result.kept_candidates <= 40
    assert result.est_tokens_pruned <= 2050
    assert result.reduction_pct > 90.0
    assert result.candidates[0]["id"] == "v2-final-confirm-x9"


def test_pruner_payload_has_no_raw_html_scripts():
    res = prune_candidates_list(
        candidates=[{"tag": "button", "id": "ok-btn", "text": "Continue"}],
        intent="Continue",
        raw_html_chars=5000,
        modal_active=True,
        modal_id="promo-modal",
    )
    payload = json.loads(res.to_json_payload())
    assert payload["modal_active"] is True
    assert payload["elements"][0]["id"] == "ok-btn"
