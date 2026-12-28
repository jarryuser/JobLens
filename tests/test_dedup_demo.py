from joblens.dedup import compare_records
from joblens.dedup_demo import dedup_demo_records
from joblens.models import NormalizedRecord


def test_fictional_examples_validate_and_conflict_changes_only_one_record():
    original = dedup_demo_records()
    conflicting = dedup_demo_records("conflicting")
    changed = []
    for source in original:
        for before, after in zip(original[source], conflicting[source], strict=True):
            NormalizedRecord.model_validate(before)
            NormalizedRecord.model_validate(after)
            before.pop("observed_at")
            after.pop("observed_at")
            if before != after:
                changed.append((source, after["external_id"]))
    assert changed == [("demo_dedup_b", "confirmed")]


def test_demo_proof_is_explicit_and_synthetic():
    for records in dedup_demo_records().values():
        for record in records:
            assert record["dataset"] == "demo"
            if record["external_id"] == "confirmed":
                assert record["evidence"][0]["kind"] == "verified_employer_identity"
                assert record["employer_identity_namespace"].startswith("demo:")
            else:
                assert not record["evidence"]


def test_demo_pairs_have_expected_decisions():
    original = dedup_demo_records()
    outcomes = [
        compare_records(left, right)["outcome"]
        for left, right in zip(
            original["demo_dedup_a"],
            original["demo_dedup_b"],
            strict=True,
        )
    ]
    assert outcomes == ["merge", "keep_separate", "insufficient_evidence"]
    conflict = dedup_demo_records("conflicting")
    result = compare_records(conflict["demo_dedup_a"][0], conflict["demo_dedup_b"][0])
    assert result["outcome"] == "insufficient_evidence"
    assert result["reason_code"] == "identity_conflict"
