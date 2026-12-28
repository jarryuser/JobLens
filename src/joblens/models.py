import math
from datetime import UTC, datetime
from typing import Annotated, Literal

import pycountry
from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

NonEmptyString = Annotated[str, StringConstraints(strict=True, min_length=1, pattern=r"\S")]


def _validate_country(value: str) -> str:
    if pycountry.countries.get(alpha_2=value) is None:
        raise ValueError("country must be an assigned ISO 3166-1 alpha-2 code")
    return value


CountryCode = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^[A-Z]{2}$"),
    AfterValidator(_validate_country),
]
NORMALIZATION_VERSION = "5"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: NonEmptyString
    kind: NonEmptyString
    value: JsonValue
    origin: NonEmptyString


class NormalizedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: Literal["live", "demo"]
    source: NonEmptyString
    external_id: NonEmptyString
    source_url: AnyHttpUrl
    title: NonEmptyString
    company_name: NonEmptyString
    team: NonEmptyString | None = None
    seniority: NonEmptyString | None = None
    description_text: str | None = None
    location_raw: str | None = None
    office_cities: list[NonEmptyString] | None = None
    office_countries: list[CountryCode] | None = None
    work_mode: Literal["onsite", "hybrid", "remote", "unknown"] = "unknown"
    office_presence_required: bool | None = None
    eligibility_scope: Literal["unknown", "restricted", "unrestricted"] = "unknown"
    eligible_countries: list[CountryCode] | None = None
    eligible_country_inclusions: list[CountryCode] | None = None
    eligibility_raw: str | None = None
    required_residence_countries: list[CountryCode] | None = None
    work_authorization_requirement: Literal[
        "unknown", "work_country", "residence_country", "specific_country"
    ] = "unknown"
    work_authorization_country: CountryCode | None = None
    office_visit_requirement: Literal["unknown", "none", "occasional", "regular", "as_required"] = (
        "unknown"
    )
    employer_identity_namespace: NonEmptyString | None = None
    employer_job_id: NonEmptyString | None = None
    employer_job_url: AnyHttpUrl | None = None
    evidence: list[Evidence]
    published_at: datetime | None = None
    source_updated_at: datetime | None = None
    expires_at: datetime | None = None
    availability: Literal["active", "closed", "unknown"] = "unknown"
    raw_payload: dict[str, JsonValue]
    observed_at: datetime

    @model_validator(mode="before")
    @classmethod
    def reject_incompatible_storage_values(cls, value):
        pending = [value]
        visited = set()
        while pending:
            item = pending.pop()
            if isinstance(item, str):
                if "\x00" in item or any(0xD800 <= ord(char) <= 0xDFFF for char in item):
                    raise ValueError("record contains text unsupported by PostgreSQL")
            elif isinstance(item, float) and not math.isfinite(item):
                raise ValueError("record contains a non-finite number")
            elif isinstance(item, (dict, list, tuple, BaseModel)):
                if id(item) in visited:
                    continue
                visited.add(id(item))
                if isinstance(item, BaseModel):
                    pending.extend(item.__dict__.values())
                elif isinstance(item, dict):
                    pending.extend(item.keys())
                    pending.extend(item.values())
                else:
                    pending.extend(item)
        return value

    @field_validator("source", "external_id", "title", "company_name")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value

    @field_validator("observed_at", "published_at", "source_updated_at", "expires_at")
    @classmethod
    def normalize_time(cls, value: datetime | None) -> datetime | None:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("timestamp must include a timezone")
            return value.astimezone(UTC)
        return value

    @model_validator(mode="after")
    def validate_identity_and_eligibility(self) -> "NormalizedRecord":
        live_sources = {"arbeitnow", "jobicy"}
        if self.dataset == "live" and self.source not in live_sources:
            raise ValueError("unsupported live source")
        if self.dataset == "demo" and self.source in live_sources:
            raise ValueError("demo records require a separate source name")
        if bool(self.employer_job_id) != bool(self.employer_identity_namespace):
            raise ValueError("employer job ID and its namespace must be supplied together")
        if self.eligible_countries and self.eligibility_scope != "restricted":
            raise ValueError("country restrictions require restricted eligibility")
        if self.eligibility_scope == "unrestricted" and self.eligible_countries is not None:
            raise ValueError("unrestricted eligibility must not contain a country list")
        if self.required_residence_countries == [] or self.eligible_country_inclusions == []:
            raise ValueError("country lists must be nonempty when supplied")
        if (self.work_authorization_requirement == "specific_country") != (
            self.work_authorization_country is not None
        ):
            raise ValueError("a specific authorization requirement needs exactly one country")
        return self
