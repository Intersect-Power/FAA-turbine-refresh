#!/usr/bin/env python3
"""Pull FAA OE/AAA (DNH search) wind-turbine cases for a state and keep a rolling master file.

Uses the same public endpoint the OE3A search page calls. It is NOT a documented FAA API,
so it may change without notice -- the script fails loudly if the response shape changes.

Usage:
  python faa_dnh_pull.py NM                 # statewide, last 120 days, merge into data/NM_master.csv
  python faa_dnh_pull.py TX --days 365
  python faa_dnh_pull.py NM --county Lea --county Eddy   # filter AFTER pulling (FAA has no county filter)
  python faa_dnh_pull.py NM --backfill      # one-time: pull 3650 days to seed the master file

Outputs in ./data: <ST>_master.csv, <ST>_master.geojson (for the map overlay), <ST>_new_<date>.csv
(only cases that are new or whose status changed in this run).
"""
import argparse, csv, http.cookiejar, json, sys, time, urllib.request
from datetime import date
from pathlib import Path

BASE = "https://oeaaa.faa.gov"
PORTAL = BASE + "/oeaaa/external/portal.jsp"
SEARCH = BASE + "/oeaaa/tools-api/namedOperation.do"
UA = "Mozilla/5.0 (FAA-turbine-updater)"  # generic client name; no contact address on purpose
FIELDS = ["ASN", "STATUS_LABEL", "STATE", "COUNTY", "CASE_LATITUDE", "CASE_LONGITUDE",
          "AGL_HEIGHT", "AMSL", "ELEVATION", "STRUCTURE_TYPE_LABEL", "STRUCTURE_DESCRIPTION",
          "SUBMITTED_DATE", "BUILT_DATE"]


def fetch(state, days):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", UA)]
    opener.open(PORTAL, timeout=60).read()  # establishes session cookies
    time.sleep(2)
    payload = {
        "opName": "GET_CASES_EXTERNAL", "areaType": "state", "state": state,
        "structureType": "WIND_TURBINE", "structureTypes": ["WINDMILL"],
        "timeSpan": str(days), "days": str(days), "placement": "OFF_AIRPORT", "caseType": "OE",
        "countOnly": False, "allStatusSelected": True, "status": {}, "criteria": {},
        "formLat": "", "formLon": "", "radiusNM": 25,
    }
    req = urllib.request.Request(SEARCH, json.dumps(payload).encode(), {
        "Content-Type": "application/json;charset=UTF-8", "Accept": "application/json",
        "Referer": BASE + "/oeaaa/oe3a/main/"})
    body = opener.open(req, timeout=300).read().decode()
    data = json.loads(body)
    if not isinstance(data, list):
        sys.exit(f"Unexpected response (endpoint may have changed): {body[:300]}")
    if data and "MESSAGE" in data[0]:
        sys.exit(f"FAA message: {data[0]['MESSAGE']}")
    return data


def load_master(path):
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["ASN"]: r for r in csv.DictReader(f)}


def load_baseline(path):
    """ASN -> status from your existing GIS data. A CSV with columns ASN and STATUS is enough
    (header names are case-insensitive; other columns are ignored)."""
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            if r.get("asn"):
                out[r["asn"]] = r.get("status", "")
    return out


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS + ["FIRST_SEEN", "LAST_UPDATED", "CHANGE"], extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)


def write_geojson(path, rows):
    feats = []
    for r in rows:
        try:
            lat, lon = float(r["CASE_LATITUDE"]), float(r["CASE_LONGITUDE"])
        except (ValueError, TypeError, KeyError):
            continue
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                      "properties": {k: r.get(k) for k in FIELDS + ["FIRST_SEEN", "LAST_UPDATED"]}})
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("state", help="two-letter state code, e.g. NM")
    ap.add_argument("--days", type=int, default=365)  # wide enough to catch status changes on older filings
    ap.add_argument("--backfill", action="store_true", help="pull 3650 days")
    ap.add_argument("--county", action="append", help="keep only these counties (repeatable)")
    ap.add_argument("--out", default="data")
    ap.add_argument("--baseline", help="CSV of your existing data (columns ASN, STATUS). Cases already in it are "
                    "not reported as new; only new ASNs and status changes are.")
    a = ap.parse_args()
    st, days = a.state.upper(), (3650 if a.backfill else a.days)
    out = Path(a.out); out.mkdir(exist_ok=True)
    today = date.today().isoformat()

    rows = fetch(st, days)
    if a.county:
        keep = {c.lower() for c in a.county}
        rows = [r for r in rows if (r.get("COUNTY") or "").lower() in keep]

    master_path = out / f"{st}_master.csv"
    master = load_master(master_path)
    base = load_baseline(a.baseline) if a.baseline else {}
    changed = []
    for r in rows:
        asn, old = r["ASN"], master.get(r["ASN"])
        rec = {k: r.get(k, "") for k in FIELDS}
        if old:
            prev = old["STATUS_LABEL"]
        else:
            prev = base.get(asn)          # None = not in the baseline either = a genuinely new case
        flagged = prev is None or prev.strip().lower() != rec["STATUS_LABEL"].strip().lower()
        known_from_baseline = not old and prev is not None and not flagged
        rec["FIRST_SEEN"] = old["FIRST_SEEN"] if old else ("" if known_from_baseline else today)
        rec["LAST_UPDATED"] = today if flagged else (old["LAST_UPDATED"] if old else "")
        rec["CHANGE"] = ("new case" if prev is None else f"status: {prev} -> {rec['STATUS_LABEL']}") if flagged else (old.get("CHANGE", "") if old else "")
        if flagged:
            changed.append(rec)
        master[asn] = rec

    allrows = sorted(master.values(), key=lambda r: r["ASN"])
    write_csv(master_path, allrows)
    write_geojson(out / f"{st}_master.geojson", allrows)
    if changed:
        write_csv(out / f"{st}_new_{today}.csv", changed)
    print(f"{st}: pulled {len(rows)}, new/changed {len(changed)}, master total {len(allrows)}")


if __name__ == "__main__":
    main()
