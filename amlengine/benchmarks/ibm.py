"""IBM "Transactions for Anti Money Laundering (AML)" (Kaggle), mapped onto our transaction schema.

The files (e.g. HI-Small_Trans.csv) are not downloaded by this project: pass the
path to a copy you have. Use them only if the dataset's licence allows your use;
check the licence on the dataset's Kaggle page before relying on it.

Each IBM row is one payment between two accounts. It becomes two of our
transactions: an outgoing one on the paying account and an incoming one on the
receiving account, both carrying the row's `Is Laundering` label. IBM accounts
have no customer records, so each account stands for one customer
("<bank>-<account>"). Countries are not in the data: counterparty_country is
empty and cross_border is false.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

IBM_COLUMNS = ["Timestamp", "From Bank", "Account", "To Bank", "Account", "Amount Received", "Receiving Currency",
               "Amount Paid", "Payment Currency", "Payment Format", "Is Laundering"]
TYPES = {  # payment format -> (outgoing type, incoming type, channel)
    "Wire": ("wire_out", "wire_in", "swift"),
    "Cash": ("cash_withdrawal", "cash_deposit", "branch"),
    "Credit Card": ("card_payment", "transfer_in", "card"),
}
DEFAULT = ("transfer_out", "transfer_in", "online")  # ACH, Cheque, Reinvestment, Bitcoin


@dataclass
class IBMData:
    path: Path
    rows_read: int
    transactions: list[dict]   # our schema, plus 'laundering' (bool) and 'ibm_row' (int)

    @property
    def laundering_rows(self) -> int:
        return len({t["ibm_row"] for t in self.transactions if t["laundering"]})


def _ts(raw: str) -> datetime:
    for fmt in ("%Y/%m/%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw.strip(), fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognised IBM timestamp {raw!r}")


def map_row(i: int, row: list[str]) -> list[dict]:
    ts, from_bank, from_acct, to_bank, to_acct, recv, recv_cur, paid, pay_cur, fmt, laundering = row
    payer, payee = f"{from_bank.strip()}-{from_acct.strip()}", f"{to_bank.strip()}-{to_acct.strip()}"
    out_type, in_type, channel = TYPES.get(fmt.strip(), DEFAULT)
    when, flag = _ts(ts), laundering.strip() == "1"
    common = {"timestamp": when, "channel": channel, "cross_border": False, "counterparty_country": None,
              "screening_status": "not_applicable", "status": "completed", "laundering": flag, "ibm_row": i,
              "payment_format": fmt.strip(), "originator_name": None, "originator_account": payer,
              "originator_address_or_id": None, "beneficiary_name": None, "beneficiary_account": payee}
    return [
        {**common, "transaction_id": f"IBM{i:09d}O", "customer_id": payer, "account_id": payer, "type": out_type,
         "direction": "out", "amount": float(paid), "currency": pay_cur.strip(), "counterparty_name": None,
         "counterparty_account": payee},
        {**common, "transaction_id": f"IBM{i:09d}I", "customer_id": payee, "account_id": payee, "type": in_type,
         "direction": "in", "amount": float(recv), "currency": recv_cur.strip(), "counterparty_name": None,
         "counterparty_account": payer},
    ]


def load_ibm(path: Path | str | None, limit: int | None = None) -> IBMData | None:
    """Read an IBM transactions file. Returns None if no path is given or the file is absent."""
    if not path:
        return None
    path = Path(path)
    if not path.is_file():
        return None
    out: list[dict] = []
    n = 0
    with path.open(newline="") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader)]
        if header != IBM_COLUMNS:
            raise ValueError(f"{path}: not an IBM AML transactions file (columns {header})")
        for i, row in enumerate(reader, 1):
            if limit is not None and n >= limit:
                break
            if not row:
                continue
            out.extend(map_row(i, row))
            n += 1
    return IBMData(path, n, out)
