# FAA turbine filings: weekly refresh

Pulls wind turbine filings (FAA Obstruction Evaluation / Airport Airspace Analysis, "OE/AAA") for one or
more states and reports what is **new or changed** since your existing data. The goal is to keep an
existing GIS layer fresh between the quarterly FAA data releases. It is not meant to rebuild history.

Read [DATA_DESCRIPTION.md](DATA_DESCRIPTION.md) for what the data means and its limits.

## Status: read this first

This was built and checked with small pulls only. Before relying on it:

- **Not verified:** whether a 365-day pull returns determined ("No Hazard") cases. A 120-day pull run on
  2026-12-01 returned only cases still under study, in both NM and TX. See DATA_DESCRIPTION.md.
- **Not verified:** the exact FAA status wording for hazard determinations.
- **No baseline yet:** without one, the first run reports every case as new (see "Baseline").
- It reads the OE/AAA website's own backend, **not a documented FAA API**. The FAA can change it without
  notice. The scripts stop with an error rather than write bad data, and the runner can alert you.
- The scripts identify themselves to the FAA only as `FAA-turbine-updater` (the `UA` line near the top of
  `faa_dnh_pull.py` and `enrich_faa.py`). No contact address is included on purpose. The trade-off is that
  the FAA cannot reach you if the traffic causes them a problem; they could only block it. Add one there if
  your team decides it wants to.

## Files

| File | What it does |
|---|---|
| `faa_dnh_pull.py` | Pulls one state, merges into a cumulative master file, writes the new/changed file. |
| `run_all.py` | Runs the pull for every state in its `STATES` list, records success or failure, sends alerts, rebuilds the dashboard. **This is what you schedule.** |
| `run_pull.ps1` | One-line wrapper so Windows Task Scheduler can start `run_all.py`. |
| `enrich_faa.py` | Optional. Looks up sponsor name and representative organization per case. |
| `build_dashboard.py` | Optional. Builds `dashboard.html`, a self-contained status page and map. |

Requirements: Python 3 on Windows (standard library only, nothing to install).

## Setup

1. Edit `STATES` at the top of `run_all.py` (default `["NM", "TX"]`).
2. Create the baseline (next section).
3. Try one state by hand:
   ```powershell
   python faa_dnh_pull.py NM
   ```
4. Schedule the weekly run, Mondays at 6 AM (add `/MO 2` for every two weeks):
   ```powershell
   schtasks /Create /TN "FAA Turbine Pull" /SC WEEKLY /D MON /ST 06:00 /TR "powershell -NoProfile -ExecutionPolicy Bypass -File \"<full path>\run_pull.ps1\""
   ```
   A task on a personal PC only runs while the PC is on. For a shared layer, run it on an always-on
   machine under a shared service account.

## Baseline (so only real differences are reported)

The pull cannot know what your GIS layer already holds. Save a CSV of your layer's current cases as
`data\baseline.csv` with at least two columns, `ASN` and `STATUS` (header names are not case-sensitive;
other columns are ignored). Limit it to the states you pull. When `data\baseline.csv` exists, `run_all.py`
passes it to the pull automatically.

With a baseline, the new/changed file contains only:

- ASNs that are not in the baseline (`CHANGE` = `new case`), and
- ASNs whose status differs from the baseline (`CHANGE` = `status: <old> -> <new>`).

Status is compared ignoring case and surrounding spaces, but the wording must otherwise match. If your
layer's `STATUS` text differs from the FAA search's status text, every case will look changed. Check the
first output before trusting it.

## Outputs (in `data\`)

| File | Contents |
|---|---|
| `<ST>_master.csv` | Every case pulled so far for the state. Cumulative: cases are never removed, and a case's status updates only while it falls inside the pull window. |
| `<ST>_master.geojson` | Same cases as points, for mapping. |
| `<ST>_new_<date>.csv` | Only cases new or changed in that run, with a `CHANGE` column. **This is the file to load into GIS.** |
| `status.json` | Per state: last run, last success, counts, error text if the run failed. |
| `enrichment_faa.csv` | Written by `enrich_faa.py`: sponsor and representative names by ASN. |

The log of every run is `pull.log` in the project folder.

## Command reference

```powershell
python faa_dnh_pull.py NM                        # one state, last 365 days
python faa_dnh_pull.py TX --days 730             # a longer window
python faa_dnh_pull.py NM --county Lea --county Eddy   # filter AFTER pulling (the FAA has no county filter)
python faa_dnh_pull.py NM --baseline data\baseline.csv
python faa_dnh_pull.py NM --backfill             # 3650 days. Not needed to freshen an existing layer
python enrich_faa.py --limit 100                 # sponsor/rep names for up to 100 cases not yet looked up
python build_dashboard.py                        # rebuild dashboard.html from data\
```

## Alerts (optional)

`run_all.py` can message you when a state fails, when the FAA returns zero cases (a sign the endpoint
changed), and when a new or changed case has a hazard status. Settings are environment variables, never
stored in files:

| Variable | Purpose |
|---|---|
| `FAA_SLACK_WEBHOOK` | Slack incoming-webhook URL |
| `FAA_SMTP_HOST`, `FAA_MAIL_FROM`, `FAA_MAIL_TO` | Email. Also `FAA_SMTP_PORT` (default 587), `FAA_SMTP_USER`, `FAA_SMTP_PASS` if the server needs a login |
| `FAA_NOTIFY_SUMMARY=1` | Also send a message after successful runs (default: only on problems) |

A failure to send an alert is written to `pull.log` and does not fail the run. If the scheduled task never
starts, no alert is sent.

## Sponsor and rep names (optional)

The FAA search does not return sponsor or representative names. `enrich_faa.py` fetches them one case at a
time from the same page the FAA uses to display a case, caching results so only new cases are requested.
It keeps only the sponsor name and the representative's organization. Addresses, phone numbers and contact
people in the FAA response are discarded and never written to disk. Start with `--limit 5`. Requests are
spaced 2 seconds apart and the run stops after three errors in a row.

Names can also come from your own data: put a CSV named `data\enrichment_<anything>.csv` with columns
`ASN`, `RepName`, `SprName`, `FWSStatus`, `ExpDate`, and the dashboard will show them.

## If something fails

- The dashboard banner turns red and `status.json` holds the error. The run exit code is 1.
- "Unexpected response" or "FAA returned 0 cases": the FAA backend may have changed. Do not load that
  run's output into GIS. Check `pull.log`.
- Three errors in a row in `enrich_faa.py`: it stops. Re-run later; progress is saved.

## Do not share with the GIS data

`build_dashboard.py` can embed your internal CFE boundary polygons into `dashboard.html`. That file should
stay internal. The data files in `data\` contain only public FAA filing data.
