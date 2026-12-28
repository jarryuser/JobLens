import json

import pytest
from pydantic import ValidationError

from joblens.filtering import SearchProfile, evaluate_job


def record(**data):
    return {
        "record_id": "record-1",
        "version_id": "version-1",
        "data": {
            "dataset": "demo",
            "availability": "unknown",
            **data,
        },
    }


def application(**fields):
    return {
        "id": "demo-app",
        "source_record_id": "record-1",
        "dataset": "demo",
        "status": "submitted",
        "applied_at": "2026-12-11T10:00:00Z",
        "demo": True,
        **fields,
    }


def test_explicit_presence_disqualifies_only_fully_remote_choice():
    item = record(work_mode="unknown", office_presence_required=True)
    assert evaluate_job([item], SearchProfile(work_modes=["remote"]))["status"] == "mismatch"
    assert (
        evaluate_job([item], SearchProfile(work_modes=["remote", "hybrid"]))["status"] == "unknown"
    )


def test_conflicting_remote_label_and_required_presence_remain_unknown():
    item = record(work_mode="remote", office_presence_required=True)
    assert evaluate_job([item], SearchProfile(work_modes=["remote"]))["status"] == "unknown"


def test_emea_does_not_confirm_selected_country():
    item = record(work_mode="remote", eligibility_scope="restricted", eligibility_raw="EMEA")
    result = evaluate_job([item], SearchProfile(country="SK", work_modes=["remote"]))
    assert result["status"] == "unknown"
    assert any(
        "отдельного подтверждения работы из SK нет" in reason["text"]
        for reason in result["reasons"]
    )


def test_office_in_kosice_matches_normalized_city_and_explains_version():
    result = evaluate_job(
        [record(work_mode="onsite", office_cities=["Košice"])], SearchProfile(cities=[" koŠice "])
    )
    assert result["status"] == "match"
    assert "Košice" in result["reasons"][0]["text"]
    assert result["reasons"][0]["evidence"][0]["version_id"] == "version-1"
    json.dumps(result)


@pytest.mark.parametrize("mode", ["onsite", "hybrid"])
def test_required_office_elsewhere_mismatches(mode):
    result = evaluate_job(
        [record(work_mode=mode, office_cities=["Bratislava"])], SearchProfile(cities=["Košice"])
    )
    assert result["status"] == "mismatch"


def test_remote_city_does_not_override_country_restriction():
    result = evaluate_job(
        [
            record(
                work_mode="remote",
                office_cities=["Warsaw"],
                eligibility_scope="restricted",
                eligible_countries=["PL"],
            )
        ],
        SearchProfile(cities=["Košice"], country="SK"),
    )
    assert result["status"] == "mismatch"
    assert result["reasons"][0]["status"] == "match"
    assert result["reasons"][1]["status"] == "mismatch"
    assert "PL" in result["reasons"][1]["text"]


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"work_mode": "unknown", "office_cities": ["Košice"]},
        {"work_mode": "hybrid", "office_cities": None},
    ],
)
def test_unknown_format_or_office_is_not_invented(data):
    assert evaluate_job([record(**data)], SearchProfile(cities=["Košice"]))["status"] == "unknown"


@pytest.mark.parametrize(
    "data,expected",
    [
        ({"eligibility_scope": "unrestricted"}, "match"),
        ({"eligibility_scope": "restricted", "eligible_countries": ["SK", "PL"]}, "match"),
        ({"eligibility_scope": "restricted", "eligible_countries": ["PL"]}, "mismatch"),
        (
            {
                "eligibility_scope": "restricted",
                "eligible_countries": None,
                "eligibility_raw": "Europe",
            },
            "unknown",
        ),
        ({"eligibility_scope": "unknown", "work_mode": "remote"}, "unknown"),
        ({"office_countries": ["SK"]}, "unknown"),
    ],
)
def test_country_is_not_inferred_from_office_or_remote(data, expected):
    assert evaluate_job([record(**data)], SearchProfile(country="sk"))["status"] == expected


@pytest.mark.parametrize(
    "mode,expected", [("remote", "match"), ("onsite", "mismatch"), ("unknown", "unknown")]
)
def test_work_mode_selection(mode, expected):
    assert (
        evaluate_job([record(work_mode=mode)], SearchProfile(work_modes=["remote"]))["status"]
        == expected
    )


def test_conflicting_group_sources_are_unknown_and_evidence_includes_both():
    left = record(work_mode="remote", eligibility_scope="restricted", eligible_countries=["SK"])
    right = record(work_mode="remote", eligibility_scope="restricted", eligible_countries=["PL"])
    right.update(record_id="record-2", version_id="version-2")
    result = evaluate_job([left, right], SearchProfile(country="SK"))
    assert result["status"] == "unknown"
    assert result["reasons"][0]["code"] == "conflicting_sources"
    assert {e["record_id"] for e in result["reasons"][0]["evidence"]} == {"record-1", "record-2"}


def test_definite_mismatch_has_priority_over_unknown_other_criterion():
    result = evaluate_job(
        [record(work_mode="onsite")], SearchProfile(country="SK", work_modes=["remote"])
    )
    assert result["status"] == "mismatch"


def test_unselected_criteria_are_not_checked():
    assert evaluate_job([record()], SearchProfile()) == {"status": "match", "reasons": []}


@pytest.mark.parametrize("hide,expected", [(False, "match"), (True, "mismatch")])
def test_demo_application_is_explicit_and_optionally_hides_job(hide, expected):
    result = evaluate_job(
        [record()], SearchProfile(hide_applied=hide), applications=[application()]
    )
    assert result["status"] == expected
    assert result["reasons"][0]["code"] == "already_applied"
    assert "демонстрационный" in result["reasons"][0]["text"]
    assert result["reasons"][0]["evidence"][0]["value"]["status"] == "submitted"


def test_demo_application_does_not_apply_to_live_data():
    result = evaluate_job(
        [record(dataset="live")],
        SearchProfile(hide_applied=True),
        applications=[application()],
    )
    assert result["status"] == "unknown"
    assert all(r["code"] != "already_applied" for r in result["reasons"])


@pytest.mark.parametrize("fields", [{"source_record_id": "unrelated"}, {"dataset": "live"}])
def test_unrelated_or_wrong_dataset_application_is_not_used(fields):
    result = evaluate_job(
        [record()], SearchProfile(hide_applied=True), applications=[application(**fields)]
    )
    assert result["status"] == "unknown"
    assert result["reasons"][0]["code"] == "demo_application_ignored"


def test_no_application_passes_hide_applied_filter():
    assert evaluate_job([record()], SearchProfile(hide_applied=True))["status"] == "match"


@pytest.mark.parametrize(
    "profile,expected",
    [(SearchProfile(), "unknown"), (SearchProfile(work_modes=["remote"]), "mismatch")],
)
def test_review_group_never_matches_but_mismatch_has_priority(profile, expected):
    result = evaluate_job([record(work_mode="onsite")], profile, requires_review=True)
    assert result["status"] == expected
    assert any(r["code"] == "dedup_requires_review" for r in result["reasons"])


def test_empty_records_are_unknown():
    assert evaluate_job([], SearchProfile())["status"] == "unknown"


def test_closed_position_is_rejected_without_inventing_status_for_missing_data():
    assert evaluate_job([record(availability="closed")], SearchProfile())["status"] == "mismatch"
    assert (
        evaluate_job(
            [record(availability="closed"), record(availability="active")], SearchProfile()
        )["status"]
        == "unknown"
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"country": "ZZ"},
        {"country": "Slovakia"},
        {"cities": [" "]},
        {"work_modes": ["anywhere"]},
        {"surprise": True},
    ],
)
def test_invalid_profile_is_rejected(kwargs):
    with pytest.raises(ValidationError):
        SearchProfile(**kwargs)


def test_profiles_have_independent_default_lists():
    first, second = SearchProfile(), SearchProfile()
    first.cities.append("Košice")
    assert second.cities == []


def test_explanation_preserves_explicit_source_quote():
    fact = {
        "field": "work_mode",
        "kind": "explicit_work_condition",
        "value": {"value": "hybrid", "quote": "Arbeitsmodell: Hybrid"},
        "origin": "description",
    }
    item = record(work_mode="hybrid", evidence=[fact])
    result = evaluate_job([item], SearchProfile(work_modes=["remote"]))
    assert result["status"] == "mismatch"
    assert result["reasons"][0]["evidence"][0]["source_evidence"] == [fact]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"residence_country": "ZZ"},
        {"work_authorization": {"SK": "yes", " sk ": "no"}},
        {"work_authorization": {"SK": True}},
        {"work_authorization": {"SK": False}},
        {"work_authorization": {"ZZ": "yes"}},
        {"office_visits": "sometimes"},
    ],
)
def test_invalid_candidate_preferences_are_rejected(kwargs):
    with pytest.raises(ValidationError):
        SearchProfile(**kwargs)


def test_candidate_defaults_and_country_normalization():
    first, second = SearchProfile(), SearchProfile()
    first.work_authorization["SK"] = "yes"
    assert second.work_authorization == {}
    profile = SearchProfile(residence_country=" sk ", work_authorization={" de ": "yes"})
    assert profile.residence_country == "SK"
    assert profile.work_authorization == {"DE": "yes"}


@pytest.mark.parametrize(
    "authorization,expected",
    [
        ({"SK": "yes"}, "unknown"),
        ({"DE": "yes"}, "match"),
        ({"DE": "no"}, "mismatch"),
        ({"DE": "unknown"}, "unknown"),
        ({}, "unknown"),
    ],
)
def test_authorization_is_scoped_to_required_country(authorization, expected):
    result = evaluate_job(
        [
            record(
                work_authorization_requirement="specific_country", work_authorization_country="DE"
            )
        ],
        SearchProfile(country="SK", residence_country="SK", work_authorization=authorization),
    )
    reason = result["reasons"][1]
    assert reason["code"] == f"work_authorization_{expected}"
    assert reason["status"] == expected
    assert reason["profile_evidence"] == {
        "work_authorization": {"DE": authorization.get("DE", "unknown")}
    }
    assert "В профиле" in reason["text"]
    assert all(item["version_id"] == "version-1" for item in reason["evidence"])


@pytest.mark.parametrize(
    "requirement,country,residence,expected",
    [
        ("work_country", "DE", "SK", "match"),
        ("residence_country", "DE", "SK", "mismatch"),
        ("residence_country", "DE", None, "unknown"),
        ("work_country", None, "SK", "unknown"),
    ],
)
def test_work_and_residence_authorization_targets_are_distinct(
    requirement, country, residence, expected
):
    result = evaluate_job(
        [record(work_authorization_requirement=requirement)],
        SearchProfile(
            country=country,
            residence_country=residence,
            work_authorization={"DE": "yes", "SK": "no"},
        ),
    )
    assert result["reasons"][-1]["status"] == expected


@pytest.mark.parametrize(
    "residence,expected", [(None, "unknown"), ("SK", "match"), ("DE", "mismatch")]
)
def test_residence_is_not_inferred_from_work_country(residence, expected):
    result = evaluate_job(
        [record(required_residence_countries=["SK"])],
        SearchProfile(country="SK", residence_country=residence),
    )
    reason = result["reasons"][-1]
    assert reason["code"] == f"residence_{expected}"
    assert reason["profile_evidence"] == {"residence_country": residence}


@pytest.mark.parametrize(
    "requirement,preference,expected",
    [
        ("none", "none", "match"),
        ("none", "unknown", "match"),
        ("occasional", "unknown", "unknown"),
        ("occasional", "none", "mismatch"),
        ("occasional", "regular", "match"),
        ("occasional", "occasional", "match"),
        ("regular", "occasional", "mismatch"),
        ("regular", "regular", "match"),
        ("as_required", "none", "mismatch"),
        ("as_required", "regular", "unknown"),
        ("as_required", "occasional", "unknown"),
        ("unknown", "regular", "unknown"),
    ],
)
def test_office_visit_requirements(requirement, preference, expected):
    result = evaluate_job(
        [record(work_mode="remote", office_visit_requirement=requirement)],
        SearchProfile(office_visits=preference),
    )
    assert result["reasons"][-1]["status"] == expected


def test_office_preference_does_not_change_work_mode():
    result = evaluate_job(
        [record(work_mode="hybrid")], SearchProfile(work_modes=["remote"], office_visits="regular")
    )
    assert result["status"] == "mismatch"
    assert result["reasons"][-1]["status"] == "unknown"
    assert (
        evaluate_job([record(work_mode="hybrid")], SearchProfile(office_visits="occasional"))[
            "status"
        ]
        == "unknown"
    )


@pytest.mark.parametrize(
    "data,preference,expected,profile_evidence",
    [
        ({"work_mode": "onsite"}, "regular", "match", {"office_visits": "regular"}),
        ({"work_mode": "onsite"}, "occasional", "mismatch", {"office_visits": "occasional"}),
        ({"work_mode": "hybrid"}, "none", "mismatch", {"office_visits": "none"}),
        ({"office_presence_required": True}, "regular", "unknown", {"office_visits": "regular"}),
        ({}, "regular", "unknown", {}),
        ({"office_visit_requirement": "none"}, "regular", "match", {}),
        (
            {"office_visit_requirement": "regular"},
            "unknown",
            "unknown",
            {"office_visits": "unknown"},
        ),
    ],
)
def test_office_fallback_does_not_invent_frequency(data, preference, expected, profile_evidence):
    reason = evaluate_job([record(**data)], SearchProfile(office_visits=preference))["reasons"][-1]
    assert reason["status"] == expected
    assert reason["profile_evidence"] == profile_evidence


@pytest.mark.parametrize(
    "data,country,expected",
    [
        ({"eligible_country_inclusions": ["SK"]}, "SK", "match"),
        ({"eligible_country_inclusions": ["SK"]}, "DE", "unknown"),
        (
            {
                "eligibility_scope": "restricted",
                "eligible_countries": ["PL"],
                "eligible_country_inclusions": ["SK"],
            },
            "SK",
            "unknown",
        ),
        (
            {
                "eligibility_scope": "restricted",
                "eligible_countries": ["PL"],
                "eligible_country_inclusions": ["SK"],
            },
            "DE",
            "mismatch",
        ),
    ],
)
def test_partial_inclusions_do_not_exclude_other_countries(data, country, expected):
    result = evaluate_job([record(**data)], SearchProfile(country=country))
    assert result["status"] == expected
    assert "eligible_country_inclusions" in {
        item["field"] for item in result["reasons"][0]["evidence"]
    }


@pytest.mark.parametrize(
    "field,left,right,profile",
    [
        ("required_residence_countries", ["SK"], ["DE"], SearchProfile(residence_country="SK")),
        ("office_visit_requirement", "none", "regular", SearchProfile(office_visits="none")),
        (
            "work_authorization_requirement",
            "work_country",
            "residence_country",
            SearchProfile(
                country="SK", residence_country="DE", work_authorization={"SK": "yes", "DE": "no"}
            ),
        ),
    ],
)
def test_new_criteria_aggregate_conflicting_sources(field, left, right, profile):
    other = record(**{field: right})
    other.update(record_id="record-2", version_id="version-2")
    result = evaluate_job([record(**{field: left}), other], profile)
    reason = result["reasons"][-1]
    assert reason["code"] == "conflicting_sources"
    assert reason["status"] == "unknown"
    assert {item["version_id"] for item in reason["evidence"]} == {"version-1", "version-2"}


def test_unrequested_new_profile_fields_do_not_infer_requirements():
    profile = SearchProfile(residence_country="SK", work_authorization={"SK": "yes"})
    assert evaluate_job([record(work_mode="remote")], profile) == {"status": "match", "reasons": []}
