import re

from .common import html_to_text

_ESCAPED_BLOCK = re.compile(r"^\s*&lt;(?:p|div|section|article|h[1-6]|ul|ol)\b", re.I)
_NEGATION = re.compile(r"\b(?:nicht|kein\w*|not|never|no longer)\b", re.I)
_CONDITIONAL = re.compile(
    r"\b(?:if|wenn|falls|если|previously|früher|vormals|used to)\b|"
    r"\b(?:example|beispiel)\s*:",
    re.I,
)
_EXCEPTION = re.compile(
    r"\b(?:or|oder|alternativ\w*|except\w*|ausnahme\w*|ausgenommen|jedoch|aber|however)\b", re.I
)
_FULLY_REMOTE = re.compile(r"\b(?:fully|100\s*%|vollständig|komplett)\s+remote\b", re.I)
_REMOTE_ALTERNATIVE = re.compile(r"\b(?:or|oder)\b[^.!?\n]{0,80}\bremote\b", re.I)
_RULES = (
    (
        "german_hybrid_model",
        "work_mode",
        "hybrid",
        re.compile(r"\bWir leben ein hybrides Arbeitsmodell\b", re.I),
    ),
    (
        "labeled_hybrid_location",
        "work_mode",
        "hybrid",
        re.compile(r"\bLocation:\s*[^.!?\n]{1,180}\(hybrid\)", re.I),
    ),
    (
        "role_fully_onsite",
        "work_mode",
        "onsite",
        re.compile(
            r"\bOn-site Commitment:\s*This role is 100% on-site at our "
            r"[\w][\w\s.'’-]{0,80}? headquarters\b",
            re.I,
        ),
    ),
    (
        "role_regular_presence",
        "office_presence_required",
        True,
        re.compile(
            r"\bFür diese Position ist eine regelmäßige Präsenz vor Ort erforderlich"
            r"(?=[.!](?:\s|$)|$)",
            re.I,
        ),
    ),
    (
        "role_germany_residency",
        "required_residence_countries",
        ["DE"],
        re.compile(
            r"\bFür diese Position berücksichtigen wir ausschließlich Bewerber:innen "
            r"mit Wohnsitz in Deutschland\.(?=\s|$)",
            re.I,
        ),
    ),
)


def _negated(text: str, match: re.Match) -> bool:
    prefix = text[max(0, match.start() - 70) : match.start()]
    suffix = text[match.end() : match.end() + 40]
    return bool(
        _NEGATION.search(prefix)
        or _CONDITIONAL.search(prefix)
        or prefix.rstrip().endswith(('"', "'", "«", "„", "“"))
        or re.match(r"\s+(?:nicht mehr|no longer|not)\b", suffix, re.I)
    )


def extract_work_conditions(raw: dict) -> dict:
    description = raw.get("description")
    text = html_to_text(description) if isinstance(description, str) else None
    if text and _ESCAPED_BLOCK.match(description):
        text = html_to_text(text)
    text = text or ""
    if re.search(r"<[^>]+>", text):
        text = ""
    facts = []
    location = raw.get("location")
    if isinstance(location, str) and re.search(r",\s*hybrid\s*$", location, re.I):
        facts.append(
            {
                "field": "work_mode",
                "kind": "uncertain_work_condition"
                if re.search(r"\bremote\b", location, re.I)
                else "explicit_work_condition",
                "value": {
                    "value": "hybrid",
                    "quote": location,
                    "rule": "labeled_hybrid_location_suffix",
                },
                "origin": "location",
            }
        )
    for rule, field, value, pattern in _RULES:
        for match in pattern.finditer(text):
            if not _negated(text, match):
                context = text[match.start() : match.end() + 120]
                remote_alternative = field in {"work_mode", "office_presence_required"} and bool(
                    _REMOTE_ALTERNATIVE.search(context)
                )
                uncertain = (
                    (
                        field == "required_residence_countries"
                        and bool(_EXCEPTION.search(text[match.end() : match.end() + 200]))
                    )
                    or (field == "work_mode" and "remote" in match.group().casefold())
                    or remote_alternative
                )
                facts.append(
                    {
                        "field": field,
                        "kind": "uncertain_work_condition"
                        if uncertain
                        else "explicit_work_condition",
                        "value": {
                            "value": value,
                            "quote": context if remote_alternative else match.group(),
                            "rule": rule,
                        },
                        "origin": "description",
                    }
                )
    explicit = [fact for fact in facts if fact["kind"] == "explicit_work_condition"]
    modes = {fact["value"]["value"] for fact in explicit if fact["field"] == "work_mode"}
    presence = bool(modes) or any(fact["field"] == "office_presence_required" for fact in explicit)
    uncertain_mode = any(
        fact["kind"] == "uncertain_work_condition"
        and fact["field"] in {"work_mode", "office_presence_required"}
        for fact in facts
    )
    conflict = (
        len(modes) > 1
        or (raw.get("remote") is True and presence)
        or uncertain_mode
        or (presence and bool(_FULLY_REMOTE.search(text)))
    )
    mode = "remote" if raw.get("remote") is True else "unknown"
    if len(modes) == 1:
        mode = next(iter(modes))
    if conflict:
        mode = "unknown"
        facts.append(
            {
                "field": "work_mode",
                "kind": "conflicting_work_conditions",
                "value": {
                    "remote": raw.get("remote"),
                    "modes": sorted(modes),
                    "office_presence_required": presence,
                },
                "origin": "description",
            }
        )
    countries = (
        ["DE"]
        if any(fact["field"] == "required_residence_countries" for fact in explicit)
        else None
    )
    frequency = "unknown"
    if presence and not conflict:
        frequency = (
            "regular"
            if mode == "onsite"
            or any(
                fact["field"] == "office_presence_required"
                and fact["value"]["rule"] == "role_regular_presence"
                for fact in explicit
            )
            else "as_required"
        )
    return {
        "work_mode": mode,
        "office_presence_required": None if conflict or not presence else True,
        "office_visit_requirement": frequency,
        "required_residence_countries": countries,
        "eligibility_scope": "unknown",
        "eligible_countries": None,
        "eligibility_raw": None,
        "evidence": facts,
    }
