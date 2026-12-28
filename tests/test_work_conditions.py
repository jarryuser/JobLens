from copy import deepcopy

import pytest

from joblens.adapters.work_conditions import extract_work_conditions


def extract(description="", **changes):
    return extract_work_conditions({"remote": False, "description": description, **changes})


@pytest.mark.parametrize(
    "description,mode",
    [
        ("Wir leben ein Hybrides Arbeitsmodell: Zusammenarbeit vor Ort.", "hybrid"),
        ("Location: Example City (hybrid)", "hybrid"),
        (
            "On-site Commitment: This role is 100% on-site at our Fictional City headquarters.",
            "onsite",
        ),
    ],
)
def test_positive_role_bound_modes(description, mode):
    result = extract(description)
    assert result["work_mode"] == mode
    assert result["office_presence_required"] is True
    assert any(e["value"]["quote"] in description for e in result["evidence"])


def test_terminal_location_marker_is_not_an_eligibility_country():
    result = extract(location="Example City, Hybrid")
    assert result["work_mode"] == "hybrid"
    assert result["eligible_countries"] is None
    assert result["evidence"][0]["origin"] == "location"


def test_regular_presence_does_not_invent_full_time_office_mode():
    result = extract("Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich.")
    assert result["office_presence_required"] is True
    assert result["work_mode"] == "unknown"


def test_full_residency_sentence_records_country_and_quote():
    sentence = (
        "Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
        "mit Wohnsitz in Deutschland."
    )
    result = extract(sentence)
    assert result["required_residence_countries"] == ["DE"]
    assert result["eligible_countries"] is None
    assert result["eligibility_scope"] == "unknown"
    assert any(fact["value"]["quote"] == sentence for fact in result["evidence"])


@pytest.mark.parametrize("suffix", [" oder Österreich.", ", Österreich.", " und Österreich.", ""])
def test_partial_or_extended_residency_is_not_a_complete_restriction(suffix):
    base = (
        "Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
        "mit Wohnsitz in Deutschland"
    )
    result = extract(base + suffix)
    assert result["eligible_countries"] is None
    assert result["required_residence_countries"] is None


@pytest.mark.parametrize(
    "description",
    [
        "Homeoffice-Möglichkeiten und flexible Arbeitszeiten.",
        "Remote-first setup with flexible hours.",
        "Support customers onsite and remotely.",
        "We build hybrid computer systems.",
        "Ability to work on-site in the office as required.",
        "This role involves regular travel and customer visits.",
        "Our office is in Germany.",
        "Remote work may be available.",
    ],
)
def test_ambiguous_mentions_do_not_create_facts(description):
    result = extract(description)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None
    assert result["eligible_countries"] is None


@pytest.mark.parametrize(
    "description",
    [
        "Nicht mehr: Wir leben ein Hybrides Arbeitsmodell.",
        "Wir leben ein Hybrides Arbeitsmodell nicht mehr.",
        "No longer: Location: Example City (hybrid)",
        "Not: On-site Commitment: This role is 100% on-site at our Fictional City headquarters.",
        "Nicht: Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich.",
    ],
)
def test_adjacent_negation_blocks_positive_pattern(description):
    result = extract(description)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None


@pytest.mark.parametrize(
    "description,location",
    [
        ("Wir leben ein Hybrides Arbeitsmodell.", None),
        ("Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich.", None),
        ("", "Example City, Hybrid"),
    ],
)
def test_remote_flag_conflict_does_not_create_false_office_rejection(description, location):
    result = extract(description, remote=True, location=location)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None
    assert any(e["kind"] == "conflicting_work_conditions" for e in result["evidence"])


def test_conflicting_explicit_modes_require_clarification():
    result = extract(
        "Location: Example City (hybrid). "
        "On-site Commitment: This role is 100% on-site at our Fictional City headquarters."
    )
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None


def test_bounded_second_pass_for_escaped_html_block_preserves_raw():
    raw = {
        "description": (
            "&lt;p&gt;&lt;strong&gt;Location:&lt;/strong&gt; Example City (hybrid)&lt;/p&gt;"
        ),
        "remote": False,
    }
    original = deepcopy(raw)
    result = extract_work_conditions(raw)
    assert result["work_mode"] == "hybrid"
    assert result["evidence"][0]["value"]["quote"] == "Location: Example City (hybrid)"
    assert raw == original


def test_true_remote_without_other_facts_is_preserved():
    result = extract(remote=True)
    assert result["work_mode"] == "remote"
    assert result["office_presence_required"] is None


@pytest.mark.parametrize(
    "description",
    [
        "Location: Remote or Fictional City (hybrid)",
        "Location: Fictional City (hybrid) or fully remote within Germany.",
        "Wir leben ein hybrides Arbeitsmodell oder arbeiten vollständig remote.",
        "Wir leben ein hybrides Arbeitsmodell, du kannst aber auch vollständig remote arbeiten.",
        (
            "Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich. "
            "Or fully remote is available."
        ),
    ],
)
def test_fully_remote_alternative_prevents_definite_office_facts(description):
    result = extract(description)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None


@pytest.mark.parametrize(
    "description",
    [
        "Location: Fictional City (hybrid) or remote",
        "Location: Fictional City (hybrid) or remote within Germany.",
        "Wir leben ein hybrides Arbeitsmodell oder remote arbeiten.",
    ],
)
def test_plain_remote_alternative_prevents_office_rejection(description):
    result = extract(description)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None
    assert any(e["kind"] == "uncertain_work_condition" for e in result["evidence"])


@pytest.mark.parametrize(
    "location", ["Remote or Fictional City, hybrid", "Remote oder Fictional City, hybrid"]
)
def test_location_remote_option_is_not_mandatory_hybrid(location):
    result = extract(location=location)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None
    assert any(
        e["origin"] == "location" and e["kind"] == "uncertain_work_condition"
        for e in result["evidence"]
    )


def test_country_exception_prevents_partial_country_restriction():
    result = extract(
        "Für diese Position berücksichtigen wir ausschließlich Bewerber:innen "
        "mit Wohnsitz in Deutschland. "
        "Alternativ ist eine Anstellung mit Wohnsitz in Polen möglich."
    )
    assert result["eligible_countries"] is None
    assert result["required_residence_countries"] is None
    assert result["eligibility_scope"] == "unknown"


@pytest.mark.parametrize(
    "description",
    [
        "Example: Location: Fictional City (hybrid)",
        "If Location: Fictional City (hybrid)",
        '"Location: Fictional City (hybrid)"',
        "Falls: Für diese Position ist eine regelmäßige Präsenz vor Ort erforderlich.",
        "Previously: Location: Fictional City (hybrid)",
        "Used to: Wir leben ein Hybrides Arbeitsmodell.",
        "Wenn: Location: Fictional City (hybrid)",
        "Если: Location: Fictional City (hybrid)",
        "&lt;script&gt;Location: Fictional City (hybrid)&lt;/script&gt;",
    ],
)
def test_quoted_conditional_or_unparsed_markup_is_not_a_fact(description):
    result = extract(description)
    assert result["work_mode"] == "unknown"
    assert result["office_presence_required"] is None
