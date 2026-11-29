"""Country names to ISO 3166-1 alpha-2 codes, including the names FATF and the UN use.

FATF and UN pages name countries in words ("Democratic People's Republic of Korea",
"Iran", "Türkiye"). The profile stores codes. `to_code` turns a name into a code,
or returns None when the text isn't a country, so prose that happens to mention a
place is never mistaken for a list entry.
"""
from __future__ import annotations

import re
import unicodedata

# code: official short name; extra spellings in ALIASES below.
NAMES = {
    "AF": "Afghanistan", "AX": "Åland Islands", "AL": "Albania", "DZ": "Algeria", "AS": "American Samoa",
    "AD": "Andorra", "AO": "Angola", "AI": "Anguilla", "AQ": "Antarctica", "AG": "Antigua and Barbuda",
    "AR": "Argentina", "AM": "Armenia", "AW": "Aruba", "AU": "Australia", "AT": "Austria", "AZ": "Azerbaijan",
    "BS": "Bahamas", "BH": "Bahrain", "BD": "Bangladesh", "BB": "Barbados", "BY": "Belarus", "BE": "Belgium",
    "BZ": "Belize", "BJ": "Benin", "BM": "Bermuda", "BT": "Bhutan", "BO": "Bolivia",
    "BQ": "Bonaire, Sint Eustatius and Saba", "BA": "Bosnia and Herzegovina", "BW": "Botswana",
    "BV": "Bouvet Island", "BR": "Brazil", "IO": "British Indian Ocean Territory", "BN": "Brunei Darussalam",
    "BG": "Bulgaria", "BF": "Burkina Faso", "BI": "Burundi", "CV": "Cabo Verde", "KH": "Cambodia",
    "CM": "Cameroon", "CA": "Canada", "KY": "Cayman Islands", "CF": "Central African Republic", "TD": "Chad",
    "CL": "Chile", "CN": "China", "CX": "Christmas Island", "CC": "Cocos (Keeling) Islands", "CO": "Colombia",
    "KM": "Comoros", "CG": "Congo", "CD": "Democratic Republic of the Congo", "CK": "Cook Islands",
    "CR": "Costa Rica", "CI": "Côte d'Ivoire", "HR": "Croatia", "CU": "Cuba", "CW": "Curaçao", "CY": "Cyprus",
    "CZ": "Czechia", "DK": "Denmark", "DJ": "Djibouti", "DM": "Dominica", "DO": "Dominican Republic",
    "EC": "Ecuador", "EG": "Egypt", "SV": "El Salvador", "GQ": "Equatorial Guinea", "ER": "Eritrea",
    "EE": "Estonia", "SZ": "Eswatini", "ET": "Ethiopia", "FK": "Falkland Islands", "FO": "Faroe Islands",
    "FJ": "Fiji", "FI": "Finland", "FR": "France", "GF": "French Guiana", "PF": "French Polynesia",
    "TF": "French Southern Territories", "GA": "Gabon", "GM": "Gambia", "GE": "Georgia", "DE": "Germany",
    "GH": "Ghana", "GI": "Gibraltar", "GR": "Greece", "GL": "Greenland", "GD": "Grenada", "GP": "Guadeloupe",
    "GU": "Guam", "GT": "Guatemala", "GG": "Guernsey", "GN": "Guinea", "GW": "Guinea-Bissau", "GY": "Guyana",
    "HT": "Haiti", "HM": "Heard Island and McDonald Islands", "VA": "Holy See", "HN": "Honduras",
    "HK": "Hong Kong", "HU": "Hungary", "IS": "Iceland", "IN": "India", "ID": "Indonesia", "IR": "Iran",
    "IQ": "Iraq", "IE": "Ireland", "IM": "Isle of Man", "IL": "Israel", "IT": "Italy", "JM": "Jamaica",
    "JP": "Japan", "JE": "Jersey", "JO": "Jordan", "KZ": "Kazakhstan", "KE": "Kenya", "KI": "Kiribati",
    "KP": "Democratic People's Republic of Korea", "KR": "Republic of Korea", "KW": "Kuwait",
    "KG": "Kyrgyzstan", "LA": "Lao People's Democratic Republic", "LV": "Latvia", "LB": "Lebanon",
    "LS": "Lesotho", "LR": "Liberia", "LY": "Libya", "LI": "Liechtenstein", "LT": "Lithuania",
    "LU": "Luxembourg", "MO": "Macao", "MG": "Madagascar", "MW": "Malawi", "MY": "Malaysia", "MV": "Maldives",
    "ML": "Mali", "MT": "Malta", "MH": "Marshall Islands", "MQ": "Martinique", "MR": "Mauritania",
    "MU": "Mauritius", "YT": "Mayotte", "MX": "Mexico", "FM": "Micronesia", "MD": "Moldova", "MC": "Monaco",
    "MN": "Mongolia", "ME": "Montenegro", "MS": "Montserrat", "MA": "Morocco", "MZ": "Mozambique",
    "MM": "Myanmar", "NA": "Namibia", "NR": "Nauru", "NP": "Nepal", "NL": "Netherlands", "NC": "New Caledonia",
    "NZ": "New Zealand", "NI": "Nicaragua", "NE": "Niger", "NG": "Nigeria", "NU": "Niue",
    "NF": "Norfolk Island", "MK": "North Macedonia", "MP": "Northern Mariana Islands", "NO": "Norway",
    "OM": "Oman", "PK": "Pakistan", "PW": "Palau", "PS": "Palestine", "PA": "Panama", "PG": "Papua New Guinea",
    "PY": "Paraguay", "PE": "Peru", "PH": "Philippines", "PN": "Pitcairn", "PL": "Poland", "PT": "Portugal",
    "PR": "Puerto Rico", "QA": "Qatar", "RE": "Réunion", "RO": "Romania", "RU": "Russian Federation",
    "RW": "Rwanda", "BL": "Saint Barthélemy", "SH": "Saint Helena", "KN": "Saint Kitts and Nevis",
    "LC": "Saint Lucia", "MF": "Saint Martin", "PM": "Saint Pierre and Miquelon",
    "VC": "Saint Vincent and the Grenadines", "WS": "Samoa", "SM": "San Marino",
    "ST": "Sao Tome and Principe", "SA": "Saudi Arabia", "SN": "Senegal", "RS": "Serbia", "SC": "Seychelles",
    "SL": "Sierra Leone", "SG": "Singapore", "SX": "Sint Maarten", "SK": "Slovakia", "SI": "Slovenia",
    "SB": "Solomon Islands", "SO": "Somalia", "ZA": "South Africa",
    "GS": "South Georgia and the South Sandwich Islands", "SS": "South Sudan", "ES": "Spain", "LK": "Sri Lanka",
    "SD": "Sudan", "SR": "Suriname", "SJ": "Svalbard and Jan Mayen", "SE": "Sweden", "CH": "Switzerland",
    "SY": "Syria", "TW": "Taiwan", "TJ": "Tajikistan", "TZ": "Tanzania", "TH": "Thailand", "TL": "Timor-Leste",
    "TG": "Togo", "TK": "Tokelau", "TO": "Tonga", "TT": "Trinidad and Tobago", "TN": "Tunisia", "TR": "Türkiye",
    "TM": "Turkmenistan", "TC": "Turks and Caicos Islands", "TV": "Tuvalu", "UG": "Uganda", "UA": "Ukraine",
    "AE": "United Arab Emirates", "GB": "United Kingdom", "US": "United States",
    "UM": "United States Minor Outlying Islands", "UY": "Uruguay", "UZ": "Uzbekistan", "VU": "Vanuatu",
    "VE": "Venezuela", "VN": "Viet Nam", "VG": "British Virgin Islands", "VI": "United States Virgin Islands",
    "WF": "Wallis and Futuna", "EH": "Western Sahara", "YE": "Yemen", "ZM": "Zambia", "ZW": "Zimbabwe",
    "XK": "Kosovo",
}

ALIASES = {
    "KP": ["DPRK", "North Korea", "Korea, Democratic People's Republic of",
           "Democratic People's Republic of Korea (DPRK)"],
    "KR": ["South Korea", "Korea, Republic of"],
    "IR": ["Islamic Republic of Iran", "Iran (Islamic Republic of)", "Iran, Islamic Republic of"],
    "SY": ["Syrian Arab Republic"],
    "RU": ["Russia"],
    "VN": ["Vietnam"],
    "LA": ["Lao PDR", "Laos"],
    "BO": ["Bolivia (Plurinational State of)", "Plurinational State of Bolivia"],
    "VE": ["Venezuela (Bolivarian Republic of)", "Bolivarian Republic of Venezuela"],
    "TZ": ["United Republic of Tanzania", "Tanzania, United Republic of"],
    "MD": ["Republic of Moldova"],
    "FM": ["Micronesia (Federated States of)", "Federated States of Micronesia"],
    "CD": ["DRC", "Congo, Democratic Republic of the", "Democratic Republic of Congo", "Congo (Kinshasa)"],
    "CG": ["Republic of the Congo", "Congo (Brazzaville)", "Congo, Republic of the"],
    "CI": ["Cote d'Ivoire", "Ivory Coast"],
    "CV": ["Cape Verde"],
    "CZ": ["Czech Republic"],
    "SZ": ["Swaziland"],
    "MK": ["Republic of North Macedonia", "Macedonia"],
    "TR": ["Turkey", "Turkiye", "Republic of Türkiye"],
    "MM": ["Burma"],
    "GB": ["United Kingdom of Great Britain and Northern Ireland", "UK", "Great Britain"],
    "US": ["United States of America", "USA"],
    "AE": ["UAE"],
    "PS": ["State of Palestine", "Palestine, State of"],
    "VA": ["Vatican City", "Holy See (Vatican City State)"],
    "BN": ["Brunei"],
    "GM": ["The Gambia", "Gambia, The"],
    "BS": ["The Bahamas", "Bahamas, The"],
    "NL": ["Kingdom of the Netherlands", "The Netherlands"],
    "PH": ["The Philippines"],
    "HK": ["Hong Kong, China", "Hong Kong SAR"],
    "MO": ["Macao, China", "Macau"],
    "TW": ["Chinese Taipei"],
    "SX": ["Sint Maarten (Dutch part)"],
    "MF": ["Saint Martin (French part)"],
    "CW": ["Curacao"],
}


def _key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("’", "'").replace("‘", "'").lower()
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    text = re.sub(r"^the ", "", re.sub(r"\s+", " ", text).strip())
    return text


_INDEX: dict[str, str] = {}
for _code, _name in NAMES.items():
    _INDEX[_key(_name)] = _code
    for _alt in ALIASES.get(_code, []):
        _INDEX[_key(_alt)] = _code


def to_code(text: str) -> str | None:
    """'Iran' -> 'IR'. Also accepts a bare two-letter code. None if `text` is not a country on its own."""
    if not text:
        return None
    raw = text.strip()
    if re.fullmatch(r"[A-Z]{2}", raw) and raw in NAMES:
        return raw
    k = _key(raw)
    if k in _INDEX:
        return _INDEX[k]
    # "Myanmar (Burma)", "Iran - statement": try without a trailing bracket or after a dash
    for part in (re.sub(r"\s*\(.*\)\s*$", "", raw), re.split(r"\s+[-–—:]\s+", raw)[0]):
        if part != raw and _key(part) in _INDEX:
            return _INDEX[_key(part)]
    return None


def name_of(code: str) -> str:
    return NAMES.get(code, code)
