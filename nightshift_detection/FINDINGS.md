# Night Shift Handover: findings

Reproduce: `python -m analysis.verify DATA_DIR [OUT_DIR] [LATE_CSV]`

**Change-request status:** The original figures below are baseline findings,
not post-change answers. The verifier now automatically ingests
`DATA_DIR/kpi_late.csv` when present (or accepts an explicit third path),
allows those authorised backfill rows through the lateness filter, and resolves
same-cell/same-interval conflicts by highest `ingest_seq`. All downstream
metrics are then recomputed from the merged readings. The incident detector's
assessment default is now three consecutive known down intervals. The ZIP used
for this revision did not include the raw KPI files or `kpi_late.csv`, so the
post-change traffic and incident totals have not yet been recalculated.

## Data
- 278,015 data rows, 272,519 unique (cell, interval); 5,496 extra duplicate rows.
- 2,174 duplicate rows differ from the first copy, so "highest ingest_seq wins" matters.
- No row is more than 2 h behind the newest timestamp seen earlier in the file.
- 480 cells, 160 sites, 6 decommissioned cells (no rows after decommissioning).
- 1,898 expected readings are missing (274,417 expected after decommissioning).
- 98 counter decreases (treated as restarts).

## Traps in the data
- KPI `ts` is UTC; maintenance times are IST. Without conversion 0 incidents are
  planned; with it, 8 are.

## Data dictionary: the wrong line is `prb_util`
The dictionary says ALPHA and CHARLIE send a percentage and BRAVO sends a 0-1 ratio.
In the data, BRAVO and CHARLIE are the other way round:

| Vendor | Non-empty rows | Values <= 1 | Maximum | Actual unit |
|---|---|---|---|---|
| ALPHA | 114,732 | 265 | 99.5 | percentage |
| BRAVO | 103,690 | 212 | 99.5 | percentage |
| CHARLIE | 58,233 | 58,233 | 0.995 | ratio |

Fix: multiply CHARLIE by 100 and leave BRAVO unchanged. Counts are raw rows,
including duplicates. ALPHA and BRAVO values <= 1 are low percentages.

## Results
- Baseline only (old two-interval rule): 32 site incidents (from 60 cell incidents): 8 planned, 24 unplanned. Do not use these as A7.
- Maintenance at MH2171 and MH5504 has no matching incident. An approved window
  does not mean the work happened.
- 4 sleeping suspects, all on 8 Dec: zero traffic, zero RRC users, zero call
  attempts, PRB about 2% against about 56%, site neighbours normal.

| Cell | UTC | IST | Zero intervals | Expected traffic |
|---|---|---|---|---|
| MH1123-1 | 06:20-11:15 | 11:50-16:45 | 59 | 12.5 GB |
| MH6574-2 | 06:25-11:20 | 11:55-16:50 | 59 | 43.6 GB |
| MH5661-1 | 04:50-09:45 | 10:20-15:15 | 57 | 6.7 GB |
| MH9784-1 | 08:10-12:35 | 13:40-18:05 | 53 | 44.7 GB |

- Baseline traffic before the late-data change: 65.247 TB (decimal). Do not use this as A6 until the late file is processed.
- Mean PRB utilisation (empty excluded, CHARLIE scaled): 42.09%.

## Threshold choice
The activity floor was raised from 1 MB to 10 MB per interval after inspecting the
data. At 1 MB there were 5 extra hits of 35-45 minutes in quiet night hours, each
expecting under 50 MB in total. The same 4 cells result for floors of 5-50 MB.
At a 10 MB floor they also hold for low ratios 0.05-0.30 and minimum runs 3-24.

## Implementation and performance
- Detection is rule-based; no ML.
- The verification script took 12 s and 209 MB peak, single process.
  It keeps every unique reading in memory: it is not the production pipeline.
  A pipeline can finalise intervals older than the 2 h watermark and split work
  by site.
- `ts` is the start of the interval in UTC, as the dictionary states.
