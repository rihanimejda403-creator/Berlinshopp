"""Rule 1 guard for everything that goes to the PUBLIC channel.

Anything that mentions alcohol, tobacco/vapes, adult items, drugs, prices or
selling is not posted automatically. It is marked 'flagged' and waits for an
admin to read it. This is a safety net, not a replacement for human review:
it will flag some harmless news (e.g. "speed" or "wine bar") and can miss
creative spellings.
"""
from __future__ import annotations

import re

_CATEGORIES: dict[str, list[str]] = {
    "alcohol": [
        r"alkohol\w*", r"alcohol\w*", r"vodka", r"wodka", r"whiske?y", r"tequila", r"rum",
        r"gin", r"lik[öo]r\w*", r"liquor", r"schnaps", r"bier", r"beers?", r"wein", r"wines?",
        r"cocktails?", r"shots?", r"prosecco", r"sekt", r"spirituosen", r"open bar",
        r"free drinks?", r"freigetr[äa]nk\w*", r"happy hour",
    ],
    "tobacco_vape": [
        r"vap(e|es|ing|er)", r"e-?zigarett\w*", r"e-?cig\w*", r"liquids?", r"nikotin\w*",
        r"nicotine", r"tabak\w*", r"tobacco", r"shisha", r"hookah", r"juul", r"elf ?bar",
        r"einweg-?vape\w*", r"puffs?",
    ],
    "adult": [
        r"sex\w*", r"porn\w*", r"nude\w*", r"nackt\w*", r"bdsm", r"fetis(c)?h\w*", r"kink\w*",
        r"dildo\w*", r"vibrator\w*", r"toys?", r"xxx", r"onlyfans", r"escort\w*", r"bondage",
        r"latex", r"erotik\w*", r"erotic\w*",
    ],
    "drugs": [
        r"mdma", r"ecstasy", r"xtc", r"ketamin\w*", r"kokain", r"cocaine", r"coke", r"speed",
        r"lsd", r"weed", r"cannabis", r"kiffen", r"pillen", r"pills?", r"drogen", r"drugs?",
        r"ghb", r"poppers",
    ],
    "sales": [
        r"kaufen", r"bestell\w*", r"order now", r"buy now", r"for sale", r"zu verkaufen",
        r"dm (me|us)", r"pn an", r"preis\w*", r"prices?", r"rabatt\w*", r"discount\w*",
        r"lieferung", r"delivery", r"shop\w*",
    ],
}

_PRICE = re.compile(r"(\d+([.,]\d{1,2})?\s?(€|eur\b|euro\b))|(€\s?\d)", re.I)

_COMPILED = {
    cat: re.compile(r"(?<![\w-])(" + "|".join(words) + r")(?![\w])", re.I)
    for cat, words in _CATEGORIES.items()
}


def check(text: str) -> list[str]:
    """Return reasons like 'alcohol: vodka'. Empty list = clean."""
    reasons: list[str] = []
    for cat, rx in _COMPILED.items():
        found = sorted({m.group(1).lower() for m in rx.finditer(text or "")})
        if found:
            reasons.append(f"{cat}: {', '.join(found[:5])}")
    if _PRICE.search(text or ""):
        reasons.append("sales: price")
    return reasons


def is_clean(text: str) -> bool:
    return not check(text)


# ---------------------------------------------------------------------------
# Private group drops (rule 10). Products, prices and age-restricted items are
# allowed there; explicit material and drug wording are not. A hit BLOCKS the
# drop: the admin must rewrite it. This is NOT the public-channel check above.
_GROUP_BLOCK: dict[str, list[str]] = {
    "explicit": [
        r"porn\w*", r"nude\w*", r"nudes", r"nackt\w*", r"xxx", r"onlyfans", r"escort\w*",
        r"blowjob\w*", r"fick\w*", r"fuck\w*",
    ],
    "drugs": _CATEGORIES["drugs"],
}
_GROUP_COMPILED = {
    cat: re.compile(r"(?<![\w-])(" + "|".join(words) + r")(?![\w])", re.I)
    for cat, words in _GROUP_BLOCK.items()
}


def check_group(text: str) -> list[str]:
    """Reasons a private-group drop must not be posted. Empty list = OK."""
    reasons: list[str] = []
    for cat, rx in _GROUP_COMPILED.items():
        found = sorted({m.group(1).lower() for m in rx.finditer(text or "")})
        if found:
            reasons.append(f"{cat}: {', '.join(found[:5])}")
    return reasons
