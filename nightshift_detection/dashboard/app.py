"""Night Shift Handover - network operations console (v2).

Read-only over the SQLite database produced by run_and_load.py.
Local:  streamlit run dashboard/app.py
DB:     auto-detected next to the project, or set NSH_DB / use the sidebar.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

st.set_page_config(page_title="Night Shift Handover", page_icon="📡", layout="wide")

HERE = Path(__file__).resolve().parent
RED, BLUE, AMBER, GREEN, MUTED = "#ff6b6b", "#42d6a4", "#f4c76b", "#42d6a4", "#8aa7a0"
STATUS_COLORS = {"Unplanned": RED, "Planned": BLUE}
TS_FMT = "%Y-%m-%d %H:%M:%S"

REQUIRED = {
    "kpi_clean": {"cell_id", "site_id", "interval_start", "avail_sec",
                  "traffic_bytes", "prb_util_pct", "is_down"},
    "incidents": {"incident_id", "site_id", "start_ts", "end_ts",
                  "duration_min", "is_planned"},
    "sleeping_cell_suspects": {"cell_id", "site_id", "expected_traffic_bytes",
                               "actual_traffic_bytes", "evidence"},
    "pipeline_runs": {"started_at", "rows_input", "duration_sec", "workers"},
}
SEVERITY_ICON = {"high": "🔴 high", "critical": "🔴 critical", "review": "🟠 review",
                 "medium": "🟠 medium", "low": "🟡 low"}

st.markdown(
    """
    <style>
    :root {
        --nsh-bg: #100d1d;
        --nsh-panel: #1d1730;
        --nsh-panel-soft: #271d3d;
        --nsh-border: rgba(190, 145, 255, .18);
        --nsh-purple: #a855f7;
        --nsh-purple-bright: #c084fc;
        --nsh-mint: #43d6b4;
        --nsh-muted: #b7a9ca;
    }
    .stApp {
        background:
            radial-gradient(ellipse at 8% 0%, rgba(153, 76, 226, .22), transparent 34%),
            radial-gradient(ellipse at 92% 10%, rgba(53, 205, 174, .12), transparent 30%),
            linear-gradient(135deg, #100d1d 0%, #171127 52%, #100d1d 100%);
        color: #f7f1ff;
    }
    .block-container {padding-top: 1.35rem; padding-bottom: 3rem; max-width: 1560px;}
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #211535 0%, #151024 100%);
        border-right: 1px solid var(--nsh-border);
    }
    [data-testid="stSidebar"] * {color: #eee4fb;}
    .hero {
        position: relative; overflow: hidden;
        background:
            radial-gradient(circle at 84% 18%, rgba(192,132,252,.20), transparent 23%),
            radial-gradient(circle at 88% 15%, transparent 0 20%, rgba(192,132,252,.14) 20.1% 20.3%, transparent 20.5%),
            linear-gradient(125deg, #38205b 0%, #54247c 48%, #1c3b4b 100%);
        border: 1px solid rgba(215, 177, 255, .25); border-radius: 24px;
        padding: 32px 30px 26px; margin: 4px 0 22px;
        box-shadow: 0 18px 55px rgba(0,0,0,.24);
    }
    .hero:after {
        content: ""; position: absolute; width: 280px; height: 280px;
        right: -155px; bottom: -205px; border: 1px solid rgba(67,214,180,.35);
        border-radius: 50%; pointer-events: none;
    }
    .hero h1 {margin: 0; color: #fff; font-size: clamp(2rem, 3.4vw, 2.8rem);
        line-height: 1.12; font-weight: 700; letter-spacing: -.045em;}
    .hero p {margin: 12px 0 0; max-width: 760px; color: #e4d3f6; font-size: .98rem;}
    .chip {display: inline-block; background: rgba(17, 12, 31, .38);
        border: 1px solid rgba(230, 208, 255, .23); border-radius: 999px;
        padding: 7px 13px; margin: 18px 6px 0 0; font-size: .76rem; color: #f4eaff;}
    div[data-testid="stMetric"] {
        background: linear-gradient(145deg, rgba(43,31,66,.98), rgba(29,23,48,.98));
        border: 1px solid var(--nsh-border); border-top: 2px solid rgba(192,132,252,.82);
        border-radius: 17px; padding: 15px 17px; box-shadow: 0 8px 24px rgba(0,0,0,.16);
        min-height: 108px;
    }
    div[data-testid="stMetricLabel"] p {color: var(--nsh-muted); font-size: .8rem;}
    div[data-testid="stMetricValue"] {color: #fff;}
    div[data-testid="stMetricDelta"] {color: var(--nsh-mint);}
    button[data-baseweb="tab"] {font-weight: 650; color: #c1b1d7; padding-bottom: 12px;}
    button[data-baseweb="tab"][aria-selected="true"] {
        color: #d9b5ff; border-bottom-color: #b66cff;
    }
    [data-testid="stTabs"] [role="tablist"] {
        gap: 12px; border-bottom: 1px solid var(--nsh-border);
    }
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        border: 1px solid var(--nsh-border); border-radius: 13px; overflow: hidden;
    }
    div[data-baseweb="select"] > div, div[data-baseweb="input"] > div,
    div[data-baseweb="textarea"] > div {
        background: #241a38; border-color: rgba(190,145,255,.24); border-radius: 10px;
    }
    .stButton button {
        background: linear-gradient(100deg, #a855f7, #7c3aed); color: white;
        border: 0; border-radius: 999px; font-weight: 700; padding: .48rem 1.2rem;
    }
    .stButton button:hover {background: #bd78ff; color: white; border: 0;}
    h1, h2, h3 {color: #f8f2ff; letter-spacing: -.025em;}
    p, label, .stCaption {color: #d0c2df;}
    [data-testid="stExpander"] {
        border: 1px solid var(--nsh-border); border-radius: 12px;
        background: rgba(35, 26, 55, .55);
    }
    hr {border-color: var(--nsh-border);}
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- #
# Database location + read-only cached access
# --------------------------------------------------------------------------- #
def default_db() -> str:
    candidates = [os.environ.get("NSH_DB"), HERE.parent / "night_shift.db",
                  HERE / "night_shift.db", Path.cwd() / "night_shift.db",
                  Path.cwd() / "nightshift_detection" / "night_shift.db"]
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    return str(HERE.parent / "night_shift.db")


def connect(db_path: str) -> sqlite3.Connection:
    return sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)


@st.cache_data(show_spinner=False)
def _query(db_path: str, mtime: float, sql: str, params: tuple) -> pd.DataFrame:
    with closing(connect(db_path)) as con:
        return pd.read_sql_query(sql, con, params=params)


@st.cache_data(show_spinner=False)
def _columns(db_path: str, mtime: float) -> dict[str, set[str]]:
    with closing(connect(db_path)) as con:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")} for t in tables}


def schema_problems(cols: dict[str, set[str]]) -> list[str]:
    out = []
    for table, needed in REQUIRED.items():
        if table not in cols:
            out.append(f"Missing table `{table}`")
        elif needed - cols[table]:
            out.append(f"Table `{table}` is missing columns: {sorted(needed - cols[table])}")
    return out


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def fmt_bytes(n) -> str:
    if n is None or pd.isna(n):
        return "-"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1000 or unit == "PB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.2f} {unit}"
        n /= 1000
    return f"{n:,.2f} PB"


def style(fig: go.Figure, height: int | None = None) -> go.Figure:
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=10, r=10, t=76, b=12),
                      height=height,
                      legend=dict(orientation="h", y=1.13, x=1, xanchor="right",
                                  yanchor="bottom", bgcolor="rgba(0,0,0,0)"),
                      title=dict(x=0, xanchor="left", y=0.98, yanchor="top",
                                 font=dict(size=16, color="#f7f1ff")),
                      colorway=["#43d6b4", "#ff6b79", "#f4c76b", "#a855f7", "#60a5fa"])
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


# --------------------------------------------------------------------------- #
# Sidebar + validation
# --------------------------------------------------------------------------- #
st.sidebar.title("📡 Night Shift Handover")
with st.sidebar.expander("Data source"):
    db_path = st.text_input("SQLite database", default_db())
    if st.button("↻ Reload data"):
        st.cache_data.clear()

if not Path(db_path).is_file():
    st.error(f"Database not found: `{db_path}`. Run `python run_and_load.py ../data` first, "
             "or fix the path in the sidebar.")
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

inc_all = q("SELECT * FROM incidents ORDER BY start_ts")
inc_all["start_ts"] = pd.to_datetime(inc_all["start_ts"])
inc_all["end_ts"] = pd.to_datetime(inc_all["end_ts"])
inc_all["Status"] = np.where(inc_all["is_planned"].astype(int) == 1, "Planned", "Unplanned")
sus_all = q("SELECT * FROM sleeping_cell_suspects")
runs = q("SELECT * FROM pipeline_runs ORDER BY started_at DESC")
HAS_SEV = "severity" in COLS["sleeping_cell_suspects"]

# --------------------------------------------------------------------------- #
# Hero banner
# --------------------------------------------------------------------------- #
chips = [f"🕒 {T_MIN:%d %b %H:%M} → {T_MAX:%d %b %H:%M} UTC"]
cov = q("SELECT COUNT(*) AS n, COUNT(DISTINCT cell_id) AS c, COUNT(DISTINCT site_id) AS s FROM kpi_clean").iloc[0]
chips += [f"📶 {int(cov['c'])} cells", f"🏢 {int(cov['s'])} sites", f"🧮 {int(cov['n']):,} clean readings"]
if not runs.empty:
    r0 = runs.iloc[0]
    rps = r0["rows_per_sec"] if "rows_per_sec" in runs and pd.notna(r0.get("rows_per_sec")) \
        else r0["rows_input"] / r0["duration_sec"]
    chips += [f"⚡ {int(r0['rows_input']):,} rows in {r0['duration_sec']:.1f}s "
              f"({rps:,.0f} rows/s, {int(r0['workers'])} workers)"]
st.markdown(
    "<div class='hero'><h1>Network visibility.<br>Clearer night shifts.</h1>"
    "<p>Night Shift Handover · DigiPlus network operations console for incidents, cell activity and sleeping-cell monitoring.</p>"
    + "".join(f"<span class='chip'>{c}</span>" for c in chips) + "</div>",
    unsafe_allow_html=True)

tab_home, tab_inc, tab_act, tab_sleep, tab_perf = st.tabs(
    ["🧭 Handover", "🚨 Incidents", "🔥 Cell activity", "😴 Sleeping cells", "⚡ Performance"])

# --------------------------------------------------------------------------- #
# 0. Handover summary
# --------------------------------------------------------------------------- #
with tab_home:
    unpl = inc_all[inc_all["Status"] == "Unplanned"]
    high_n = int((sus_all["severity"].astype(str).str.lower() == "high").sum()) \
        if HAS_SEV and not sus_all.empty else 0
    h1, h2, h3, h4, h5 = st.columns(5)
    h1.metric("Unplanned incidents", f"{len(unpl):,}")
    h2.metric("Planned incidents", f"{len(inc_all) - len(unpl):,}")
    h3.metric("Unplanned downtime", f"{unpl['duration_min'].sum() / 60:,.1f} h")
    h4.metric("Sites hit (unplanned)", f"{unpl['site_id'].nunique():,}")
    h5.metric("Sleeping-cell suspects", f"{len(sus_all):,}",
              f"{high_n} high confidence" if HAS_SEV else None, delta_color="off")

    hourly = q("""SELECT strftime('%Y-%m-%d %H:00:00', interval_start) AS hour,
                         COUNT(DISTINCT CASE WHEN is_down = 1 THEN cell_id END) AS cells_down
                  FROM kpi_clean GROUP BY hour ORDER BY hour""")
    hourly["hour"] = pd.to_datetime(hourly["hour"])
    fig = go.Figure(go.Scatter(x=hourly["hour"], y=hourly["cells_down"], mode="lines",
                               fill="tozeroy", line=dict(color=RED, width=2)))
    fig.update_layout(title="Cells with at least one down interval, per hour",
                      yaxis_title="Cells")
    st.plotly_chart(style(fig, 260), width="stretch")

    left, right = st.columns(2)
    with left:
        st.subheader("Longest unplanned incidents")
        top = unpl.sort_values("duration_min", ascending=False).head(8)
        st.dataframe(top[["site_id", "start_ts", "duration_min"]
                         + (["cells_affected"] if "cells_affected" in top else [])],
                     hide_index=True, width="stretch",
                     column_config={"site_id": "Site",
                                    "start_ts": st.column_config.DatetimeColumn("Start", format="DD MMM HH:mm"),
                                    "duration_min": st.column_config.NumberColumn("Minutes", format="%.0f"),
                                    "cells_affected": "Cells"})
    with right:
        st.subheader("Sleeping-cell suspects")
        if sus_all.empty:
            st.info("No suspects flagged.")
        else:
            mini = sus_all.copy()
            if HAS_SEV:
                mini["Severity"] = mini["severity"].map(
                    lambda s: SEVERITY_ICON.get(str(s).lower(), s) if pd.notna(s) else "-")
            mini["Expected"] = mini["expected_traffic_bytes"].map(fmt_bytes)
            mini["Observed"] = mini["actual_traffic_bytes"].map(fmt_bytes)
            st.dataframe(mini[["cell_id", "site_id"] + (["Severity"] if HAS_SEV else [])
                              + ["Expected", "Observed"]],
                         hide_index=True, width="stretch",
                         column_config={"cell_id": "Cell", "site_id": "Site"})

# --------------------------------------------------------------------------- #
# 1. Incidents
# --------------------------------------------------------------------------- #
with tab_inc:
    f1, f2, f3 = st.columns([1.2, 2, 1])
    status_sel = f1.multiselect("Status", ["Unplanned", "Planned"], default=["Unplanned", "Planned"])
    site_sel = f2.multiselect("Sites", sorted(inc_all["site_id"].unique()), placeholder="All sites")
    max_dur = float(inc_all["duration_min"].max()) if len(inc_all) else 0.0
    min_dur = f3.number_input("Min duration (min)", 0.0, max(max_dur, 1.0), 0.0, step=5.0)

    view = inc_all[inc_all["Status"].isin(status_sel) & (inc_all["duration_min"] >= min_dur)]
    if site_sel:
        view = view[view["site_id"].isin(site_sel)]

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Total incidents", f"{len(view):,}")
    k2.metric("Unplanned", f"{(view['Status'] == 'Unplanned').sum():,}")
    k3.metric("Planned", f"{(view['Status'] == 'Planned').sum():,}")
    k4.metric("Total downtime", f"{view['duration_min'].sum() / 60:,.1f} h")
    k5.metric("Longest incident", f"{view['duration_min'].max():,.0f} min" if len(view) else "-")

    if view.empty:
        st.info("No incidents match the current filters.")
    else:
        gantt = px.timeline(view.sort_values(["site_id", "start_ts"]), x_start="start_ts",
                            x_end="end_ts", y="site_id", color="Status",
                            color_discrete_map=STATUS_COLORS,
                            hover_data={"duration_min": True, "site_id": False},
                            title="Incident timeline by site",
                            labels={"site_id": "Site", "Status": "Status"})
        gantt.update_yaxes(type="category", autorange="reversed", title="Site")
        st.plotly_chart(style(gantt, max(300, 24 * view["site_id"].nunique() + 120)), width="stretch")

        c1, c2 = st.columns(2)
        fig = px.histogram(view, x="duration_min", color="Status", nbins=30,
                           color_discrete_map=STATUS_COLORS,
                           title="Incident duration distribution (min)")
        c1.plotly_chart(style(fig, 320), width="stretch")
        per_hour = (view.set_index("start_ts").groupby([pd.Grouper(freq="1h"), "Status"])
                    .size().rename("incidents").reset_index())
        fig = px.bar(per_hour, x="start_ts", y="incidents", color="Status",
                     color_discrete_map=STATUS_COLORS, title="Incidents started per hour")
        c2.plotly_chart(style(fig, 320), width="stretch")

        show = ["incident_id", "site_id", "Status", "start_ts", "end_ts", "duration_min"]
        show += [c for c in ("cells_affected", "cell_ids") if c in inc_all.columns]
        st.dataframe(view[show].sort_values("start_ts"), hide_index=True, width="stretch",
                     column_config={
                         "incident_id": "ID", "site_id": "Site",
                         "start_ts": st.column_config.DatetimeColumn("Start", format="DD MMM HH:mm"),
                         "end_ts": st.column_config.DatetimeColumn("End (exclusive)", format="DD MMM HH:mm"),
                         "duration_min": st.column_config.NumberColumn("Duration (min)", format="%.0f"),
                         "cells_affected": "Cells", "cell_ids": "Cell IDs"})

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
    data = q(f"""SELECT cell_id, site_id,
                        (CAST(strftime('%s', interval_start) AS INTEGER) / {sec}) * {sec} AS bucket,
                        {agg} AS v
                 FROM kpi_clean WHERE {' AND '.join(where)}
                 GROUP BY cell_id, site_id, bucket""", tuple(params))

    if data.empty:
        st.info("No readings for the selected filters.")
    else:
        order = data[["site_id", "cell_id"]].drop_duplicates().sort_values(["site_id", "cell_id"])
        grid = data.pivot(index="cell_id", columns="bucket", values="v").reindex(order["cell_id"])
        site_of = order.set_index("cell_id")["site_id"]
        x = pd.to_datetime(grid.columns, unit="s")
        z = grid.to_numpy(dtype=float)

        if metric == "Down share":
            summary, s_title = (np.nan_to_num(z) > 0).sum(axis=0), "Cells with ≥1 down interval"
        elif metric == "Traffic":
            summary, s_title = np.nansum(z, axis=0), "Total traffic (bytes)"
        else:
            summary, s_title = np.nanmean(z, axis=0), "Mean PRB utilisation (%)"
        fig_s = go.Figure(go.Scatter(x=x, y=summary, mode="lines", fill="tozeroy",
                                     line=dict(color=BLUE, width=1.5)))
        fig_s.update_layout(title=s_title)
        st.plotly_chart(style(fig_s, 190), width="stretch")

        zmin = zmax = None
        colorscale, cbar = "Inferno", metric
        if metric == "Down share":
            zmin, zmax, colorscale, cbar = 0, 1, [[0, "#12202e"], [1, RED]], "Share of intervals down"
        elif metric == "PRB utilisation":
            zmin, zmax, cbar = 0, 100, "PRB %"
        elif log_scale:
            z, cbar = np.log10(1 + np.clip(z, 0, None)), "log10(1 + bytes)"

        hover_site = np.tile(site_of.loc[grid.index].to_numpy()[:, None], (1, z.shape[1]))
        fig = go.Figure(go.Heatmap(
            z=z, x=x, y=grid.index.tolist(), customdata=hover_site, zmin=zmin, zmax=zmax,
            colorscale=colorscale, colorbar=dict(title=cbar), xgap=0, ygap=0, hoverongaps=False,
            hovertemplate="Cell %{y} (site %{customdata})<br>%{x|%d %b %H:%M}"
                          "<br>value %{z:.3f}<extra></extra>"))
        fig.update_yaxes(autorange="reversed", showticklabels=len(grid) <= 60, title="Cell")
        fig.update_xaxes(title="Time (UTC)")
        st.plotly_chart(style(fig, 720), width="stretch")
        st.caption(f"{len(grid)} cells × {grid.shape[1]} time bins. Blank cells are intervals with "
                   "no reading; cells are ordered by site.")

# --------------------------------------------------------------------------- #
# 3. Sleeping-cell suspects
# --------------------------------------------------------------------------- #
with tab_sleep:
    sus = sus_all.copy()
    sus_cols = COLS["sleeping_cell_suspects"]
    if sus.empty:
        st.info("The pipeline did not flag any sleeping-cell suspects.")
    else:
        sus["traffic_deficit"] = np.where(sus["expected_traffic_bytes"] > 0,
                                          1 - sus["actual_traffic_bytes"] / sus["expected_traffic_bytes"],
                                          np.nan)
        if HAS_SEV:
            sev_opts = sorted(sus["severity"].dropna().unique())
            sev_sel = st.multiselect("Severity", sev_opts, default=sev_opts)
            sus = sus[sus["severity"].isin(sev_sel) | sus["severity"].isna()]
        sort_col = "confidence" if "confidence" in sus_cols else "traffic_deficit"
        sus = sus.sort_values(sort_col, ascending=False, na_position="last").reset_index(drop=True)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Suspect cells", f"{sus['cell_id'].nunique():,}")
        m2.metric("Sites affected", f"{sus['site_id'].nunique():,}")
        m3.metric("Expected traffic", fmt_bytes(sus["expected_traffic_bytes"].sum()))
        m4.metric("Observed traffic", fmt_bytes(sus["actual_traffic_bytes"].sum()))

        disp = sus.copy()
        if HAS_SEV:
            disp["severity"] = disp["severity"].map(
                lambda s: SEVERITY_ICON.get(str(s).lower(), s) if pd.notna(s) else "-")
        disp["Expected"] = disp["expected_traffic_bytes"].map(fmt_bytes)
        disp["Observed"] = disp["actual_traffic_bytes"].map(fmt_bytes)
        cols = ["cell_id", "site_id"] + [c for c in ("severity", "confidence") if c in disp]
        cols += ["Expected", "Observed", "traffic_deficit"]
        st.dataframe(disp[cols], hide_index=True, width="stretch", column_config={
            "cell_id": "Cell", "site_id": "Site", "severity": "Severity",
            "confidence": st.column_config.ProgressColumn("Confidence", min_value=0.0, max_value=1.0, format="%.2f"),
            "traffic_deficit": st.column_config.ProgressColumn("Traffic deficit", min_value=0.0, max_value=1.0, format="percent")})

        top = sus.head(20)
        fig = go.Figure([
            go.Bar(name="Expected", x=top["cell_id"], y=top["expected_traffic_bytes"], marker_color="#5b6b8c"),
            go.Bar(name="Observed", x=top["cell_id"], y=top["actual_traffic_bytes"], marker_color=RED)])
        fig.update_layout(barmode="group", title="Expected vs observed traffic (top 20 suspects)",
                          yaxis_title="Bytes")
        st.plotly_chart(style(fig, 340), width="stretch")

        st.subheader("Suspect detail")
        labels = (sus["cell_id"] + "  ·  site " + sus["site_id"]).tolist()
        pick = st.selectbox("Cell", labels)
        row = sus.iloc[labels.index(pick)]
        d1, d2 = st.columns([1, 2])
        with d1:
            st.markdown("**Evidence**")
            render_evidence(row["evidence"])
            st.metric("Expected", fmt_bytes(row["expected_traffic_bytes"]))
            st.metric("Observed", fmt_bytes(row["actual_traffic_bytes"]))
        with d2:
            hist = q("""SELECT interval_start, traffic_bytes, prb_util_pct FROM kpi_clean
                        WHERE cell_id = ? ORDER BY interval_start""", (row["cell_id"],))
            hist["interval_start"] = pd.to_datetime(hist["interval_start"])
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_trace(go.Scatter(x=hist["interval_start"], y=hist["traffic_bytes"],
                                     name="Traffic (bytes)", line=dict(color=BLUE)), secondary_y=False)
            fig.add_trace(go.Scatter(x=hist["interval_start"], y=hist["prb_util_pct"],
                                     name="PRB %", line=dict(color=AMBER, width=1)), secondary_y=True)
            if "window_start" in sus_cols and pd.notna(row.get("window_start")):
                fig.add_vrect(x0=row["window_start"], x1=row.get("window_end") or T_MAX,
                              fillcolor=RED, opacity=0.15, line_width=0, annotation_text="suspect window")
            fig.update_layout(title=f"{row['cell_id']} - traffic and PRB over time")
            fig.update_yaxes(title_text="Bytes / interval", secondary_y=False)
            fig.update_yaxes(title_text="PRB %", range=[0, 100], secondary_y=True)
            st.plotly_chart(style(fig, 380), width="stretch")

# --------------------------------------------------------------------------- #
# 4. Performance
# --------------------------------------------------------------------------- #
with tab_perf:
    if runs.empty:
        st.info("No pipeline run has been recorded.")
    else:
        last = runs.iloc[0]
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Input rows processed", f"{int(last['rows_input']):,}")
        p2.metric("Processing time", f"{last['duration_sec']:.2f} s")
        p3.metric("Rows / second", f"{rps:,.0f}")
        p4.metric("Workers", f"{int(last['workers'])}")
        st.caption(f"Latest run started {last['started_at']} (UTC).")

        extras = [c for c in runs.columns
                  if c not in {"run_id", "started_at", "rows_input", "duration_sec", "workers", "rows_per_sec"}]
        if extras:
            st.markdown("**Run details**")
            st.dataframe(runs[extras].head(1).T.rename(columns={0: "value"}), width="stretch")

        expected = int(cov["c"]) * q("SELECT COUNT(DISTINCT interval_start) AS n FROM kpi_clean").iloc[0, 0]
        st.markdown("**Output coverage**")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Clean readings stored", f"{int(cov['n']):,}")
        c2.metric("Cells", f"{int(cov['c']):,}")
        c3.metric("Cells × intervals present", f"{cov['n'] / expected:.2%}" if expected else "-")
        c4.metric("Database size", f"{os.path.getsize(db_path) / 1_048_576:,.1f} MB")
        if len(runs) > 1:
            with st.expander("Run history"):
                st.dataframe(runs, hide_index=True, width="stretch")