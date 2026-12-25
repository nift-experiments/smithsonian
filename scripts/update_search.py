#!/usr/bin/env python3
"""Apply prepared change lines to the incrementally updated search database."""
from __future__ import annotations
import argparse, json, sqlite3, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "generated" / "search.sqlite"
CHANGES = ROOT / "generated" / "changes.jsonl"
SEP = "\x1f"
FACET_KINDS = ["unit", "type", "ot", "coll"]
INS_COLS = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]


def pack(v) -> str:
    if isinstance(v, list):
        vals = [str(x) for x in v if str(x).strip()]
    elif v:
        vals = [str(v)]
    else:
        vals = []
    if not vals:
        return ""
    return SEP + SEP.join(vals) + SEP


def values(row: dict) -> dict:
    if not row:
        return {}
    ot_vals = row.get("otu") if isinstance(row.get("otu"), list) else (row.get("ot") or [])
    set_vals = row.get("setu") if isinstance(row.get("setu"), list) else (row.get("sets") or [])
    place_vals = row.get("placeu") if isinstance(row.get("placeu"), list) else (row.get("places") or [])
    topic_vals = row.get("topicu") if isinstance(row.get("topicu"), list) else (row.get("topics") or [])
    key_bits = [str(row.get("t") or ""), str(row.get("names") or ""), str(row.get("places") or ""),
                str(row.get("dates") or ""), str(row.get("sci") or ""), " ".join(topic_vals if isinstance(topic_vals, list) else []),
                str(row.get("ds") or ""), " ".join(ot_vals if isinstance(ot_vals, list) else []),
                " ".join(set_vals if isinstance(set_vals, list) else [])]
    fts_text = (" ".join(key_bits) + " " + str(row.get("text") or ""))[:1600]
    return {
        "id": str(row.get("id") or ""), "url": str(row.get("url") or ""), "unit": str(row.get("u") or ""),
        "type": str(row.get("ty") or ""), "title": str(row.get("t") or ""), "ds": str(row.get("ds") or ""),
        "ot": pack(ot_vals), "sets": pack(set_vals), "places": pack(place_vals),
        "dates": str(row.get("dates") or ""), "names": str(row.get("names") or ""), "sci": str(row.get("sci") or ""),
        "topics": pack(topic_vals), "_fts": fts_text,
        "_facets": {"unit": [str(row.get("u") or "")], "type": [str(row.get("ty") or "")], "ot": list(ot_vals),
                    "coll": list(set_vals)},
    }


def facet_delta(conn: sqlite3.Connection, v: dict, delta: int) -> None:
    if not v:
        return
    for kind in FACET_KINDS:
        for value in set(str(x).strip() for x in v["_facets"][kind] if str(x).strip()):
            cur = conn.execute("SELECT count FROM facets WHERE kind=? AND value=?", (kind, value)).fetchone()
            new = (cur[0] if cur else 0) + delta
            if new > 0:
                conn.execute("INSERT INTO facets(kind,value,count) VALUES (?,?,?) ON CONFLICT(kind,value) DO UPDATE SET count=excluded.count", (kind, value, new))
            else:
                conn.execute("DELETE FROM facets WHERE kind=? AND value=?", (kind, value))


def apply(changes_path: Path, db_path: Path) -> dict:
    t0 = time.perf_counter()
    if not changes_path.exists():
        raise SystemExit("changes file missing")
    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA synchronous=NORMAL")
    applied = Counter()
    with conn:
        for line in changes_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            ch = json.loads(line)
            op = ch.get("op")
            old = values(ch.get("old"))
            new = values(ch.get("new"))
            rid = None
            if old:
                facet_delta(conn, old, -1)
                row = conn.execute("SELECT rid FROM records WHERE id=?", (old["id"],)).fetchone()
                if row:
                    rid = row[0]
                    conn.execute("DELETE FROM records_fts WHERE rowid=?", (rid,))
                    if not new:
                        conn.execute("DELETE FROM records WHERE rid=?", (rid,))
            if new:
                facet_delta(conn, new, +1)
                rowvals = [new[k] for k in INS_COLS]
                existing = conn.execute("SELECT rid FROM records WHERE id=?", (new["id"],)).fetchone()
                if existing:
                    rid = existing[0]
                    conn.execute("DELETE FROM records_fts WHERE rowid=?", (rid,))
                    conn.execute("UPDATE records SET " + ",".join(f"{k}=?" for k in INS_COLS[1:]) + " WHERE rid=?", (*rowvals[1:], rid))
                elif rid is not None:
                    conn.execute("INSERT INTO records(rid," + ",".join(INS_COLS) + ") VALUES (" + ",".join("?" * (len(INS_COLS) + 1)) + ")", (rid, *rowvals))
                else:
                    rid = conn.execute("SELECT COALESCE(MAX(rid),0)+1 FROM records").fetchone()[0]
                    conn.execute("INSERT INTO records(rid," + ",".join(INS_COLS) + ") VALUES (" + ",".join("?" * (len(INS_COLS) + 1)) + ")", (rid, *rowvals))
                conn.execute("INSERT INTO records_fts(rowid,text) VALUES (?,?)", (rid, new["_fts"]))
            applied[op or "unknown"] += 1
    conn.close()
    result = {"ok": True, "changes": dict(applied), "seconds": round(time.perf_counter() - t0, 3), "database": str(db_path), "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (ROOT / "generated" / "search-incremental-report.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--changes", type=Path, default=CHANGES)
    ap.add_argument("--db", type=Path, default=DB)
    a = ap.parse_args()
    print(json.dumps(apply(a.changes, a.db), indent=2))


if __name__ == "__main__":
    main()
