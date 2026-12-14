DGP1.eyJ2IjoxLCJyIjoiMjIzMDc3IiwibiI6IlJpZGRoaSBQb3dsZSIsInMiOjE3OTcyMjc1MDQ2MjMsImEiOnsiYTEiOiIyNzI1MTkiLCJhMiI6IjY1MjQ3LjAwIEdCIiwiYTMiOiIyNCIsImE0IjoiNDIuMDkgJSIsImE1IjoiTUgxMTIzLTEsIE1INjU3NC0yLCBNSDU2NjEtMSwgTUg5Nzg0LTEiLCJhNiI6IjY1MjUwLjE3IiwiYTciOiIyMSJ9LCJ0Ijp7ImExIjpbOTg1NzM3OSw5ODU3Mzc5XSwiYTIiOls5ODY3MDM3LDk4NjcwMzddLCJhMyI6Wzk4ODE1ODEsOTg4MTU4MV0sImE0IjpbOTg5MzU3OSw5ODkzNTc5XSwiYTUiOls5OTA4ODY2LDk5MDg4NjZdLCJhNiI6WzEwMTAyODE5LDEwMTAyODE5XSwiYTciOlsxMDExMzA1MSwxMDExMzA1MV19LCJjciI6Mzk2ODc5OSwiZyI6MTAxMTQ1MTF9.29o7v5

# DigiPlus Network Monitoring System

A data engineering and network analytics project developed for the DigiPlus IT Campus Assessment.

## Project Overview

This project processes mobile network KPI data to monitor network performance, identify service interruptions, detect sleeping cells, and visualize network health through an interactive Streamlit dashboard.

The system is designed to handle duplicate records, late-arriving data, and large datasets using streaming data ingestion, multiprocessing, and SQLite storage.

## Objectives

- Process mobile network KPI readings.
- Handle duplicate and late-arriving records.
- Implement streaming data ingestion.
- Use multiprocessing for parallel data processing.
- Calculate network traffic and detect counter resets.
- Identify planned and unplanned network incidents.
- Detect potential sleeping cells.
- Store processed results in SQLite.
- Visualize network performance using Streamlit and Plotly.

## Dataset

| Dataset | Description |
|---|---|
| `kpi_5min.csv` | Mobile network KPI readings |
| `cells.csv` | Cell information and metadata |
| `maintenance.csv` | Planned maintenance windows |
| `kpi_late.csv` | Additional late-arriving KPI records |

Initial dataset statistics:

- KPI records: 278,015
- Cells: 480
- Duplicate records identified: 5,496
- Decommissioned cells: 6
- Reading interval: 5 minutes
- Observation period: Approximately 48 hours

## Technology Stack

- Python 3.13
- Pandas
- NumPy
- SQLite
- Streamlit
- Plotly
- Multiprocessing
- Git and GitHub

## Data Processing Rules

1. Duplicate readings are resolved using the highest `ingest_seq`.
2. Maximum permitted lateness for normal ingestion is two hours.
3. Explicitly supplied late records are handled through the assessment change request.
4. Traffic is calculated using differences in cumulative byte counters.
5. Counter decreases are treated as counter resets.
6. The first reading contributes zero traffic.
7. A cell is considered down when `avail_sec = 0`.
8. The updated incident rule requires three or more consecutive down intervals.
9. An incident is planned only when it falls entirely within a maintenance window.
10. Maintenance timestamps are converted from IST to UTC before comparison with KPI timestamps.

## Initial Analysis Findings

The following are provisional findings from the initial analysis, before applying the change request:

| Metric | Initial result |
|---|---:|
| Total site incidents | 32 |
| Planned incidents | 8 |
| Unplanned incidents | 24 |
| Sleeping-cell suspects | 4 |
| Total traffic | 65.247 TB |
| Mean PRB utilisation | 42.09% |

Initial sleeping-cell suspects:

- MH1123-1
- MH6574-2
- MH5661-1
- MH9784-1

These results require verification and recalculation following the assessment change request.

## Assessment Change Request

Two updates are required:

**1. Late-arriving data**

- Import `kpi_late.csv`.
- Process records arriving more than two hours late.
- Fill missing intervals.
- Replace existing readings when the incoming record has a higher `ingest_seq`.
- Recalculate affected dependent metrics.

**2. Updated incident detection**

- An incident now requires at least three consecutive down intervals instead of two.
- Existing incident results must be recalculated.

## Project Structure

```text
night_shift_handover/
│
├── .streamlit/
├── data/
│   ├── kpi_5min.csv
│   ├── cells.csv
│   ├── maintenance.csv
│   └── kpi_late.csv
│
├── nightshift_detection/
│   ├── src/
│   ├── tests/
│   └── logs/
│
├── inspect_data.py
├── README.md
└── LICENSE
```

*Update this structure to match the final implemented files.*

## Installation and Setup

Clone the repository:

```bash
git clone https://github.com/riddhi042/night_shift_handover.git
cd night_shift_handover
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it on Windows:

```bash
source .venv/Scripts/activate
```

Install dependencies:

```bash
pip install pandas numpy streamlit plotly
```

## Running the Project

Run the data processing pipeline using its final entry-point script.

Launch the Streamlit dashboard:

```bash
streamlit run path/to/dashboard.py
```

Replace the placeholder with the actual dashboard file path.

## Testing

Run the project tests using:

```bash
pytest -v
```

Additional pipeline verification should cover:

- Streaming ingestion
- Multiprocessing
- Duplicate resolution
- Late-arriving records
- Counter resets
- Incident detection

## Project Status

- Initial data analysis: Mostly complete
- Data engineering: In progress
- Late-arriving data integration: Pending verification
- Updated incident detection: Pending verification
- Dashboard: Developed; final integration and validation pending
- Assessment answers A1–A7: Pending final verification
- Submission receipt: Pending

## Author

Developed as part of the DigiPlus IT Campus Assessment.
