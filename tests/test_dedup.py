from copy import deepcopy

import pytest

from joblens.dedup import RULE_VERSION, compare_records


@pytest.fixture
def pair():
    left = {
        "dataset": "demo",
        "source": "fictional_a",
        "external_id": "1",
        "source_url": "https://board-a.example/jobs/1",
        "title": "Python Developer",
        "company_name": "Fictional Acme",
        "description_text": "Build tools",
        "work_mode": "remote",
        "eligibility_scope": "restricted",
        "eligible_countries": ["SK"],
        "evidence": [],
    }
    right = deepcopy(left) | {
        "source": "fictional_b",
        "source_url": "https://board-b.example/jobs/1",
    }
    return left, right


def attest_id(record, namespace="ats:fictional-acme", job_id="position-7"):
    record.update(employer_identity_namespace=namespace, employer_job_id=job_id)
    record["evidence"].append(
        {
            "kind": "verified_employer_identity",
            "field": "employer_job_id",
            "value": {"namespace": namespace, "id": job_id},
            "origin": "https://employer.example/jobs/position-7",
        }
    )


def attest_url(record, url="https://employer.example/jobs/position-7"):
    record["employer_job_url"] = url
    record["evidence"].append(
        {"kind": "verified_employer_url", "field": "employer_job_url", "value": url, "origin": url}
    )


def test_identical_text_without_proof_is_not_enough(pair):
    result = compare_records(*pair)
    assert result["outcome"] == "insufficient_evidence"
    assert result["reason_code"] == "employer_position_unconfirmed"
    assert result["rule_version"] == RULE_VERSION


def test_required_presence_conflicts_with_fully_remote_even_without_exact_mode(pair):
    for record in pair:
        attest_id(record)
    pair[1].update(work_mode="unknown", office_presence_required=True)
    result = compare_records(*pair)
    assert result["outcome"] == "insufficient_evidence"
    assert result["reason_code"] == "identity_conflict"
    assert any(e.get("field") == "office_presence_required" for e in result["evidence"])


@pytest.mark.parametrize(
    "field,before,after",
    [
        ("required_residence_countries", ["DE"], ["SK"]),
        ("office_visit_requirement", "none", "regular"),
        ("work_authorization_requirement", "work_country", "residence_country"),
    ],
)
def test_new_explicit_requirements_block_unqualified_merge(pair, field, before, after):
    for item in pair:
        attest_id(item)
    pair[0][field], pair[1][field] = before, after
    result = compare_records(*pair)
    assert result["outcome"] == "insufficient_evidence"
    assert result["reason_code"] == "identity_conflict"


def test_specific_authorization_countries_cannot_be_ignored(pair):
    for item, country in zip(pair, ["DE", "SK"], strict=True):
        attest_id(item)
        item.update(
            work_authorization_requirement="specific_country", work_authorization_country=country
        )
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_unspecified_visit_frequency_does_not_contradict_precise_frequency(pair):
    for item in pair:
        attest_id(item)
        item["work_mode"] = "unknown"
    pair[0]["office_visit_requirement"] = "as_required"
    pair[1]["office_visit_requirement"] = "regular"
    assert compare_records(*pair)["outcome"] == "merge"


def test_complete_exclusion_conflicting_with_positive_inclusion_blocks_merge(pair):
    for item in pair:
        attest_id(item)
    pair[0]["eligible_countries"] = ["DE"]
    pair[1].update(eligible_countries=None, eligible_country_inclusions=["SK"])
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_verified_identity_merges_despite_title_translation(pair):
    for record in pair:
        attest_id(record)
    pair[1]["title"] = "Backend Engineer"
    result = compare_records(*pair)
    assert result["outcome"] == "merge"
    assert result["evidence"][0]["value"]["id"] == "position-7"


@pytest.mark.parametrize("missing", ["both", "one"])
def test_raw_identity_fields_are_not_confirmation(pair, missing):
    for record in pair:
        attest_id(record)
    pair[0]["evidence"] = []
    if missing == "both":
        pair[1]["evidence"] = []
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_different_namespaces_do_not_match(pair):
    attest_id(pair[0], namespace="ats:company-a")
    attest_id(pair[1], namespace="ats:company-b")
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_unrelated_evidence_does_not_confirm_identity(pair):
    for record in pair:
        attest_id(record)
    pair[1]["evidence"][0]["value"]["id"] = "different-position"
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_verified_specific_url_merges(pair):
    for record in pair:
        attest_url(record)
    assert compare_records(*pair)["outcome"] == "merge"


@pytest.mark.parametrize(
    "url",
    [
        "https://employer.example/",
        "https://employer.example/jobs",
        "https://employer.example/careers/",
        "https://employer.example/en/jobs",
        "https://employer.example/positions",
        "https://[bad",
        "javascript:alert(1)",
        "https://user:password@employer.example/jobs/7",
        "https://employer.example/#job7",
    ],
)
def test_generic_or_unsafe_urls_do_not_confirm_position(pair, url):
    for record in pair:
        attest_url(record, url)
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_source_listing_url_is_not_employer_evidence(pair):
    url = "https://board.example/jobs/7"
    for record in pair:
        record["source_url"] = url
        attest_url(record, url)
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


@pytest.mark.parametrize(
    "host",
    [
        "jobicy.com",
        "www.jobicy.com",
        "jobs.jobicy.com",
        "arbeitnow.com",
        "www.arbeitnow.com",
        "arbeitnow.co.uk",
        "jobs.arbeitnow.co.uk",
    ],
)
@pytest.mark.parametrize("proof_kind", ["url", "id"])
def test_known_board_host_cannot_attest_employer_position(pair, host, proof_kind):
    url = f"https://{host}/jobs/123"
    for record in pair:
        if proof_kind == "url":
            attest_url(record, url)
        else:
            attest_id(record)
            record["evidence"][0]["origin"] = url
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_url_query_is_part_of_position_identity(pair):
    attest_url(pair[0], "https://employer.example/jobs/detail?id=7")
    attest_url(pair[1], "https://employer.example/jobs/detail?id=8")
    assert compare_records(*pair)["outcome"] == "insufficient_evidence"


def test_url_canonicalization_keeps_identity(pair):
    attest_url(pair[0], "https://EMPLOYER.example:443/jobs/7/")
    attest_url(pair[1], "https://employer.example/jobs/7")
    assert compare_records(*pair)["outcome"] == "merge"


@pytest.mark.parametrize(
    "changes,field",
    [
        ({"work_mode": "onsite"}, "work_mode"),
        ({"eligible_countries": ["PL"]}, "eligible_countries"),
        ({"eligibility_scope": "unrestricted", "eligible_countries": None}, "eligibility_scope"),
        ({"team": "Analytics"}, "team"),
        ({"seniority": "Senior"}, "seniority"),
    ],
)
@pytest.mark.parametrize("confirmed", [False, True])
def test_explicit_conflicts_prevent_merge(pair, changes, field, confirmed):
    pair[0].update(team="Payments", seniority="Junior")
    pair[1].update(team="Payments", seniority="Junior")
    pair[1].update(changes)
    if confirmed:
        for record in pair:
            attest_id(record)
    result = compare_records(*pair)
    assert result["outcome"] == ("insufficient_evidence" if confirmed else "keep_separate")
    assert any(item["field"] == field for item in result["evidence"])
    assert result["reason_code"] == ("identity_conflict" if confirmed else "different_conditions")


def test_disjoint_onsite_cities_conflict(pair):
    for record in pair:
        record["work_mode"] = "onsite"
    pair[0]["office_cities"] = ["Košice"]
    pair[1]["office_cities"] = ["Bratislava"]
    assert compare_records(*pair)["outcome"] == "keep_separate"


@pytest.mark.parametrize("mode", ["onsite", "hybrid"])
@pytest.mark.parametrize(
    "field,values",
    [
        ("office_cities", (["Košice"], ["Bratislava"])),
        ("office_countries", (["SK"], ["PL"])),
    ],
)
def test_office_location_conflict_prevents_confirmed_merge(pair, mode, field, values):
    for record, value in zip(pair, values, strict=True):
        attest_id(record)
        record.update(work_mode=mode, **{field: value})
    result = compare_records(*pair)
    assert result["outcome"] == "insufficient_evidence"
    assert result["reason_code"] == "identity_conflict"
    assert any(item["field"] == field for item in result["evidence"])


@pytest.mark.parametrize("mode", ["onsite", "hybrid"])
def test_overlapping_office_locations_do_not_invent_conflict(pair, mode):
    for record in pair:
        attest_id(record)
        record["work_mode"] = mode
    pair[0]["office_cities"] = ["Košice", "Bratislava"]
    pair[1]["office_cities"] = ["Košice"]
    assert compare_records(*pair)["outcome"] == "merge"


@pytest.mark.parametrize("countries", [(None, None), (["SK"], None), (None, ["SK"])])
def test_unresolved_region_comparison_prevents_confirmed_merge(pair, countries):
    for record, value in zip(pair, countries, strict=True):
        attest_id(record)
        record["eligible_countries"] = value
    pair[0]["eligibility_raw"] = "Europe"
    pair[1]["eligibility_raw"] = "EMEA"
    result = compare_records(*pair)
    assert result["outcome"] == "insufficient_evidence"
    assert result["reason_code"] == "eligibility_unresolved"
    assert result["evidence"][-1]["kind"] == "unresolved"


def test_region_difference_without_identity_proof_keeps_existing_outcome(pair):
    for record in pair:
        record["eligible_countries"] = None
    pair[0]["eligibility_raw"] = "Europe"
    pair[1]["eligibility_raw"] = "EMEA"
    assert compare_records(*pair)["reason_code"] == "employer_position_unconfirmed"


def test_same_unresolved_region_is_not_a_known_difference(pair):
    for record in pair:
        attest_id(record)
        record.update(eligible_countries=None, eligibility_raw="Europe")
    assert compare_records(*pair)["outcome"] == "merge"


def test_unknown_conditions_do_not_invent_contradictions(pair):
    for record in pair:
        attest_id(record)
    pair[1].update(work_mode="unknown", eligibility_scope="unknown", eligible_countries=None)
    assert compare_records(*pair)["outcome"] == "merge"


def test_datasets_never_mix(pair):
    for record in pair:
        attest_id(record)
    pair[1]["dataset"] = "live"
    assert compare_records(*pair)["reason_code"] == "different_datasets"
    pair[0].pop("dataset")
    assert compare_records(*pair)["reason_code"] == "dataset_unknown"


def test_comparison_does_not_mutate_inputs(pair):
    for record in pair:
        attest_id(record)
    before = deepcopy(pair)
    compare_records(*pair)
    assert pair == before
