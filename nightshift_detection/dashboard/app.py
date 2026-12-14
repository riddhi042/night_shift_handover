"""Night Shift Handover - network operations console.

Read-only over the SQLite database produced by the pipeline.
Run:  streamlit run dashboard/app.py
DB path: sidebar field, or env var NSH_DB (default: night_shift.db).
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st
from plotly.subplots import make_subplots

st.set_page_config(page_title="Night Shift Handover", page_icon="📡", layout="wide")

# --------------------------------------------------------------------------- #
# Schema contract (required columns). Optional columns are detected at runtime.
# --------------------------------------------------------------------------- #
REQUIRED = {
    "kpi_clean": {"cell_id", "site_id", "interval_start", "avail_sec",
                  "traffic_bytes", "prb_util_pct", "is_down"},
    "incidents": {"incident_id", "site_id", "start_ts", "end_ts",
                  "duration_min", "is_planned"},
    "sleeping_cell_suspects": {"cell_id", "site_id", "expected_traffic_bytes",
                               "actual_traffic_bytes", "evidence"},
    "pipeline_runs": {"started_at", "rows_input", "duration_sec", "workers"},
}
TS_FMT = "%Y-%m-%d %H:%M:%S"

st.markdown(
    """
    <style>
    .block-container {padding-top: 1.4rem; max-width: 1500px;}
    div[data-testid="stMetric"] {
        background: #131c2e; border: 1px solid #22304a; border-radius: 10px;
        padding: 12px 16px;
    }
    div[data-testid="stMetricLabel"] p {color: #8fa3c4; font-size: 0.8rem;}
    h1, h2, h3 {letter-spacing: 0.2px;}
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- #
# Data access (read-only, cached; cache key includes the DB file mtime)
# --------------------------------------------------------------------------- #
def connect(db_path: str) -> sqlite3.Connection:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


@st.cache_data(show_spinner=False)
def _query(db_path: str, mtime: float, sql: str, params: tuple) -> pd.DataFrame:
    with closing(connect(db_path)) as con:
        return pd.read_sql_query(sql, con, params=params)


@st.cache_data(show_spinner=False)
def _columns(db_path: str, mtime: float) -> dict[str, set[str]]:
    with closing(connect(db_path)) as con:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
                for t in tables}


def schema_problems(cols: dict[str, set[str]]) -> list[str]:
    problems = []
    for table, needed in REQUIRED.items():
        if table not in cols:
            problems.append(f"Missing table `{table}`")
        elif needed - cols[table]:
            problems.append(
                f"Table `{table}` is missing columns: {sorted(needed - cols[table])}")
    return problems


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def fmt_bytes(n: float | None) -> str:
    if n is None or pd.isna(n):
        return "-"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1000 or unit == "PB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.2f} {unit}"
        n /= 1000
    return f"{n:,.2f} PB"


def style(fig: go.Figure, height: int | None = None) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=10, r=10, t=40, b=10),
        height=height,
        legend=dict(orientation="h", y=1.1, x=0),
    )
    return fig


def render_evidence(raw) -> None:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)) or str(raw).strip() == "":
        st.info("No evidence recorded for this suspect.")
        return
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError):
        st.markdown(str(raw))
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            st.markdown(f"- **{str(k).replace('_', ' ')}:** {v}")
    elif isinstance(obj, list):        
        for item in obj:
            st.markdown(f"- {item}")
    else:
        st.markdown(str(obj))


SEVERITY_ICON = {"high": "🔴 high", "critical": "🔴 critical", "review": "🟠 review",
                 "medium": "🟠 medium", "low": "🟡 low"}


# --------------------------------------------------------------------------- #
# Sidebar: DB selection + validation
# --------------------------------------------------------------------------- #
st.sidebar.title("📡 Night Shift Handover")
db_path = st.sidebar.text_input("SQLite database", os.environ.get("NSH_DB", "night_shift.db"))
if st.sidebar.button("↻ Reload data"):
    st.cache_data.clear()

if not Path(db_path).is_file():
    st.error(f"Database not found: `{db_path}`. Run the pipeline first, "
             "or set the path in the sidebar / `NSH_DB`.")
    st.stop()

MTIME = os.path.getmtime(db_path)
COLS = _columns(db_path, MTIME)
problems = schema_problems(COLS)
if problems:
    st.error("The database does not match the schema this dashboard expects:")
    for p in problems:
        st.markdown(f"- {p}")
    st.stop()


def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    return _query(db_path, MTIME, sql, params)


bounds = q("SELECT MIN(interval_start) AS lo, MAX(interval_start) AS hi FROM kpi_clean")
if bounds.loc[0, "lo"] is None:
    st.warning("`kpi_clean` is empty - nothing to display yet.")
    st.stop()
T_MIN = pd.Timestamp(bounds.loc[0, "lo"]).to_pydatetime()
T_MAX = pd.Timestamp(bounds.loc[0, "hi"]).to_pydatetime()
st.sidebar.caption(f"Data window (UTC)\n\n{T_MIN:%d %b %H:%M} → {T_MAX:%d %b %H:%M}")

st.title("Network Operations Console")
tab_inc, tab_act, tab_sleep, tab_perf = st.tabs(
    ["🚨 Incidents", "🔥 Cell activity", "😴 Sleeping-cell suspects", "⚡ Performance"])

# --------------------------------------------------------------------------- #
# 1. Incidents
# --------------------------------------------------------------------------- #
with tab_inc:
    inc = q("SELECT * FROM incidents ORDER BY start_ts")
    inc["start_ts"] = pd.to_datetime(inc["start_ts"])
    inc["end_ts"] = pd.to_datetime(inc["end_ts"])
    inc["Status"] = np.where(inc["is_planned"].astype(int) == 1, "Planned", "Unplanned")

    f1, f2, f3 = st.columns([1.2, 2, 1])
    status_sel = f1.multiselect("Status", ["Unplanned", "Planned"],
                                default=["Unplanned", "Planned"])
    site_sel = f2.multiselect("Sites", sorted(inc["site_id"].unique()),
                              placeholder="All sites")
    max_dur = float(inc["duration_min"].max()) if len(inc) else 0.0
    min_dur = f3.number_input("Min duration (min)", 0.0, max(max_dur, 1.0), 0.0, step=5.0)

    view = inc[inc["Status"].isin(status_sel) & (inc["duration_min"] >= min_dur)]
    if site_sel:
        view = view[view["site_id"].isin(site_sel)]

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Total incidents", f"{len(view):,}")
    k2.metric("Unplanned", f"{(view['Status'] == 'Unplanned').sum():,}")
    k3.metric("Planned", f"{(view['Status'] == 'Planned').sum():,}")
    k4.metric("Total downtime", f"{view['duration_min'].sum() / 60:,.1f} h")
    k5.metric("Longest incident",
              f"{view['duration_min'].max():,.0f} min" if len(view) else "-")

    if view.empty:
        st.info("No incidents match the current filters.")
    else:
        c1, c2 = st.columns(2)
        fig = px.histogram(view, x="duration_min", color="Status", nbins=30,
                           color_discrete_map={"Unplanned": "#ff4b4b", "Planned": "#00c2ff"},
                           title="Incident duration distribution (min)")
        c1.plotly_chart(style(fig, 320), width="stretch")

        hourly = (view.set_index("start_ts").groupby([pd.Grouper(freq="1h"), "Status"])
                  .size().rename("incidents").reset_index())
        fig = px.bar(hourly, x="start_ts", y="incidents", color="Status",
                     color_discrete_map={"Unplanned": "#ff4b4b", "Planned": "#00c2ff"},
                     title="Incidents started per hour")
        c2.plotly_chart(style(fig, 320), width="stretch")

        show = ["incident_id", "site_id", "Status", "start_ts", "end_ts", "duration_min"]
        show += [c for c in ("cells_affected", "cell_ids") if c in inc.columns]
        st.dataframe(
            view[show].sort_values("start_ts"), hide_index=True, width="stretch",
            column_config={
                "incident_id": "ID", "site_id": "Site",
                "start_ts": st.column_config.DatetimeColumn("Start", format="DD MMM HH:mm"),
                "end_ts": st.column_config.DatetimeColumn("End", format="DD MMM HH:mm"),
                "duration_min": st.column_config.NumberColumn("Duration (min)", format="%.0f"),
                "cells_affected": "Cells",
                "cell_ids": "Cell IDs",
            })

# --------------------------------------------------------------------------- #
# 2. Cell activity heatmap
# --------------------------------------------------------------------------- #
with tab_act:
    cell_map = q("SELECT DISTINCT cell_id, site_id FROM kpi_clean ORDER BY site_id, cell_id")

    r1, r2, r3 = st.columns([2, 1.2, 1.2])
    metric = r1.radio("Metric", ["Down share", "Traffic", "PRB utilisation"], horizontal=True)
    bin_min = r2.select_slider("Time bin (min)", [5, 15, 30, 60], value=30)
    log_scale = r3.checkbox("Log scale (traffic)", value=True, disabled=metric != "Traffic")

    r4, r5 = st.columns(2)
    act_sites = r4.multiselect("Sites", sorted(cell_map["site_id"].unique()),
                               placeholder="All sites", key="act_sites")
    pool = cell_map[cell_map["site_id"].isin(act_sites)] if act_sites else cell_map
    act_cells = r5.multiselect("Cells", list(pool["cell_id"]),
                               placeholder=f"All {len(pool)} cells", key="act_cells")

    t_lo, t_hi = st.slider("Time range (UTC)", min_value=T_MIN, max_value=T_MAX,
                           value=(T_MIN, T_MAX), step=pd.Timedelta(minutes=5).to_pytimedelta(),
                           format="DD MMM HH:mm")

    agg = {"Down share": "AVG(is_down)", "Traffic": "SUM(traffic_bytes)",
           "PRB utilisation": "AVG(prb_util_pct)"}[metric]
    where, params = ["interval_start BETWEEN ? AND ?"], [t_lo.strftime(TS_FMT), t_hi.strftime(TS_FMT)]
    if act_cells:
        where.append(f"cell_id IN ({','.join('?' * len(act_cells))})")
        params += act_cells
    elif act_sites:
        where.append(f"site_id IN ({','.join('?' * len(act_sites))})")
        params += act_sites
    sec = bin_min * 60
    data = q(
        f"""SELECT cell_id, site_id,
                   (CAST(strftime('%s', interval_start) AS INTEGER) / {sec}) * {sec} AS bucket,
                   {agg} AS v
            FROM kpi_clean WHERE {' AND '.join(where)}
            GROUP BY cell_id, site_id, bucket""",
        tuple(params))

    if data.empty:
        st.info("No readings for the selected filters.")
    else:
        order = (data[["site_id", "cell_id"]].drop_duplicates()
                 .sort_values(["site_id", "cell_id"]))
        grid = data.pivot(index="cell_id", columns="bucket", values="v").reindex(order["cell_id"])
        site_of = order.set_index("cell_id")["site_id"]
        x = pd.to_datetime(grid.columns, unit="s")
        z = grid.to_numpy(dtype=float)

        # network-level summary line above the heatmap
        if metric == "Down share":
            summary, s_title = (np.nan_to_num(z) > 0).sum(axis=0), "Cells with ≥1 down interval"
        elif metric == "Traffic":
            summary, s_title = np.nansum(z, axis=0), "Total traffic (bytes)"
        else:
            summary, s_title = np.nanmean(z, axis=0), "Mean PRB utilisation (%)"
        fig_s = go.Figure(go.Scatter(x=x, y=summary, mode="lines", fill="tozeroy",
                                     line=dict(color="#00c2ff", width=1.5)))
        fig_s.update_layout(title=s_title)
        st.plotly_chart(style(fig_s, 190), width="stretch")

        zmin = zmax = None
        colorscale, cbar = "Inferno", metric
        if metric == "Down share":
            zmin, zmax = 0, 1
            colorscale = [[0, "#12202e"], [1, "#ff4b4b"]]
            cbar = "Share of intervals down"
        elif metric == "PRB utilisation":
            zmin, zmax = 0, 100
            cbar = "PRB %"
        elif log_scale:
            z = np.log10(1 + np.clip(z, 0, None))
            cbar = "log10(1 + bytes)"

        hover_site = np.tile(site_of.loc[grid.index].to_numpy()[:, None], (1, z.shape[1]))
        fig = go.Figure(go.Heatmap(
            z=z, x=x, y=grid.index.tolist(), customdata=hover_site,
            zmin=zmin, zmax=zmax, colorscale=colorscale,
            colorbar=dict(title=cbar), xgap=0, ygap=0, hoverongaps=False,
            hovertemplate="Cell %{y} (site %{customdata})<br>%{x|%d %b %H:%M}"
                          "<br>value %{z:.3f}<extra></extra>"))
        fig.update_yaxes(autorange="reversed", showticklabels=len(grid) <= 60, title="Cell")
        fig.update_xaxes(title="Time (UTC)")
        st.plotly_chart(style(fig, 720), width="stretch")
        st.caption(f"{len(grid)} cells × {grid.shape[1]} time bins. "
                   "Grey gaps are intervals with no reading; cells are ordered by site.")

# --------------------------------------------------------------------------- #
# 3. Sleeping-cell suspects
# --------------------------------------------------------------------------- #
with tab_sleep:
    sus = q("SELECT * FROM sleeping_cell_suspects")
    sus_cols = COLS["sleeping_cell_suspects"]
    if sus.empty:
        st.info("The pipeline did not flag any sleeping-cell suspects.")
    else:
        exp_b, act_b = sus["expected_traffic_bytes"], sus["actual_traffic_bytes"]
        sus["traffic_deficit"] = np.where(exp_b > 0, 1 - act_b / exp_b, np.nan)

        if "severity" in sus_cols:
            sev_opts = sorted(sus["severity"].dropna().unique())
            sev_sel = st.multiselect("Severity", sev_opts, default=sev_opts)
            sus = sus[sus["severity"].isin(sev_sel) | sus["severity"].isna()]
        sort_col = "confidence" if "confidence" in sus_cols else "traffic_deficit"
        sus = sus.sort_values(sort_col, ascending=False, na_position="last").reset_index(drop=True)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Suspect cells", f"{sus['cell_id'].nunique():,}")
        m2.metric("Sites affected", f"{sus['site_id'].nunique():,}")
        m3.metric("Expected traffic", fmt_bytes(sus["expected_traffic_bytes"].sum()))
        m4.metric("Actual traffic", fmt_bytes(sus["actual_traffic_bytes"].sum()))

        disp = sus.copy()
        if "severity" in disp:
            disp["severity"] = disp["severity"].map(
                lambda s: SEVERITY_ICON.get(str(s).lower(), s) if pd.notna(s) else "-")
        disp["Expected"] = disp["expected_traffic_bytes"].map(fmt_bytes)
        disp["Actual"] = disp["actual_traffic_bytes"].map(fmt_bytes)
        cols = ["cell_id", "site_id"]
        cols += [c for c in ("severity", "confidence") if c in disp]
        cols += ["Expected", "Actual", "traffic_deficit", "evidence"]
        st.dataframe(
            disp[cols], hide_index=True, width="stretch",
            column_config={
                "cell_id": "Cell", "site_id": "Site", "severity": "Severity",
                "confidence": st.column_config.ProgressColumn(
                    "Confidence", min_value=0.0, max_value=1.0, format="%.2f"),
                "traffic_deficit": st.column_config.ProgressColumn(
                    "Traffic deficit", min_value=0.0, max_value=1.0, format="percent"),
                "evidence": st.column_config.TextColumn("Evidence", width="large"),
            })

        top = sus.head(20)
        fig = go.Figure([
            go.Bar(name="Expected", x=top["cell_id"], y=top["expected_traffic_bytes"],
                   marker_color="#5b6b8c"),
            go.Bar(name="Actual", x=top["cell_id"], y=top["actual_traffic_bytes"],
                   marker_color="#ff4b4b")])
        fig.update_layout(barmode="group", title="Expected vs actual traffic (top 20 suspects)",
                          yaxis_title="Bytes")
        st.plotly_chart(style(fig, 340), width="stretch")

        st.subheader("Suspect detail")
        pick = st.selectbox("Cell", sus["cell_id"] + "  ·  site " + sus["site_id"])
        row = sus.iloc[(sus["cell_id"] + "  ·  site " + sus["site_id"]).tolist().index(pick)]
        d1, d2 = st.columns([1, 2])
        with d1:
            st.markdown("**Evidence**")
            render_evidence(row["evidence"])
            st.metric("Expected", fmt_bytes(row["expected_traffic_bytes"]))
            st.metric("Actual", fmt_bytes(row["actual_traffic_bytes"]))
        with d2:
            hist = q("""SELECT interval_start, traffic_bytes, prb_util_pct, is_down
                        FROM kpi_clean WHERE cell_id = ? ORDER BY interval_start""",
                     (row["cell_id"],))
            hist["interval_start"] = pd.to_datetime(hist["interval_start"])
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_trace(go.Scatter(x=hist["interval_start"], y=hist["traffic_bytes"],
                                     name="Traffic (bytes)", line=dict(color="#00c2ff")),
                          secondary_y=False)
            fig.add_trace(go.Scatter(x=hist["interval_start"], y=hist["prb_util_pct"],
                                     name="PRB %", line=dict(color="#ffb020", width=1)),
                          secondary_y=True)
            if "window_start" in sus_cols and pd.notna(row.get("window_start")):
                fig.add_vrect(x0=row["window_start"], x1=row.get("window_end") or T_MAX,
                              fillcolor="#ff4b4b", opacity=0.15, line_width=0,
                              annotation_text="suspect window")
            fig.update_layout(title=f"{row['cell_id']} - traffic and PRB over time")
            fig.update_yaxes(title_text="Bytes / interval", secondary_y=False)
            fig.update_yaxes(title_text="PRB %", range=[0, 100], secondary_y=True)
            st.plotly_chart(style(fig, 380), width="stretch")

# --------------------------------------------------------------------------- #
# 4. Performance
# --------------------------------------------------------------------------- #
with tab_perf:
    runs = q("SELECT * FROM pipeline_runs ORDER BY started_at DESC")
    if runs.empty:
        st.info("No pipeline run has been recorded.")
    else:
        last = runs.iloc[0]
        rps = (last["rows_per_sec"] if "rows_per_sec" in runs and pd.notna(last.get("rows_per_sec"))
               else last["rows_input"] / last["duration_sec"])
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Input rows processed", f"{int(last['rows_input']):,}")
        p2.metric("Processing time", f"{last['duration_sec']:.2f} s")
        p3.metric("Rows / second", f"{rps:,.0f}")
        p4.metric("Workers", f"{int(last['workers'])}")
        st.caption(f"Latest run started {last['started_at']} (UTC).")

        extras = [c for c in runs.columns
                  if c not in {"run_id", "started_at", "rows_input", "duration_sec",
                               "workers", "rows_per_sec"}]
        if extras:
            st.markdown("**Run details**")
            st.dataframe(runs[extras].head(1).T.rename(columns={0: "value"}), width="stretch")

        cov = q("""SELECT COUNT(*) AS n_rows, COUNT(DISTINCT cell_id) AS n_cells,
                          COUNT(DISTINCT interval_start) AS n_intervals FROM kpi_clean""").iloc[0]
        expected = int(cov["n_cells"]) * int(cov["n_intervals"])
        st.markdown("**Output coverage**")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Clean readings stored", f"{int(cov['n_rows']):,}")
        c2.metric("Cells", f"{int(cov['n_cells']):,}")
        c3.metric("Distinct intervals", f"{int(cov['n_intervals']):,}")
        c4.metric("Cells × intervals present", f"{cov['n_rows'] / expected:.2%}" if expected else "-")
        st.caption(f"Database size: {os.path.getsize(db_path) / 1_048_576:,.1f} MB")

        if len(runs) > 1:
            with st.expander("Run history"):
                st.dataframe(runs, hide_index=True, width="stretch")