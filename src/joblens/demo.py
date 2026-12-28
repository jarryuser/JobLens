from datetime import UTC, datetime


def demo_records(variant: str = "original") -> dict[str, list[dict]]:
    if variant not in {"original", "updated"}:
        raise ValueError("Unknown demo variant")

    observed_at = datetime.now(UTC).isoformat()
    entries = [
        ("demo_board_a", "101", "Python Developer", "Fictional Acme", "Košice", "onsite", ["SK"]),
        (
            "demo_board_b",
            "101",
            "Python Developer",
            "Fictional Acme",
            "Remote Slovakia",
            "remote",
            ["SK"],
        ),
        (
            "demo_board_a",
            "102",
            "Backend Engineer",
            "Fictional Pine",
            "Remote Poland",
            "remote",
            ["PL"],
        ),
        ("demo_board_b", "103", "Data Engineer", "Fictional River", None, "unknown", None),
    ]
    grouped = {"demo_board_a": [], "demo_board_b": []}
    for source, external_id, title, company, location, mode, countries in entries:
        description = f"A fictional {title} role for the JobLens demonstration."
        if variant == "updated" and source == "demo_board_a" and external_id == "101":
            description += " The role now includes PostgreSQL maintenance."
        raw = {
            "id": external_id,
            "title": title,
            "company": company,
            "description": description,
            "location": location,
            "work_mode": mode,
            "eligible_countries": countries,
        }
        grouped[source].append(
            {
                "dataset": "demo",
                "source": source,
                "external_id": external_id,
                "source_url": f"https://example.com/{source}/jobs/{external_id}",
                "title": title,
                "company_name": company,
                "description_text": description,
                "location_raw": location,
                "office_cities": ["Košice"] if mode == "onsite" else None,
                "office_countries": ["SK"] if mode == "onsite" else None,
                "work_mode": mode,
                "eligibility_scope": "restricted" if countries else "unknown",
                "eligible_countries": countries,
                "eligibility_raw": ", ".join(countries) if countries else None,
                "availability": "active",
                "evidence": [],
                "raw_payload": raw,
                "observed_at": observed_at,
            }
        )
    return grouped
