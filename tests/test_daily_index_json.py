"""On 2026-12-07 SEC stopped publishing `master.YYYYMMDD.idx` and began publishing
`index.YYYYMMDD.json`. The absent master.idx answers 403 "not there", which the
pipeline correctly reads as "no index yet" — so every trading day from then on
looked permanently unpublished and no page was written for three days.

A date is only empty when NEITHER file exists.
"""
import json
from datetime import date

import pytest
import requests

from scraper import edgar

MASTER = """Description:           Daily Index of EDGAR Dissemination Feed
CIK|Company Name|Form Type|Date Filed|File Name
--------------------------------------------------------------------------------
1000228|HENRY SCHEIN INC|4|20261204|edgar/data/1000228/0001193125-26-488362.txt
1000275|ROYAL BANK OF CANADA|424B2|20261204|edgar/data/1000275/0000950103-26-018830.txt
"""

JSON_ROWS = [
    {"cik": "4977", "companyName": "AFLAC INC", "formType": "4", "dateFiled": "20261208",
     "fileName": "edgar/data/4977/0001104659-26-135477.txt", "url": "x"},
    # same accession under the reporting owner's CIK — must collapse to one row
    {"cik": "1999999", "companyName": "DOE JOHN", "formType": "4", "dateFiled": "20261208",
     "fileName": "edgar/data/1999999/0001104659-26-135477.txt", "url": "x"},
    {"cik": "4977", "companyName": "AFLAC INC", "formType": "144", "dateFiled": "20261208",
     "fileName": "edgar/data/4977/0001959173-26-008659.txt", "url": "x"},
    {"cik": "9326", "companyName": "BALCHEM CORP", "formType": "4/A", "dateFiled": "20261208",
     "fileName": "edgar/data/9326/0001140361-26-000001.txt", "url": "x"},
]


class Resp:
    def __init__(self, status, body=""):
        self.status_code = status
        self.text = body
        self.content = body.encode()


def _serve(monkeypatch, files):
    """`files`: url-suffix -> body. Anything else is SEC's 403 'not there'."""
    calls = []

    def fake_get(url, timeout=30):
        calls.append(url)
        for suffix, body in files.items():
            if url.endswith(suffix):
                return Resp(200, body)
        raise requests.HTTPError("403", response=Resp(403, "<Error><Code>AccessDenied</Code></Error>"))

    monkeypatch.setattr(edgar, "_get", fake_get)
    return calls


def test_json_index_parses_to_the_master_row_shape():
    rows = edgar._parse_index_json(json.dumps(JSON_ROWS))
    assert [r["accession"] for r in rows] == ["0001104659-26-135477", "0001140361-26-000001"]
    assert rows[0] == {
        "cik": "4977", "company_name": "AFLAC INC", "form": "4", "date_filed": "20261208",
        "accession": "0001104659-26-135477", "accession_nodash": "000110465926135477",
        "filename": "edgar/data/4977/0001104659-26-135477.txt",
    }
    assert set(rows[0]) == set(edgar._parse_master_idx(MASTER)[0])


def test_post_switch_date_reads_the_json_index(monkeypatch):
    calls = _serve(monkeypatch, {"index.20261208.json": json.dumps(JSON_ROWS)})
    assert len(edgar.fetch_daily_index_form4s(date(2026, 12, 8))) == 2
    assert len(calls) == 1


def test_pre_switch_date_still_reads_master_idx(monkeypatch):
    calls = _serve(monkeypatch, {"master.20261204.idx": MASTER})
    assert len(edgar.fetch_daily_index_form4s(date(2026, 12, 4))) == 1
    assert len(calls) == 1


def test_each_format_falls_back_to_the_other(monkeypatch):
    _serve(monkeypatch, {"master.20261208.idx": MASTER})
    assert len(edgar.fetch_daily_index_form4s(date(2026, 12, 8))) == 1
    _serve(monkeypatch, {"index.20261204.json": json.dumps(JSON_ROWS)})
    assert len(edgar.fetch_daily_index_form4s(date(2026, 12, 4))) == 2


def test_empty_only_when_neither_file_exists(monkeypatch):
    calls = _serve(monkeypatch, {})
    assert edgar.fetch_daily_index_form4s(date(2026, 12, 12)) == []
    assert len(calls) == 2


def test_unreadable_json_index_raises_rather_than_reading_as_empty(monkeypatch):
    _serve(monkeypatch, {"index.20261208.json": '{"error": "nope"}'})
    with pytest.raises(ValueError):
        edgar.fetch_daily_index_form4s(date(2026, 12, 8))
