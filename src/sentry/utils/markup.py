import re

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_HEX_ENTITY = re.compile(r"&#x([0-9a-f]+);?", re.IGNORECASE)
_DEC_ENTITY = re.compile(r"&#(\d+);?")
_NAMED_ENTITY = re.compile(r"&([a-z]+)(;?)", re.IGNORECASE)
# Named entities that can spell out a URL scheme or markup once decoded. Matched
# case-insensitively (covers legacy `&LT;`); over-matching only makes checks stricter.
_NAMED_ENTITIES = {
    "amp": "&",
    "colon": ":",
    "tab": "\t",
    "newline": "\n",
    "lt": "<",
    "gt": ">",
    "quot": '"',
    "apos": "'",
    "grave": "`",
}
# Legacy entities HTML decodes without a trailing `;`, even as a prefix (`&ltimg`).
_SEMICOLON_OPTIONAL_ENTITIES = ("amp", "lt", "gt", "quot")


def _decode_named(match: re.Match[str]) -> str:
    raw_name, semicolon = match.group(1), match.group(2)
    name = raw_name.lower()
    if semicolon and name in _NAMED_ENTITIES:
        return _NAMED_ENTITIES[name]
    for legacy in _SEMICOLON_OPTIONAL_ENTITIES:
        if name.startswith(legacy):
            return _NAMED_ENTITIES[legacy] + raw_name[len(legacy) :] + semicolon
    return match.group(0)


def _code_point(value: int) -> str:
    # The decoded form is only used for checks, so a null or out-of-range code
    # point decodes to nothing: `java&#0;script:` must still read as a scheme.
    return chr(value) if 0 < value <= 0x10FFFF else ""


def _decode_entities(value: str) -> str:
    """
    Decode numeric (`&#106;`, `&#x6A;`, with or without `;`) and the named
    entities above, repeating until stable so double-encoded values
    (`&amp;#106;`) are caught in case a downstream tool decodes more than once.
    """
    for _ in range(5):
        decoded = _HEX_ENTITY.sub(lambda m: _code_point(int(m.group(1), 16)), value)
        decoded = _DEC_ENTITY.sub(lambda m: _code_point(int(m.group(1))), decoded)
        decoded = _NAMED_ENTITY.sub(_decode_named, decoded)
        if decoded == value:
            break
        value = decoded
    return value


def normalize_markup_for_validation(value: str) -> str:
    """Decoded form used only for checks; callers store the original value."""
    return strip_control_characters(_decode_entities(value)).strip()


def strip_control_characters(value: str) -> str:
    return _CONTROL_CHARS.sub("", value)


def contains_markup_or_url(value: str) -> bool:
    """True if a display name contains HTML markup or a URL/script scheme."""
    lowered = normalize_markup_for_validation(value).lower()
    if "<" in lowered or ">" in lowered:
        return True
    compact = re.sub(r"\s+", "", lowered)
    return any(scheme in compact for scheme in ("http://", "https://", "javascript:", "vbscript:"))
