# Data description: FAA wind turbine filings

## Source

FAA Obstruction Evaluation / Airport Airspace Analysis (OE/AAA), the public case search at
oeaaa.faa.gov. Each record is one filing (Form 7460-1) for one structure, identified by an Aeronautical
Study Number (ASN) such as `2023-WTW-7603-OE`.

The pull calls the search page's own backend (`/oeaaa/tools-api/namedOperation.do`, operation
`GET_CASES_EXTERNAL`). This is not a documented API. Sponsor and representative names, when fetched, come
from `/oeaaa/oe3a/external/portal-api/caseFiling/dynamicCaseDataByAsn.do`.

## What is and is not pulled

| Included | Excluded |
|---|---|
| Whole states, one request per state | Other states; nothing outside the requested state is downloaded |
| Structure type "Wind Turbine" (`WINDMILL`) | Meteorological towers and other structure types |
| Off-airport cases (case type `OE`) | On-airport cases |
| All statuses the FAA search returns | Terminated, withdrawn and expired cases are hidden by the dashboard; whether the FAA search returns them at all is not confirmed |
| Cases within the pull window (default last 365 days) | History beyond the window, unless a longer window or `--backfill` is used |

The FAA search has no county filter. A county request pulls the state and filters on `COUNTY` afterward.

Which date the FAA's "days" window counts from (submission, last activity or determination) is **not
confirmed**.

## Fields

Dates are text in `MM/DD/YYYY` form. Heights and elevations are as the FAA displays them, in feet.

| Field | Meaning |
|---|---|
| `ASN` | Aeronautical Study Number. Unique key. Opens the FAA case page: `https://oeaaa.faa.gov/oeaaa/asn-display/asn-case-display-page.html?asn=<ASN>` (link format checked to load, not checked to show documents) |
| `STATUS_LABEL` | FAA status text |
| `STATE`, `COUNTY` | Location |
| `CASE_LATITUDE`, `CASE_LONGITUDE` | Decimal degrees, WGS84 |
| `AGL_HEIGHT` | Structure height above ground level |
| `ELEVATION` | Ground elevation |
| `AMSL` | Top of structure above mean sea level |
| `STRUCTURE_TYPE_LABEL`, `STRUCTURE_DESCRIPTION` | Structure type and the filer's label for it (for example `T39`) |
| `SUBMITTED_DATE` | Date submitted |
| `BUILT_DATE` | Date built, or `-` when none is recorded |
| `FIRST_SEEN` | Date this tool first saw the case. Blank for cases already in the baseline |
| `LAST_UPDATED` | Date this tool last saw the status change. Blank for unchanged baseline cases |
| `CHANGE` | In the master and new/changed CSVs only: `new case` or `status: <old> -> <new>` |

Sponsor name and representative organization (`SprName`, `RepName`) are not in the FAA search and come from
`enrich_faa.py` or your own file. `FWSStatus` and `ExpDate` (determination expiration) are **not in this
data at all**. They exist in the USFWS/FAA dataset your GIS layer is built from.

## Status values and the four categories

Status wording seen so far: `Studying`, `Reevaluating`, `Public Comment`, `Determined - No Hazard`.
Hazard determinations have not yet appeared in pulled data, so their exact wording is unconfirmed.

The dashboard groups cases into the same four layers as the GIS map. The rules are in `build_dashboard.py`
(function `cat`):

| Category | Rule |
|---|---|
| Not Yet Determined | status contains studying, reevaluating, comment, in-progress, pending, additional or review |
| Determined, with Build Date | status contains "no hazard" and `BUILT_DATE` is not blank or `-` |
| Determined, No Build Date | status contains "no hazard" and `BUILT_DATE` is blank or `-` |
| Determined Hazard | any other status containing "hazard" (this currently includes "Notice of Presumed Hazard") |
| Not shown | status contains terminated, withdrawn or expired, or matches none of the above |

Whether "built" is reliably indicated by `BUILT_DATE` has not been checked, because no determined cases have
been pulled yet. A status that is new to the FAA wording may land in the wrong group or be hidden.

## Known limits

1. **Completeness is unproven.** A 120-day pull on 2026-12-01 returned 1,342 NM and 1,430 TX cases, all
   under study (NM submitted 2026-10-15 to 2026-11-03, TX 2026-08-13 to 2026-11-17). A 365-day search run in a
   browser returned 2,076 NM cases including at least one determined case. Re-check with a 365-day pull
   before relying on determined counts.
2. **No expiration dates.** A determination can expire (commonly about 18 months after issue unless the
   structure is built or an extension is granted; confirm against current FAA rules). Old determined cases
   may be expired and still appear as determined.
3. **Cumulative master.** Cases stay in the master file after they leave the pull window, and their status
   stops updating once they do. Keep the window wide enough to catch status changes on older filings.
4. **Status text must match the baseline.** See README.
5. **Backend can change.** See README.

## Privacy

Case data is public FAA filing information. `enrich_faa.py` keeps only the sponsor name and the
representative's organization. The FAA response also contains addresses, phone numbers and contact people;
these are discarded and never written to disk. A sponsor name can be an individual's name for small filers.
