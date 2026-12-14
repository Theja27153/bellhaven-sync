"""Helpers to compare addresses, names and phones. Only used for matching."""

import re

_STREET_WORDS = {
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
    "street": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr",
    "lane": "ln", "boulevard": "blvd", "court": "ct", "place": "pl", "circle": "cir",
    "highway": "hwy", "parkway": "pkwy", "terrace": "ter", "trail": "trl",
    "square": "sq", "pk": "pike", "saint": "st",
}
_UNIT = re.compile(r"\b(suite|ste|unit|apt|bldg|building|floor|rm|room)\b.*$")
_PO_BOX = re.compile(r"^\s*p\.?\s*o\.?\s*box\b", re.I)

_NAME_PHRASES = (
    (re.compile(r"\bhealth care\b"), "healthcare"),
    (re.compile(r"\bcentre\b"), "center"),
    (re.compile(r"\brehab\b"), "rehabilitation"),
)
_NAME_FILLER = {"of", "at", "the", "and"}

# website care offering -> CRM care_type
CARE_TYPES = {
    "assisted living": "Assisted Living",
    "memory support": "Memory Care",
    "short-term rehabilitation & nursing": "Skilled Nursing",
}


def is_po_box(street: str) -> bool:
    return bool(_PO_BOX.match(street or ""))


def street_key(street: str) -> str:
    # "1250 Northwest Franklin Street" -> "1250 nw franklin st"
    text = re.sub(r"[^\w\s]", " ", (street or "").lower())
    text = _UNIT.sub("", text)
    return " ".join(_STREET_WORDS.get(word, word) for word in text.split())


def name_key(name: str) -> frozenset[str]:
    text = re.sub(r"[^\w\s]", " ", (name or "").lower().replace("&", " and "))
    text = " ".join(text.split())
    for pattern, replacement in _NAME_PHRASES:
        text = pattern.sub(replacement, text)
    return frozenset(text.split()) - _NAME_FILLER


def zip_key(value: str) -> str:
    return re.sub(r"\D", "", value or "")[:5]


def phone_key(value: str) -> str:
    return re.sub(r"\D", "", value or "")[-10:]


def text_key(value: str) -> str:
    return " ".join((value or "").lower().split())


def crm_care_types(offerings: list[str]) -> list[str]:
    unknown = [o for o in offerings if text_key(o) not in CARE_TYPES]
    if unknown:
        raise ValueError(f"No CRM care type is mapped for website offering(s): {unknown}")
    return [CARE_TYPES[text_key(o)] for o in offerings]
