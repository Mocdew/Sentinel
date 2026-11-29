"""IBM AML benchmark loader, on a six-row file in IBM's own format."""
from datetime import datetime

from amlengine.benchmarks.ibm import load_ibm

ROWS = """Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering
2022/09/01 00:20,10,8000EBD30,10,8000EBD30,3697.34,US Dollar,3697.34,US Dollar,Reinvestment,0
2022/09/01 00:20,3208,8000F4580,1,8000F5340,0.01,US Dollar,0.01,US Dollar,Cheque,0
2022/09/01 00:00,3209,8000F4670,3209,8000F4670,14675.57,US Dollar,14675.57,US Dollar,Reinvestment,0
2022/09/01 00:02,12,8000F5030,12,8000F5030,2806.97,US Dollar,2806.97,US Dollar,Wire,1
2022/09/01 00:06,10,8000F5200,10,8000F5200,36682.97,US Dollar,36682.97,US Dollar,Cash,0
2022/09/01 00:03,1,8000F5AD0,1,8000F5AD0,6162.44,Euro,7000.00,US Dollar,Credit Card,1
"""


def test_maps_ibm_rows_onto_our_schema(tmp_path):
    f = tmp_path / "HI-Small_Trans.csv"
    f.write_text(ROWS)
    d = load_ibm(f)
    assert d.rows_read == 6 and len(d.transactions) == 12 and d.laundering_rows == 2
    out, inn = d.transactions[2], d.transactions[3]          # row 2: a cheque between two banks
    assert out["customer_id"] == "3208-8000F4580" and out["direction"] == "out" and out["type"] == "transfer_out"
    assert inn["customer_id"] == "1-8000F5340" and inn["type"] == "transfer_in"
    assert out["counterparty_account"] == "1-8000F5340" and inn["counterparty_account"] == "3208-8000F4580"
    assert out["timestamp"] == datetime(2022, 9, 1, 0, 20)
    wire = d.transactions[6:8]
    assert [t["type"] for t in wire] == ["wire_out", "wire_in"] and all(t["laundering"] for t in wire)
    cash = d.transactions[8:10]
    assert [t["type"] for t in cash] == ["cash_withdrawal", "cash_deposit"]
    card_out, card_in = d.transactions[10:12]                 # paid 7,000 USD, received 6,162.44 EUR
    assert (card_out["amount"], card_out["currency"]) == (7000.0, "US Dollar")
    assert (card_in["amount"], card_in["currency"]) == (6162.44, "Euro")
    assert all(t["counterparty_country"] is None and t["cross_border"] is False for t in d.transactions)


def test_limit_and_missing_file(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text(ROWS)
    assert load_ibm(f, limit=2).rows_read == 2
    assert load_ibm(tmp_path / "absent.csv") is None
    assert load_ibm(None) is None
