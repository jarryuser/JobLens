from datetime import UTC, datetime


def dedup_demo_records(variant: str = "original") -> dict[str, list[dict]]:
    if variant not in {"original", "conflicting"}:
        raise ValueError("Unknown dedup demonstration variant")
    observed_at = datetime.now(UTC).isoformat()
    grouped = {"demo_dedup_a": [], "demo_dedup_b": []}
    for source in grouped:
        for scenario, company in (
            ("confirmed", "Fictional Lantern"),
            ("different_conditions", "Fictional Meadow"),
            ("insufficient", "Fictional Harbor"),
        ):
            mode = (
                "onsite"
                if scenario == "different_conditions" and source.endswith("a")
                else "remote"
            )
            countries = ["SK"]
            if variant == "conflicting" and scenario == "confirmed" and source.endswith("b"):
                countries = ["PL"]
            description = "A fictional Python role used only to demonstrate comparison rules."
            record = {
                "dataset": "demo",
                "source": source,
                "external_id": scenario,
                "source_url": f"https://example.com/{source}/{scenario}",
                "title": "Python Developer",
                "company_name": company,
                "description_text": description,
                "work_mode": mode,
                "eligibility_scope": "restricted",
                "eligible_countries": countries,
                "evidence": [],
                "raw_payload": {
                    "scenario": scenario,
                    "description": description,
                    "mode": mode,
                    "countries": countries,
                },
                "observed_at": observed_at,
            }
            if scenario == "confirmed":
                namespace = "demo:fictional-lantern"
                employer_id = "python-42"
                employer_url = "https://example.com/employers/lantern/jobs/python-42"
                record.update(
                    employer_identity_namespace=namespace,
                    employer_job_id=employer_id,
                    employer_job_url=employer_url,
                )
                record["evidence"].append(
                    {
                        "field": "employer_job_id",
                        "kind": "verified_employer_identity",
                        "value": {"namespace": namespace, "id": employer_id},
                        "origin": employer_url,
                    }
                )
            grouped[source].append(record)
    return grouped
