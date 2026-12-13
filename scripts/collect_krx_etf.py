"""Collect and accumulate the official KRX ETF daily snapshot.

The authentication key is read only from KRX_AUTH_KEY. Raw snapshots and the
SQLite database are runtime artifacts; this script never writes the key or
commits market data to the repository.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from reconcile_krx_master import reconcile
from krx_inventory import build_inventory
from collect_kind_notices import refresh as refresh_kind_notices


API_URL = "https://data-dbg.krx.co.kr/svc/apis/etp/etf_bydd_trd"
FIELDS = {
    "close": ("TDD_CLSPRC", "KRW"),
    "nav": ("NAV", "KRW"),
    "volume": ("ACC_TRDVOL", "SHARES"),
    "trading_value": ("ACC_TRDVAL", "KRW"),
    "market_cap": ("MKTCAP", "KRW"),
    "net_assets": ("INVSTASST_NETASST_TOTAMT", "KRW"),
    "listed_shares": ("LIST_SHRS", "SHARES"),
}


def number(value: object, field: str) -> float | None:
    text = ("" if value is None else str(value)).replace(",", "").strip()
    if not text:
        return None
    try:
        parsed = float(text)
    except ValueError as exc:
        raise ValueError(f"KRX_NUMBER_INVALID:{field}") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"KRX_NUMBER_NONFINITE:{field}")
    if parsed < 0:
        raise ValueError(f"KRX_NUMBER_NEGATIVE:{field}")
    return parsed


def parse_snapshot(payload: bytes, asof: dt.date) -> dict:
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("KRX_JSON_INVALID") from exc
    rows = document.get("OutBlock_1")
    if not isinstance(rows, list) or not rows:
        raise ValueError("KRX_ROWS_MISSING")
    dates: set[dt.date] = set()
    tickers: set[str] = set()
    records = []
    for row in rows:
        date_text = str(row.get("BAS_DD") or "")
        if not re.fullmatch(r"\d{8}", date_text):
            raise ValueError("KRX_DATE_INVALID")
        observed = dt.datetime.strptime(date_text, "%Y%m%d").date()
        if observed > asof:
            raise ValueError("FUTURE_KRX_SNAPSHOT")
        ticker = str(row.get("ISU_SRT_CD") or row.get("ISU_CD") or "").strip()
        name = str(row.get("ISU_NM") or "").strip()
        if not re.fullmatch(r"[0-9A-Z]{6,12}", ticker):
            raise ValueError("KRX_TICKER_INVALID")
        if ticker in tickers:
            raise ValueError("KRX_DUPLICATE_TICKER")
        if not name:
            raise ValueError("KRX_NAME_MISSING")
        tickers.add(ticker)
        dates.add(observed)
        record = {"ticker": ticker, "name": name}
        for target, (source, _) in FIELDS.items():
            record[target] = number(row.get(source), source)
        records.append(record)
    if len(dates) != 1:
        raise ValueError("KRX_MIXED_BASE_DATES")
    observed = dates.pop()
    return {"page_date": observed.isoformat(), "records": records}


def fetch_latest(auth_key: str, asof: dt.date, snapshot_validator=None) -> tuple[bytes, dict]:
    attempts = []
    for offset in range(8):
        requested = asof - dt.timedelta(days=offset)
        # Weekend responses may contain listed shares but no trading fields.
        # Do not select these placeholders as the latest daily trading snapshot.
        if requested.weekday() >= 5:
            continue
        url = API_URL + "?" + urllib.parse.urlencode({"basDd": requested.strftime("%Y%m%d")})
        stage = 'HTTP'
        try:
            request = urllib.request.Request(
                url,
                headers={"AUTH_KEY": auth_key, "User-Agent": "RISE-Research-Collector/1.0"},
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
            stage = 'PARSE'
            snapshot = parse_snapshot(payload, asof)
            stage = 'DATE'
            if snapshot['page_date'] != requested.isoformat():
                raise ValueError('KRX_REQUESTED_DATE_MISMATCH')
            if snapshot_validator is not None:
                stage = 'VALIDATION'
                snapshot_validator(snapshot, requested)
            return payload, {"requested_date": requested.isoformat(), "snapshot": snapshot}
        except Exception as exc:
            attempt = {"date": requested.isoformat(), "stage": stage}
            if isinstance(exc, urllib.error.HTTPError):
                attempt["http_status"] = exc.code
            if stage == "DATE":
                attempt["reason"] = "KRX_REQUESTED_DATE_MISMATCH"
            attempts.append(attempt)
    error = RuntimeError("KRX_FETCH_FAILED:" + json.dumps(attempts))
    error.fetch_attempts = attempts
    raise error


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS snapshots(
          observation_date TEXT NOT NULL, ticker TEXT NOT NULL, name TEXT NOT NULL,
          field TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL,
          retrieved_at TEXT NOT NULL, raw_sha256 TEXT NOT NULL,
          PRIMARY KEY(observation_date,ticker,field,raw_sha256));
        CREATE INDEX IF NOT EXISTS ix_snapshots_latest
          ON snapshots(ticker,field,observation_date,retrieved_at);
        """
    )
    return connection


def validate_completeness(db_path: Path, snapshot: dict, asof: dt.date) -> dict:
    """Reject partial or stale market-wide responses before any write."""
    records = snapshot["records"]
    current_count = len(records)
    observed = dt.date.fromisoformat(snapshot["page_date"])
    lag_days = (asof - observed).days
    if lag_days < 0 or lag_days > 7:
        raise ValueError(f"KRX_SNAPSHOT_STALE_OR_FUTURE:{lag_days}")
    if current_count < 500:
        raise ValueError(f"KRX_UNIVERSE_TOO_SMALL:{current_count}")
    coverage = {field: sum(item.get(field) is not None for item in records) / current_count
                for field in FIELDS}
    required = ("close", "nav", "volume", "listed_shares")
    failed = [field for field in required if coverage[field] < 0.95]
    if failed:
        error = ValueError(f"KRX_FIELD_COVERAGE_LOW:{failed[0]}:{coverage[failed[0]]:.4f}")
        error.quality_evidence = {"observation_date": observed.isoformat(),
                                  "record_count": current_count, "field_coverage": coverage,
                                  "failed_fields": failed, "required_ratio": 0.95}
        raise error
    prior_count = None
    if db_path.is_file():
        with sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True) as connection:
            latest = connection.execute("SELECT max(observation_date) FROM snapshots").fetchone()[0]
            if latest:
                prior_count = connection.execute(
                    "SELECT count(DISTINCT ticker) FROM snapshots WHERE observation_date=?", (latest,)
                ).fetchone()[0]
    if prior_count and current_count < prior_count * 0.90:
        raise ValueError(f"KRX_UNIVERSE_COLLAPSE:{prior_count}->{current_count}")
    return {
        "lag_calendar_days": lag_days,
        "prior_ticker_count": prior_count,
        "field_coverage": coverage,
    }


def accumulate(db_path: Path, snapshot: dict, raw_hash: str, retrieved_at: str) -> dict:
    new = unchanged = revisions = 0
    with connect(db_path) as connection:
        for item in snapshot["records"]:
            for field, (_, unit) in FIELDS.items():
                value = item.get(field)
                if value is None:
                    continue
                prior = connection.execute(
                    "SELECT value FROM snapshots WHERE observation_date=? AND ticker=? AND field=? "
                    "ORDER BY retrieved_at DESC LIMIT 1",
                    (snapshot["page_date"], item["ticker"], field),
                ).fetchone()
                if prior and prior[0] == value:
                    unchanged += 1
                    continue
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?,?,?,?,?)",
                    (snapshot["page_date"], item["ticker"], item["name"], field,
                     value, unit, retrieved_at, raw_hash),
                )
                if cursor.rowcount:
                    revisions += int(prior is not None)
                    new += int(prior is None)
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        total = connection.execute("SELECT count(*) FROM snapshots").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError("KRX_DB_INTEGRITY_FAILED")
    return {"new": new, "revisions": revisions, "unchanged": unchanged, "total": total}


def write_json_atomic(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def safe_reason(exc):
    # Only collector-defined codes are public; arbitrary exception text may contain URLs/secrets.
    code = re.match(r'^(KRX_[A-Z_]+|ISSUER_MASTER_IDENTITY_INVALID)(?=:|$)', str(exc))
    return code[1] if code else type(exc).__name__


def refresh_notice_report(args):
    path = Path(args.reconciliation)
    if not path.is_file():return
    report = json.loads(path.read_text())
    if report.get('status') != 'KRX_DAILY_IDENTITY_COMPARISON':return
    asof = dt.date.fromisoformat(args.asof) if args.asof else dt.datetime.now(ZoneInfo('Asia/Seoul')).date()
    report['lifecycle_notices'] = refresh_kind_notices(asof, report.get('lifecycle_notices'))
    report['legal_lifecycle_status'] = 'NOTICE_MONITORING_ONLY_CURRENT_STATUS_NOT_ASSIGNED'
    write_json_atomic(path, report)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="var/krx_etf.sqlite")
    parser.add_argument("--output", default="var/krx-output")
    parser.add_argument("--asof")
    parser.add_argument('--master', default='data/master/latest.json')
    parser.add_argument('--reconciliation', default='data/quality/krx_master_reconciliation.json')
    parser.add_argument('--status', default='data/krx_collection_status.json')
    args = parser.parse_args()
    attempted_at = dt.datetime.now(dt.timezone.utc).isoformat()
    try:
        receipt = collect(args)
    except Exception as exc:
        diagnostics = getattr(exc, 'fetch_attempts', None)
        if diagnostics:
            print(json.dumps({'krx_fetch_attempts': diagnostics}))
        # Public status contains a stable reason only, never request headers or secrets.
        write_json_atomic(args.status, {'status':'FAILED', 'attempted_at':attempted_at,
                                      'reason':safe_reason(exc), 'last_success_preserved':True,
                                      **getattr(exc, 'date_evidence', {}),
                                      **({'quality':exc.quality_evidence} if hasattr(exc,'quality_evidence') else {})})
        print(json.dumps({'status':'FAILED', 'reason':safe_reason(exc),
                          **({'quality':exc.quality_evidence} if hasattr(exc,'quality_evidence') else {})}))
        refresh_notice_report(args)
        return 1
    refresh_notice_report(args)
    write_json_atomic(args.status, {'status':'SUCCESS', 'attempted_at':attempted_at,
        'requested_asof':receipt['asof'], 'observation_date':receipt['observation_date'],
        'lag_calendar_days':(dt.date.fromisoformat(receipt['asof'])-dt.date.fromisoformat(receipt['observation_date'])).days,
        'source_retrieved_at':receipt['retrieved_at'], 'raw_sha256':receipt['raw_sha256'],
        'note':'Collection succeeded; this does not certify the latest trading date. Calendar lag includes holidays.'})
    return 0


def collect(args):
    auth_key = os.environ.get("KRX_AUTH_KEY", "").strip()
    if not auth_key:
        raise RuntimeError("KRX_AUTH_KEY_MISSING")
    asof = dt.date.fromisoformat(args.asof) if args.asof else dt.datetime.now(ZoneInfo("Asia/Seoul")).date()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    retrieved_at = dt.datetime.now(dt.timezone.utc).isoformat()
    payload, result = fetch_latest(auth_key, asof)
    raw_hash = hashlib.sha256(payload).hexdigest()
    raw_path = output / f"krx_etf_{result['snapshot']['page_date'].replace('-', '')}_{raw_hash}.json"
    raw_path.write_bytes(payload)
    try:
        quality = validate_completeness(Path(args.db), result["snapshot"], asof)
    except ValueError as exc:
        if hasattr(exc, 'quality_evidence'):
            # Only allowlisted source field names/counts; never headers or arbitrary response text.
            rows = json.loads(payload).get('OutBlock_1', [])
            exc.quality_evidence['source_field_present_rows'] = {
                source: sum(source in row for row in rows) for source, _ in FIELDS.values()}
            exc.quality_evidence['raw_sha256'] = raw_hash
            write_json_atomic(output/'validation_failure.json', exc.quality_evidence)
        raise
    receipt = {
        "status": "SUCCESS",
        "source": "KRX_OPEN_API_ETF_DAILY",
        "source_role": "PRIMARY",
        "asof": asof.isoformat(),
        "observation_date": result["snapshot"]["page_date"],
        "record_count": len(result["snapshot"]["records"]),
        "retrieved_at": retrieved_at,
        "raw_sha256": raw_hash,
        "quality": quality,
        "flow_warning": "AUM_OR_LISTED_SHARES_CHANGE_IS_NOT_DIRECT_NET_FLOW",
    }
    master = json.loads(Path(args.master).read_text())
    report = reconcile(master, result['snapshot'], receipt)
    previous_path = Path(args.reconciliation)
    previous = {}
    if previous_path.exists():
        previous = json.loads(previous_path.read_text())
        if previous.get('observed_on', '') > report['observed_on']:
            error = ValueError('KRX_PUBLIC_REPORT_DATE_REGRESSION')
            error.date_evidence = {
                'rejected_observed_on': report['observed_on'],
                'retained_observed_on': previous['observed_on'],
            }
            raise error
    if 'lifecycle_notices' in previous:
        report['lifecycle_notices'] = previous['lifecycle_notices']
    inventory_path = previous_path.parent / 'krx_rise_inventory.json'
    prior_inventory = json.loads(inventory_path.read_text()) if inventory_path.exists() else None
    inventory = build_inventory(result['snapshot'], receipt, prior_inventory)
    # Validate identity and date ordering before changing the historical database.
    receipt['delta'] = accumulate(Path(args.db), result['snapshot'], raw_hash, retrieved_at)
    write_json_atomic(inventory_path, inventory)
    write_json_atomic(args.reconciliation, report)
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    print(json.dumps(receipt, ensure_ascii=False))
    return receipt


if __name__ == "__main__":
    raise SystemExit(main())
