from urllib.parse import urlsplit, urlunsplit

RULE_VERSION = "3"
_GENERIC_PATHS = {"jobs", "job", "careers", "career", "positions", "openings", "vacancies"}
_BOARD_HOSTS = {"jobicy.com", "arbeitnow.com", "arbeitnow.co.uk"}


def _text(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.split()).casefold()


def _position_url(value: object) -> str | None:
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or any(character.isspace() for character in value)
        ):
            return None
        port = parsed.port
        path = parsed.path.rstrip("/")
        if not path or path.rsplit("/", 1)[-1].casefold() in _GENERIC_PATHS:
            return None
        host = parsed.hostname.lower()
        if any(host == board or host.endswith(f".{board}") for board in _BOARD_HOSTS):
            return None
        if ":" in host:
            host = f"[{host}]"
        if port is not None and (parsed.scheme, port) not in {("http", 80), ("https", 443)}:
            host = f"{host}:{port}"
        return urlunsplit((parsed.scheme, host, path, parsed.query, ""))
    except ValueError:
        return None


def _attestation(record: dict, *, kind: str, field: str, value: object) -> dict | None:
    evidence = record.get("evidence")
    if not isinstance(evidence, list):
        return None
    source_url = _position_url(record.get("source_url"))
    for item in evidence:
        if not isinstance(item, dict):
            continue
        if item.get("kind") != kind or item.get("field") != field:
            continue
        origin = _position_url(item.get("origin"))
        if origin is None or origin == source_url:
            continue
        if kind == "verified_employer_url":
            if _position_url(item.get("value")) == value and origin == value:
                return item
        elif item.get("value") == value:
            return item
    return None


def _identity_proof(left: dict, right: dict) -> list[dict]:
    namespace = left.get("employer_identity_namespace")
    job_id = left.get("employer_job_id")
    if (
        isinstance(namespace, str)
        and namespace.strip()
        and isinstance(job_id, str)
        and job_id.strip()
        and namespace == right.get("employer_identity_namespace")
        and job_id == right.get("employer_job_id")
    ):
        identity = {"namespace": namespace, "id": job_id}
        witnesses = [
            _attestation(
                record, kind="verified_employer_identity", field="employer_job_id", value=identity
            )
            for record in (left, right)
        ]
        if all(witnesses):
            return [
                {
                    "kind": "shared_employer_identity",
                    "field": "employer_job_id",
                    "value": identity,
                    "origins": [item["origin"] for item in witnesses],
                }
            ]
    url = _position_url(left.get("employer_job_url"))
    if url is not None and url == _position_url(right.get("employer_job_url")):
        witnesses = [
            _attestation(record, kind="verified_employer_url", field="employer_job_url", value=url)
            for record in (left, right)
        ]
        if all(witnesses):
            return [
                {
                    "kind": "shared_employer_url",
                    "field": "employer_job_url",
                    "value": url,
                    "origins": [item["origin"] for item in witnesses],
                }
            ]
    return []


def _known_set(value: object) -> set[str] | None:
    if not isinstance(value, list) or not value:
        return None
    values = {_text(item) for item in value}
    return values if None not in values else None


def _contradictions(left: dict, right: dict) -> list[dict]:
    differences = []

    def add(field):
        differences.append(
            {
                "kind": "contradiction",
                "field": field,
                "left": left.get(field),
                "right": right.get(field),
            }
        )

    for field in ("team", "seniority"):
        before, after = _text(left.get(field)), _text(right.get(field))
        if before and after and before != after:
            add(field)
    before = _known_set(left.get("required_residence_countries"))
    after = _known_set(right.get("required_residence_countries"))
    if before and after and before != after:
        add("required_residence_countries")
    for field in ("work_authorization_requirement",):
        before, after = left.get(field), right.get(field)
        if before and after and before != "unknown" and after != "unknown" and before != after:
            add(field)
    before, after = left.get("office_visit_requirement"), right.get("office_visit_requirement")
    required = {"as_required", "occasional", "regular"}
    if (
        (before == "none" and after in required)
        or (after == "none" and before in required)
        or {before, after} == {"occasional", "regular"}
    ):
        add("office_visit_requirement")
    if (
        left.get("work_authorization_requirement")
        == right.get("work_authorization_requirement")
        == "specific_country"
    ):
        before, after = (
            left.get("work_authorization_country"),
            right.get("work_authorization_country"),
        )
        if before and after and before != after:
            add("work_authorization_country")
    for complete, partial in ((left, right), (right, left)):
        countries = _known_set(complete.get("eligible_countries"))
        inclusions = _known_set(partial.get("eligible_country_inclusions"))
        if (
            complete.get("eligibility_scope") == "restricted"
            and countries
            and inclusions
            and not inclusions <= countries
        ):
            add("eligible_country_inclusions")
    left_mode, right_mode = left.get("work_mode"), right.get("work_mode")
    known_modes = {"onsite", "hybrid", "remote"}
    if left_mode in known_modes and right_mode in known_modes and left_mode != right_mode:
        add("work_mode")
    if (left_mode == "remote" and right.get("office_presence_required") is True) or (
        right_mode == "remote" and left.get("office_presence_required") is True
    ):
        add("office_presence_required")
    scopes = {left.get("eligibility_scope"), right.get("eligibility_scope")}
    if scopes == {"restricted", "unrestricted"}:
        add("eligibility_scope")
    if left.get("eligibility_scope") == right.get("eligibility_scope") == "restricted":
        before = _known_set(left.get("eligible_countries"))
        after = _known_set(right.get("eligible_countries"))
        if before and after and before != after:
            add("eligible_countries")
    if left_mode in {"onsite", "hybrid"} and right_mode in {"onsite", "hybrid"}:
        for field in ("office_cities", "office_countries"):
            before = _known_set(left.get(field))
            after = _known_set(right.get(field))
            if before and after and before.isdisjoint(after):
                add(field)
    return differences


def _eligibility_unresolved(left: dict, right: dict) -> bool:
    if (
        left.get("eligibility_scope") != "restricted"
        or right.get("eligibility_scope") != "restricted"
    ):
        return False
    before, after = _text(left.get("eligibility_raw")), _text(right.get("eligibility_raw"))
    return bool(
        before
        and after
        and before != after
        and not (
            _known_set(left.get("eligible_countries"))
            and _known_set(right.get("eligible_countries"))
        )
    )


def _result(outcome: str, code: str, reason: str, evidence: list[dict]) -> dict:
    return {
        "outcome": outcome,
        "reason_code": code,
        "reason": reason,
        "evidence": evidence,
        "rule_version": RULE_VERSION,
    }


def compare_records(left: dict, right: dict) -> dict:
    """Compare normalized records using trusted upstream attestations, without network access."""
    if left.get("dataset") not in {"live", "demo"} or right.get("dataset") not in {"live", "demo"}:
        return _result(
            "insufficient_evidence",
            "dataset_unknown",
            "Неизвестно пространство данных одной из записей",
            [],
        )
    if left["dataset"] != right["dataset"]:
        return _result(
            "keep_separate",
            "different_datasets",
            "Демонстрационные и реальные записи не объединяются",
            [{"field": "dataset", "left": left["dataset"], "right": right["dataset"]}],
        )
    proof = _identity_proof(left, right)
    conflicts = _contradictions(left, right)
    if conflicts:
        if proof:
            return _result(
                "insufficient_evidence",
                "identity_conflict",
                "Общая позиция подтверждена, но существенные условия противоречат друг другу",
                proof + conflicts,
            )
        return _result(
            "keep_separate",
            "different_conditions",
            "Существенные условия различаются; общая позиция не подтверждена",
            conflicts,
        )
    if proof:
        if _eligibility_unresolved(left, right):
            return _result(
                "insufficient_evidence",
                "eligibility_unresolved",
                "Географические ограничения различаются, но их совместимость ещё не установлена",
                proof
                + [
                    {
                        "kind": "unresolved",
                        "field": "eligibility_raw",
                        "left": left.get("eligibility_raw"),
                        "right": right.get("eligibility_raw"),
                    }
                ],
            )
        return _result(
            "merge",
            "confirmed_employer_position",
            "Подтверждена общая позиция работодателя без известных противоречий",
            proof,
        )
    return _result(
        "insufficient_evidence",
        "employer_position_unconfirmed",
        "Нет подтверждения общей позиции работодателя; сходства названия и текста недостаточно",
        [],
    )
