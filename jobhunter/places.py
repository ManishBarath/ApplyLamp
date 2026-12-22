"""Countries, currencies and what counts as home. Nothing here assumes where you live."""

import re

COUNTRIES = {  # name: how postings and forms write it
    "united states": r"united states(?: of america)?|\bu\.?s\.?a?\b\.?|\bamerica\b",
    "united kingdom": r"united kingdom|\bu\.?k\.?(?![a-z])|great britain|\bengland\b",
    "european union": r"european union|\be\.?u\.?(?![a-z])|\beurope\b",
    "uae": r"united arab emirates|\buae\b|\bdubai\b",
    **{
        name: rf"\b{name}\b"
        for name in (
            "india",
            "canada",
            "germany",
            "france",
            "netherlands",
            "ireland",
            "spain",
            "portugal",
            "italy",
            "poland",
            "sweden",
            "norway",
            "denmark",
            "finland",
            "switzerland",
            "austria",
            "belgium",
            "romania",
            "ukraine",
            "singapore",
            "australia",
            "new zealand",
            "japan",
            "south korea",
            "china",
            "israel",
            "brazil",
            "mexico",
            "argentina",
            "colombia",
            "chile",
            "nigeria",
            "kenya",
            "south africa",
            "egypt",
            "ghana",
            "pakistan",
            "bangladesh",
            "sri lanka",
            "nepal",
            "indonesia",
            "philippines",
            "vietnam",
            "malaysia",
            "thailand",
            "turkey",
            "estonia",
            "czech republic",
            "hungary",
            "greece",
        )
    },
}
CURRENCIES = {  # code: (sign, how pay is written)
    "INR": ("₹", r"₹|\bINR\b|\bRs\b\.?"),
    "USD": ("$", r"\bUS\$|(?<![A-Za-z])\$|\bUSD\b"),
    "EUR": ("€", r"€|\bEUR\b"),
    "GBP": ("£", r"£|\bGBP\b"),
    "CAD": ("CA$", r"\bCA?\$|\bCAD\b"),
    "AUD": ("A$", r"\bAU?\$|\bAUD\b"),
    "SGD": ("S$", r"\bS\$|\bSGD\b"),
    "BRL": ("R$", r"\bR\$|\bBRL\b"),
    "PLN": ("PLN ", r"\bPLN\b|zł"),
    "CHF": ("CHF ", r"\bCHF\b"),
    "JPY": ("¥", r"¥|\bJPY\b"),
    "NGN": ("₦", r"₦|\bNGN\b"),
    "KES": ("KES ", r"\bKES\b|\bKSh\b"),
    "ZAR": ("R", r"\bZAR\b|\bR(?=\s?\d)"),
    "PHP": ("₱", r"₱|\bPHP\b"),
    "AED": ("AED ", r"\bAED\b"),
}
_PAID_IN = {
    "india": "INR",
    "united kingdom": "GBP",
    "canada": "CAD",
    "australia": "AUD",
    "singapore": "SGD",
    "brazil": "BRL",
    "poland": "PLN",
    "switzerland": "CHF",
    "japan": "JPY",
    "nigeria": "NGN",
    "kenya": "KES",
    "south africa": "ZAR",
    "philippines": "PHP",
    "uae": "AED",
    **dict.fromkeys(
        (
            "european union",
            "germany",
            "france",
            "netherlands",
            "ireland",
            "spain",
            "portugal",
            "italy",
            "austria",
            "belgium",
            "finland",
            "greece",
            "estonia",
        ),
        "EUR",
    ),
}
HOURS = 173  # a month at 40 hours a week


def country(name):
    """The one name used here for a country, or the text itself in lower case."""
    text = str(name or "").strip().casefold()
    return next((known for known, pattern in COUNTRIES.items() if re.fullmatch(pattern, text, re.I)), text)


def pattern(name):
    """How a country, region or city is recognised in text."""
    return COUNTRIES.get(country(name)) or rf"(?<!\w){re.escape(str(name).strip())}(?!\w)"


def mentioned(text, extra=()):
    """The countries a text names. "us" in lower case is a word, not a country."""
    text = re.sub(r"\bus\b", " ", str(text or ""))
    return {name for name in {*COUNTRIES, *map(country, extra)} if name and re.search(pattern(name), text, re.I)}


def paid_in(home):
    return _PAID_IN.get(country(home), "USD")


def currencies_by_country():
    """For the setup page, which shows the currency while you type your country."""
    return dict(_PAID_IN)


def monthly(pay, code):
    """The lower end of the stated pay, per month and in this currency, or None if that is not stated."""
    pay = str(pay or "")
    amount = re.search(rf"(?:{CURRENCIES[code][1]})\s*(\d[\d,]*(?:\.\d+)?)\s*(k|lakhs?|lpa|l)?\b", pay, re.I)
    if not amount or re.search(r"\bdays?\b|daily", pay, re.I):
        return None
    unit = (
        amount[2]
        or (
            re.match(r"\s*(?:-|–|to)\s*[^\d]{0,5}\d[\d,.]*\s*(k|lakhs?|lpa|l)\b", pay[amount.end() :], re.I)
            or [None, None]
        )[1]
    )
    value = float(amount[1].replace(",", "")) * (1 if not unit else 1000 if unit.lower() == "k" else 100_000)
    for words, factor in (
        (r"hour|\bhr\b", HOURS),
        (r"week|\bwk\b", 52 / 12),
        (r"month|\bmo\b|lump sum", 1),
        (r"year|annum|annual|\byr\b|\blpa\b", 1 / 12),
    ):
        if re.search(words, pay, re.I):
            return value * factor
    return None
