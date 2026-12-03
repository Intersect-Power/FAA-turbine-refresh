#!/usr/bin/env python3
"""Look up sponsor and representative names for cases in data/*_master.csv, one case at a time,
and cache them in data/enrichment_faa.csv (build_dashboard.py picks that file up automatically).

- Only ASNs not already in the cache are requested, so after the first run each weekly run
  only fetches newly filed cases.
- Only the sponsor name and the representative's organization are kept. Addresses, phone
  numbers and contact people in the FAA response are discarded and never written to disk.
- Requests are spaced out (default 2 s) and the run stops early if the FAA starts returning errors.
- Uses the same undocumented endpoint the FAA's own case page calls, so it may change without notice.

Usage:
  python enrich_faa.py --limit 5      # try a handful first
  python enrich_faa.py --limit 100    # typical weekly top-up
  python enrich_faa.py --all          # one-time fill of everything missing (~2,800 cases = ~1.5 hours)
"""
import argparse, csv, http.cookiejar, json, sys, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
BASE = "https://oeaaa.faa.gov"
PORTAL = BASE + "/oeaaa/external/portal.jsp"
ENDPOINT = BASE + "/oeaaa/oe3a/external/portal-api/caseFiling/dynamicCaseDataByAsn.do"
UA = "Mozilla/5.0 (FAA-turbine-updater)"  # generic client name; no contact address on purpose
CACHE = DATA / "enrichment_faa.csv"
COLS = ["ASN", "SprName", "RepName"]


def parse(resp):
    """Return (sponsor_name, rep_org). Anything else in the response is ignored."""
    spr = rep = ""
    try:
        spr = json.loads(resp["sponsorJsContact"])["fullName"]["value"] or ""
    except (KeyError, TypeError, ValueError):
        pass
    try:
        rep = json.loads(resp["formRepJsContact"])["organization"][0]["value"] or ""
    except (KeyError, TypeError, ValueError, IndexError):
        pass
    return spr.strip(), rep.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--delay", type=float, default=2.0)
    a = ap.parse_args()

    wanted = []
    for p in sorted(DATA.glob("*_master.csv")):
        with p.open(newline="", encoding="utf-8") as f:
            wanted += [r["ASN"] for r in csv.DictReader(f)]
    have = set()
    if CACHE.exists():
        with CACHE.open(newline="", encoding="utf-8") as f:
            have = {r["ASN"] for r in csv.DictReader(f)}
    todo = [x for x in dict.fromkeys(wanted) if x not in have]
    if not a.all:
        todo = todo[: a.limit]
    print(f"{len(have)} cached, {len(todo)} to fetch")
    if not todo:
        return

    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [("User-Agent", UA)]
    op.open(PORTAL, timeout=60).read()

    new_file = not CACHE.exists()
    errors = 0
    with CACHE.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(COLS)
        for i, asn in enumerate(todo, 1):
            year, region, seq, ctype = asn.split("-")[:4]
            body = json.dumps({"asnRegion": region, "asnYear": int(year), "asnSequence": seq, "asnCaseType": ctype}).encode()
            req = urllib.request.Request(ENDPOINT, body, {"Content-Type": "application/json;charset=UTF-8",
                                                           "Accept": "application/json", "Referer": BASE + "/oeaaa/oe3a/main/"})
            try:
                resp = json.loads(op.open(req, timeout=60).read().decode())
                if resp.get("code"):
                    raise ValueError(resp.get("message") or "error code")
                w.writerow([asn, *parse(resp)])
                f.flush()
                errors = 0
            except (urllib.error.URLError, ValueError, OSError) as ex:
                errors += 1
                print(f"{asn}: {ex}", file=sys.stderr)
                if errors >= 3:
                    sys.exit("3 errors in a row - stopping. Re-run later; progress is saved.")
            if i % 50 == 0:
                print(f"  {i}/{len(todo)}")
            time.sleep(a.delay)
    print("done")


if __name__ == "__main__":
    main()
