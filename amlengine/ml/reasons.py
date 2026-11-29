"""Turn a feature that drove a score into a plain-English sentence an analyst can check.

Each sentence compares the value with the customer's own usual level where
there is enough history, otherwise with what is typical for people or businesses.
"""
from __future__ import annotations

import math
import re

WHAT = {"in": "money received", "out": "money sent", "cash_deposit": "cash deposited",
        "cash_withdrawal": "cash withdrawn", "cross_border": "cross-border payments"}
COUNT_WHAT = {"in": ("payment received", "payments received"), "out": ("payment sent", "payments sent"),
              "cash_deposit": ("cash deposit", "cash deposits"), "cash_withdrawal": ("cash withdrawal", "cash withdrawals"),
              "cross_border": ("cross-border payment", "cross-border payments")}


def family(feature: str) -> str:
    """The feature without its window: in_amount_30d and in_amount_7d are one family."""
    return re.sub(r"_\d+d(_z)?$", lambda m: "_z" if m.group(1) else "", feature)


def _n(value: float, one: str, many: str) -> str:
    return f"{value:.0f} {one if round(value) == 1 else many}"
Z_WHAT = {"in_amount_7d_z": "money received", "out_amount_7d_z": "money sent", "count_7d_z": "the number of payments"}


def _compare(v: float, usual: float | None, own: bool, segment: str, money: bool) -> str:
    who = "this customer's usual level" if own else f"the typical level for {segment}"
    if usual is None or (isinstance(usual, float) and math.isnan(usual)):
        return ""
    if usual <= 0:
        return "; this customer usually has none" if own else f"; most {segment} have none"
    ratio = v / usual
    if ratio >= 1.5:
        return f", {ratio:.1f}x {who}"
    if ratio <= 0.5:
        u = f"{usual:,.0f}" if money else f"{usual:.0f}"
        return f", well below {who} ({u})"
    return f", close to {who}"


def sentence(feature: str, value: float, usual: float | None, own: bool, segment: str) -> str:
    """segment: 'people' or 'businesses'."""
    if (m := re.fullmatch(r"(in|out|cash_deposit|cash_withdrawal|cross_border)_amount_(\d+)d", feature)):
        what, w = WHAT[m.group(1)], m.group(2)
        return f"{what.capitalize()} in the last {w} days came to {value:,.0f}{_compare(value, usual, own, segment, True)}"
    if (m := re.fullmatch(r"(in|out|cash_deposit|cash_withdrawal|cross_border)_count_(\d+)d", feature)):
        (one, many), w = COUNT_WHAT[m.group(1)], m.group(2)
        return f"{_n(value, one, many)} in the last {w} days{_compare(value, usual, own, segment, False)}"
    if (m := re.fullmatch(r"(in|out)_counterparties_(\d+)d", feature)):
        verb = "paid this customer" if m.group(1) == "in" else "were paid by this customer"
        return f"{_n(value, 'party', 'different parties')} {verb} in the last {m.group(2)} days" \
               f"{_compare(value, usual, own, segment, False)}"
    if (m := re.fullmatch(r"high_risk_amount_share_(\d+)d", feature)):
        return f"{value:.0%} of the money moved in the last {m.group(1)} days involved FATF high-risk countries"
    if feature == "high_risk_count_90d":
        return f"{_n(value, 'payment', 'payments')} with FATF high-risk countries in the last 90 days"
    if feature in Z_WHAT:
        if value != value:  # NaN
            return f"Not enough history to compare this week's {Z_WHAT[feature]} with a normal week"
        side = "above" if value >= 0 else "below"
        return f"This week's {Z_WHAT[feature]} is far {side} this customer's normal week ({value:+.1f} on the z-scale)"
    if feature == "history_weeks":
        return f"Only {value:.0f} earlier weeks of history to compare with"
    if feature == "account_age_days":
        return f"The account is {value:.0f} days old"
    if feature == "customer_age_days":
        return f"The customer joined {value:.0f} days ago"
    if feature == "newest_account_age_days":
        return f"The customer's newest account is {value:.0f} days old" if value == value else "The customer has no account"
    if feature == "open_accounts":
        return f"{_n(value, 'account', 'accounts')} open"
    return f"{feature.replace('_', ' ')} is {value:,.2f}"
