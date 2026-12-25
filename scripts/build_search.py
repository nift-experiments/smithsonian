#!/usr/bin/env python3
"""Build the isolated SQLite FTS5 search database from prepared per-unit JSONL."""
from __future__ import annotations
import argparse, json, os, sqlite3, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "generated" / "search"
DEFAULT_DB = ROOT / "generated" / "search.sqlite"
SEP = "\x1f"
FACET_KINDS = ["unit", "type", "ot", "coll"]
COLUMNS = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]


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


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    PRAGMA journal_mode=OFF;
    PRAGMA synchronous=OFF;
    PRAGMA temp_store=MEMORY;
    PRAGMA cache_size=-200000;
    PRAGMA page_size=4096;
    PRAGMA threads=4;
    CREATE TABLE records(
      rid INTEGER PRIMARY KEY,
      id TEXT NOT NULL UNIQUE,
      url TEXT NOT NULL,
      unit TEXT NOT NULL,
      type TEXT NOT NULL,
      title TEXT NOT NULL,
      ds TEXT NOT NULL,
      ot TEXT NOT NULL,
      sets TEXT NOT NULL,
      places TEXT NOT NULL,
      dates TEXT NOT NULL,
      names TEXT NOT NULL,
      sci TEXT NOT NULL,
      topics TEXT NOT NULL
    );
    CREATE VIRTUAL TABLE records_fts USING fts5(
      text, content='', contentless_delete=1,
      tokenize='unicode61 remove_diacritics 2'
    );
    CREATE TABLE facets(
      kind TEXT NOT NULL,
      value TEXT NOT NULL,
      count INTEGER NOT NULL,
      PRIMARY KEY(kind, value)
    ) WITHOUT ROWID;
    CREATE INDEX idx_records_unit ON records(unit);
    CREATE INDEX idx_records_unit_type ON records(unit, type);
    CREATE INDEX idx_records_type ON records(type);
    """)


def row_values(row: dict) -> dict:
    ot_vals = row.get("otu") if isinstance(row.get("otu"), list) else None
    set_vals = row.get("setu") if isinstance(row.get("setu"), list) else None
    place_vals = row.get("placeu") if isinstance(row.get("placeu"), list) else None
    topic_vals = row.get("topicu") if isinstance(row.get("topicu"), list) else None
    if ot_vals is None:
        ot_vals = row.get("ot") or []
    if set_vals is None:
        set_vals = row.get("sets") or []
    if place_vals is None:
        place_vals = row.get("places") or []
    if topic_vals is None:
        topic_vals = row.get("topics") or []
    key_bits = [
        str(row.get("t") or ""), str(row.get("names") or ""), str(row.get("places") or ""),
        str(row.get("dates") or ""), str(row.get("sci") or ""), " ".join(topic_vals if isinstance(topic_vals, list) else []),
        str(row.get("ds") or ""), " ".join(ot_vals if isinstance(ot_vals, list) else []),
        " ".join(set_vals if isinstance(set_vals, list) else []),
    ]
    fts_text = (" ".join(key_bits) + " " + str(row.get("text") or ""))[:1600]
    out = {
        "id": str(row.get("id") or ""),
        "url": str(row.get("url") or ""),
        "unit": str(row.get("u") or ""),
        "type": str(row.get("ty") or ""),
        "title": str(row.get("t") or ""),
        "ds": str(row.get("ds") or ""),
        "ot": pack(ot_vals),
        "sets": pack(set_vals),
        "places": pack(place_vals),
        "dates": str(row.get("dates") or ""),
        "names": str(row.get("names") or ""),
        "sci": str(row.get("sci") or ""),
        "topics": pack(topic_vals),
        "_fts": fts_text,
        "_facets": {
            "unit": [out_unit(row)],
            "type": [str(row.get("ty") or "")],
            "ot": list(ot_vals) if isinstance(ot_vals, list) else [],
            "coll": list(set_vals) if isinstance(set_vals, list) else [],
        },
    }
    return out


def out_unit(row: dict) -> str:
    return str(row.get("u") or "")


def build(src: Path, out: Path) -> dict:
    t0 = time.perf_counter()
    tmp = out.with_suffix(".sqlite.tmp")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(tmp)
    create_schema(conn)
    ins_cols = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]
    ins = "INSERT INTO records(rid," + ",".join(ins_cols) + ") VALUES (" + ",".join("?" * (len(ins_cols) + 1)) + ")"
    fts_ins = "INSERT INTO records_fts(rowid,text) VALUES (?,?)"
    facets = {k: Counter() for k in FACET_KINDS}
    counts: dict[str, int] = {}
    rid = 0
    files = sorted(src.glob("*.jsonl"))
    rb = []
    fb = []
    for path in files:
        n = 0
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                vals = row_values(row)
                rid += 1
                rb.append((rid, *[vals[k] for k in ins_cols]))
                fb.append((rid, vals["_fts"]))
                for kind in FACET_KINDS:
                    seen = set()
                    for v in vals["_facets"][kind]:
                        v = str(v).strip()
                        if v and v not in seen:
                            seen.add(v)
                            facets[kind][v] += 1
                n += 1
                if len(rb) >= 4000:
                    conn.executemany(ins, rb)
                    conn.executemany(fts_ins, fb)
                    rb.clear(); fb.clear()
        counts[path.stem] = n
        print(f"indexed {path.stem}: {n} rows", flush=True)
    if rb:
        conn.executemany(ins, rb)
        conn.executemany(fts_ins, fb)
    conn.executemany(
        "INSERT INTO facets(kind,value,count) VALUES (?,?,?)",
        [(kind, value, cnt) for kind in FACET_KINDS for value, cnt in facets[kind].items()],
    )
    conn.commit()
    conn.execute("INSERT INTO records_fts(records_fts) VALUES('optimize')")
    conn.commit()
    conn.close()
    os.replace(tmp, out)
    result = {
        "database": str(out), "bytes": out.stat().st_size, "records": rid,
        "units": len(files), "files": {k: v for k, v in sorted(counts.items())},
        "seconds": round(time.perf_counter() - t0, 3),
        "schema": "faithful: records + contentless FTS5 (contentless_delete=1) + global facets",
        "facets": {k: len(v) for k, v in facets.items()},
    }
    (ROOT / "generated" / "search-build-report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "files"}, indent=2))
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=SRC)
    ap.add_argument("--output", type=Path, default=DEFAULT_DB)
    a = ap.parse_args()
    build(a.source, a.output)


if __name__ == "__main__":
    main()
