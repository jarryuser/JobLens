"""Fictional roles for demonstrating explicit candidate profile facts."""

from datetime import UTC, datetime

PROFILE_SOURCE = "demo_profile"
PROFILE_REASONS = {
    "residence": "residence",
    "specific_authorization": "work_authorization",
    "residence_authorization": "work_authorization",
    "visits_as_required": "office_visits",
    "visits_regular": "office_visits",
}


def profile_demo_records() -> list[dict]:
    scenarios = (
        ("residence", {"required_residence_countries": ["DE"]}),
        (
            "specific_authorization",
            {
                "work_authorization_requirement": "specific_country",
                "work_authorization_country": "DE",
            },
        ),
        ("residence_authorization", {"work_authorization_requirement": "residence_country"}),
        ("visits_as_required", {"office_visit_requirement": "as_required"}),
        ("visits_regular", {"office_visit_requirement": "regular"}),
    )
    return [
        {
            "dataset": "demo",
            "source": PROFILE_SOURCE,
            "external_id": scenario,
            "source_url": f"https://example.com/fictional-profile/{scenario}",
            "title": f"Fictional Developer {scenario}",
            "company_name": "Fictional Copper Orchard",
            "work_mode": "remote",
            "eligibility_scope": "unrestricted",
            "office_visit_requirement": "none",
            "evidence": [],
            "raw_payload": {"scenario": scenario},
            "observed_at": datetime(2026, 12, 17, tzinfo=UTC).isoformat(),
            **requirements,
        }
        for scenario, requirements in scenarios
    ]
