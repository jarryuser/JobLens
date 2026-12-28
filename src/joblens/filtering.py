from collections.abc import Callable
from typing import Annotated, Literal

import pycountry
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

City = Annotated[str, StringConstraints(strict=True, min_length=1, pattern=r"\S")]
Status = Literal["match", "mismatch", "unknown"]


class SearchProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cities: list[City] = Field(default_factory=list)
    country: str | None = None
    residence_country: str | None = None
    work_authorization: dict[str, Literal["yes", "no", "unknown"]] = Field(default_factory=dict)
    office_visits: Literal["unknown", "none", "occasional", "regular"] = "unknown"
    work_modes: list[Literal["onsite", "hybrid", "remote"]] = Field(default_factory=list)
    hide_applied: bool = False

    @field_validator("country", "residence_country")
    @classmethod
    def country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        if len(value) != 2 or pycountry.countries.get(alpha_2=value) is None:
            raise ValueError("country must be an assigned ISO 3166-1 alpha-2 code")
        return value

    @field_validator("work_authorization", mode="before")
    @classmethod
    def authorization_countries(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = {}
        for key, authorization in value.items():
            if not isinstance(key, str):
                raise ValueError("authorization country must be an ISO 3166-1 alpha-2 code")
            country = cls.country_code(key)
            if country in normalized:
                raise ValueError("duplicate authorization country")
            normalized[country] = authorization
        return normalized


def _text(value: str) -> str:
    return " ".join(value.split()).casefold()


def _evidence(record: dict, *fields: str) -> list[dict]:
    result = []
    for field in fields:
        item = {
            "record_id": record["record_id"],
            "version_id": record["version_id"],
            "field": field,
            "value": record["data"].get(field),
        }
        source_facts = [
            fact
            for fact in record["data"].get("evidence", [])
            if fact.get("field") == field
            and fact.get("kind")
            in {
                "explicit_work_condition",
                "uncertain_work_condition",
                "conflicting_work_conditions",
                "country_normalization",
            }
        ]
        if source_facts:
            item["source_evidence"] = source_facts
        result.append(item)
    return result


def _location(record: dict, profile: SearchProfile) -> tuple[Status, str]:
    data = record["data"]
    mode = data.get("work_mode")
    if mode == "remote":
        return "match", "Удалённая работа не ограничена городом офиса; страна проверяется отдельно"
    if mode not in {"onsite", "hybrid"}:
        return (
            "unknown",
            "Неизвестен формат работы: нельзя установить необходимость посещения офиса",
        )
    cities = data.get("office_cities")
    if not cities:
        return "unknown", "Город обязательного офиса не указан"
    desired = {_text(city) for city in profile.cities}
    matched = [city for city in cities if _text(city) in desired]
    if matched:
        return "match", f"Офис в подходящем городе: {', '.join(matched)}"
    return "mismatch", f"Обязательный офис в другом городе: {', '.join(cities)}"


def _country(record: dict, profile: SearchProfile) -> tuple[Status, str]:
    data = record["data"]
    scope = data.get("eligibility_scope")
    countries = data.get("eligible_countries") if scope == "restricted" else None
    included = profile.country in (data.get("eligible_country_inclusions") or [])
    if included and countries and profile.country not in countries:
        return "unknown", "Подтверждённое включение страны противоречит полному списку стран"
    if included:
        return "match", f"{profile.country} входит в подтверждённую географию вакансии"
    if scope == "unrestricted":
        return "match", "Источник явно разрешает работу без ограничения страны"
    if scope == "restricted":
        countries = data.get("eligible_countries")
        if countries:
            if profile.country in countries:
                return "match", f"Работа из {profile.country} разрешена"
            return "mismatch", f"Работа разрешена только из: {', '.join(countries)}"
        raw = data.get("eligibility_raw")
        if raw:
            if raw.strip().casefold() == "emea":
                return (
                    "unknown",
                    "Источник указывает регион EMEA; "
                    f"отдельного подтверждения работы из {profile.country} нет",
                )
            return "unknown", f"Указано ограничение «{raw}», допустимость страны ещё не установлена"
    return "unknown", "Неизвестно, разрешена ли работа из выбранной страны"


def _residence(record: dict, profile: SearchProfile) -> tuple[Status, str]:
    countries = record["data"].get("required_residence_countries")
    if not countries:
        return "unknown", "Требование к стране проживания не установлено"
    if profile.residence_country is None:
        return "unknown", "В профиле не указана страна проживания"
    if profile.residence_country in countries:
        return "match", f"В профиле указано проживание в {profile.residence_country}"
    return "mismatch", (
        f"В профиле указано проживание в {profile.residence_country}, "
        f"требуется: {', '.join(countries)}"
    )


def _authorization(record: dict, profile: SearchProfile) -> tuple[Status, str]:
    data = record["data"]
    requirement = data.get("work_authorization_requirement", "unknown")
    country = {
        "work_country": profile.country,
        "residence_country": profile.residence_country,
        "specific_country": data.get("work_authorization_country"),
    }.get(requirement)
    if not country:
        return "unknown", "Не установлена страна для проверки права на работу"
    authorization = profile.work_authorization.get(country, "unknown")
    if authorization == "yes":
        return "match", f"В профиле указано право на работу в {country}"
    if authorization == "no":
        return "mismatch", f"В профиле указано отсутствие права на работу в {country}"
    return "unknown", f"В профиле не установлено право на работу в {country}"


def _visit_requirement(data: dict) -> str:
    requirement = data.get("office_visit_requirement", "unknown")
    if requirement != "unknown":
        return requirement
    if data.get("work_mode") == "onsite":
        return "regular"
    if data.get("office_presence_required") is True or data.get("work_mode") == "hybrid":
        return "as_required"
    return "unknown"


def _office_visits(record: dict, profile: SearchProfile) -> tuple[Status, str]:
    requirement = _visit_requirement(record["data"])
    preference = profile.office_visits
    if requirement == "none":
        return "match", "Посещение офиса не требуется"
    if requirement == "unknown":
        return "unknown", "Частота посещения офиса не установлена"
    if preference == "unknown":
        return "unknown", "В профиле не указана готовность посещать офис"
    if preference == "none":
        return "mismatch", "В профиле указано отсутствие готовности посещать офис"
    if requirement == "as_required":
        return "unknown", "Частота обязательных посещений офиса не установлена"
    if requirement == "regular" and preference == "occasional":
        return "mismatch", "В профиле указана готовность только к редким посещениям офиса"
    return "match", "В профиле указана готовность к требуемой частоте посещений офиса"


def _mode(record: dict, profile: SearchProfile) -> tuple[Status, str]:
    data = record["data"]
    mode = data.get("work_mode")
    presence = data.get("office_presence_required")
    if mode == "remote" and presence is True:
        return "unknown", "Удалённый формат противоречит требованию обязательного присутствия"
    if mode not in {"onsite", "hybrid", "remote"}:
        if presence is True and set(profile.work_modes) == {"remote"}:
            return (
                "mismatch",
                "Явно требуется присутствие; полностью удалённая работа не подходит",
            )
        return "unknown", "Формат работы не установлен"
    if mode in profile.work_modes:
        return "match", f"Подходит формат работы: {mode}"
    return "mismatch", f"Не подходит формат работы: {mode}"


def _aggregate(
    records: list[dict],
    profile: SearchProfile,
    criterion: str,
    fields: tuple[str, ...],
    check: Callable[[dict, SearchProfile], tuple[Status, str]],
    profile_evidence: dict | None = None,
) -> dict:
    evaluations = [check(record, profile) for record in records]
    statuses = {status for status, _ in evaluations}
    if {"match", "mismatch"} <= statuses:
        status, code = "unknown", "conflicting_sources"
        text = f"Источники расходятся по критерию {criterion}; нужно уточнение"
    else:
        status = (
            "mismatch"
            if "mismatch" in statuses
            else "unknown"
            if "unknown" in statuses
            else "match"
        )
        code = f"{criterion}_{status}"
        text = "; ".join(dict.fromkeys(text for _, text in evaluations))
    result = {
        "code": code,
        "status": status,
        "text": text,
        "evidence": [item for record in records for item in _evidence(record, *fields)],
    }
    if profile_evidence is not None:
        result["profile_evidence"] = profile_evidence
    return result


def evaluate_job(
    records: list[dict],
    profile: SearchProfile,
    *,
    applications: list[dict] | None = None,
    requires_review: bool = False,
) -> dict:
    if not records:
        return {
            "status": "unknown",
            "reasons": [
                {
                    "code": "no_records",
                    "status": "unknown",
                    "text": "Нет исходных записей для проверки",
                    "evidence": [],
                }
            ],
        }
    reasons = []
    for selected, criterion, fields, check in (
        (profile.cities, "location", ("work_mode", "office_cities"), _location),
        (
            profile.country,
            "country",
            (
                "eligibility_scope",
                "eligible_countries",
                "eligible_country_inclusions",
                "eligibility_raw",
            ),
            _country,
        ),
        (profile.work_modes, "work_mode", ("work_mode", "office_presence_required"), _mode),
    ):
        if selected:
            reasons.append(_aggregate(records, profile, criterion, fields, check))
    if any(record["data"].get("required_residence_countries") for record in records):
        reasons.append(
            _aggregate(
                records,
                profile,
                "residence",
                ("required_residence_countries",),
                _residence,
                {"residence_country": profile.residence_country},
            )
        )
    requirements = {
        record["data"].get("work_authorization_requirement", "unknown") for record in records
    }
    if requirements - {"unknown"}:
        profile_evidence = {}
        countries = set()
        if "work_country" in requirements:
            profile_evidence["country"] = profile.country
            countries.add(profile.country)
        if "residence_country" in requirements:
            profile_evidence["residence_country"] = profile.residence_country
            countries.add(profile.residence_country)
        if "specific_country" in requirements:
            countries.update(
                record["data"].get("work_authorization_country")
                for record in records
                if record["data"].get("work_authorization_requirement") == "specific_country"
            )
        countries.discard(None)
        if countries:
            profile_evidence["work_authorization"] = {
                country: profile.work_authorization.get(country, "unknown")
                for country in sorted(countries)
            }
        reasons.append(
            _aggregate(
                records,
                profile,
                "work_authorization",
                ("work_authorization_requirement", "work_authorization_country"),
                _authorization,
                profile_evidence,
            )
        )
    visit_requirements = {
        record["data"].get("office_visit_requirement", "unknown") for record in records
    }
    if visit_requirements - {"unknown"} or profile.office_visits != "unknown":
        checks_preference = any(
            _visit_requirement(record["data"]) in {"occasional", "regular", "as_required"}
            for record in records
        )
        profile_evidence = {"office_visits": profile.office_visits} if checks_preference else {}
        reasons.append(
            _aggregate(
                records,
                profile,
                "office_visits",
                ("office_visit_requirement", "office_presence_required", "work_mode"),
                _office_visits,
                profile_evidence,
            )
        )
    if any(record["data"].get("availability") == "closed" for record in records):
        states = {record["data"].get("availability", "unknown") for record in records}
        status = "mismatch" if states == {"closed"} else "unknown"
        reasons.append(
            {
                "code": "closed_position" if status == "mismatch" else "conflicting_sources",
                "status": status,
                "text": "Вакансия закрыта"
                if status == "mismatch"
                else "Состояние вакансии различается между источниками",
                "evidence": [
                    item for record in records for item in _evidence(record, "availability")
                ],
            }
        )
    if requires_review:
        reasons.append(
            {
                "code": "dedup_requires_review",
                "status": "unknown",
                "text": "Объединённая вакансия требует повторной проверки условий",
                "evidence": [item for record in records for item in _evidence(record, "dataset")],
            }
        )
    demo_only = all(record["data"].get("dataset") == "demo" for record in records)
    by_id = {record["record_id"]: record for record in records}
    accepted = [
        application
        for application in applications or []
        if demo_only
        and application.get("dataset") == "demo"
        and application.get("source_record_id") in by_id
    ]
    if accepted:
        details = ""
        if len(accepted) == 1:
            details = f" от {accepted[0].get('applied_at', 'неизвестной даты')}"
        reasons.append(
            {
                "code": "already_applied",
                "status": "mismatch" if profile.hide_applied else "match",
                "text": f"Уже откликался: есть демонстрационный отклик{details}, без личных данных",
                "evidence": [
                    {
                        "record_id": application["source_record_id"],
                        "version_id": by_id[application["source_record_id"]]["version_id"],
                        "field": "demo_application",
                        "value": {
                            key: application.get(key) for key in ("id", "status", "applied_at")
                        },
                    }
                    for application in accepted
                ],
            }
        )
    if len(accepted) != len(applications or []):
        reasons.append(
            {
                "code": "demo_application_ignored",
                "status": "unknown",
                "text": "Отклики вне демонстрационного набора этой вакансии не применяются",
                "evidence": [item for record in records for item in _evidence(record, "dataset")],
            }
        )
    elif not accepted and profile.hide_applied:
        reasons.append(
            {
                "code": "no_demo_application",
                "status": "match",
                "text": "Демонстрационных откликов нет",
                "evidence": [],
            }
        )
    statuses = {reason["status"] for reason in reasons}
    status = (
        "mismatch" if "mismatch" in statuses else "unknown" if "unknown" in statuses else "match"
    )
    return {"status": status, "reasons": reasons}
