import streamlit as st
import pandas as pd
import requests
from datetime import datetime, timezone

st.set_page_config(page_title="FPL Analytics", page_icon="⚽", layout="wide")
API = "https://fantasy.premierleague.com/api"

@st.cache_data(ttl=900, show_spinner=False)
def get_json(path):
    r = requests.get(f"{API}/{path}", headers={"User-Agent": "Mozilla/5.0 FPL-Analytics-MVP"}, timeout=25)
    r.raise_for_status()
    return r.json()

@st.cache_data(ttl=900, show_spinner=False)
def load_data():
    boot = get_json("bootstrap-static/")
    fixtures = get_json("fixtures/")
    teams = {t["id"]: t["name"] for t in boot["teams"]}
    positions = {p["id"]: p["singular_name_short"] for p in boot["element_types"]}
    df = pd.DataFrame(boot["elements"])
    df["team_name"] = df["team"].map(teams)
    df["position"] = df["element_type"].map(positions)
    df["price"] = df["now_cost"] / 10
    df["selected_pct"] = pd.to_numeric(df["selected_by_percent"], errors="coerce")
    numeric = ["total_points","minutes","goals_scored","assists","clean_sheets","bonus",
               "bps","expected_goals","expected_assists","expected_goal_involvements",
               "influence","creativity","threat","ict_index","points_per_game","form"]
    for c in numeric:
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return boot, df, pd.DataFrame(fixtures), teams

def fmt_num(v, digits=1):
    try: return f"{float(v):.{digits}f}"
    except: return "—"

try:
    boot, players, fixtures, teams = load_data()
except Exception as e:
    st.error("Tidak dapat mengambil data FPL saat ini. Periksa koneksi atau coba refresh.")
    st.caption(f"Detail teknis: {e}")
    st.stop()

st.markdown("""
<style>
.stApp {background:#0b1220;color:#e8eef8}
[data-testid="stMetric"] {background:#131f33;padding:14px;border-radius:12px}
[data-testid="stSidebar"] {background:#101a2b}
div[data-testid="stDataFrame"] {border:1px solid #263751;border-radius:10px}
</style>
""", unsafe_allow_html=True)

st.title("⚽ FPL Analytics Dashboard")
st.caption("Personal FPL player database · Official FPL API · Cache refresh setiap 15 menit")
events = boot.get("events", [])
current = next((e for e in events if e.get("is_current")), None)
next_event = next((e for e in events if e.get("is_next")), None)
gw = current or next_event
c1,c2,c3,c4 = st.columns(4)
c1.metric("Players", f"{len(players):,}")
c2.metric("Teams", f"{players.team_name.nunique()}")
c3.metric("Gameweek", gw["name"] if gw else "—")
c4.metric("Last API update", datetime.now(timezone.utc).strftime("%H:%M UTC"))
st.caption("Data ditarik langsung dari API saat dashboard berjalan. Timestamp di atas menunjukkan waktu pengambilan, bukan waktu pembaruan sumber FPL.")
if st.button("↻ Refresh data sekarang"):
    st.cache_data.clear()
    st.rerun()

tabs = st.tabs(["Player Screener","Player Comparison","Fixture Planner","Data & Methodology"])

with tabs[0]:
    st.subheader("Player Screener")
    a,b,c,d = st.columns(4)
    positions = ["All"] + sorted(players.position.dropna().unique().tolist())
    pos = a.selectbox("Position", positions)
    clubs = ["All"] + sorted(players.team_name.dropna().unique().tolist())
    club = b.selectbox("Club", clubs)
    min_price,max_price = c.slider("Price range (£m)", 3.5, 20.0, (4.0, 15.0), 0.1)
    availability = d.selectbox("Availability", ["All","Available","Injured / unavailable","Doubtful"])
    q = st.text_input("Search player", placeholder="Player name…")
    sort_options = {
        "Total points":"total_points","Form":"form","Price":"price","Ownership":"selected_pct",
        "xG":"expected_goals","xA":"expected_assists","Minutes":"minutes",
        "Points per match":"points_per_game","ICT":"ict_index"
    }
    sort_label = st.selectbox("Sort by", list(sort_options.keys()), index=0)
    ascending = st.checkbox("Ascending order")
    x = players.copy()
    if pos != "All": x = x[x.position == pos]
    if club != "All": x = x[x.team_name == club]
    x = x[x.price.between(min_price,max_price)]
    if q: x = x[x.web_name.str.contains(q, case=False, na=False) | x.first_name.str.contains(q, case=False, na=False) | x.second_name.str.contains(q, case=False, na=False)]
    if availability == "Available": x = x[x.status == "a"]
    elif availability == "Injured / unavailable": x = x[x.status.isin(["i","s","u"])]
    elif availability == "Doubtful": x = x[x.status == "d"]
    x = x.sort_values(sort_options[sort_label], ascending=ascending, na_position="last")
    st.caption(f"{len(x)} players match your filters.")
    cols = ["web_name","team_name","position","price","total_points","points_per_game","form",
            "selected_pct","minutes","goals_scored","assists","clean_sheets","expected_goals",
            "expected_assists","expected_goal_involvements","bonus","status"]
    cols = [z for z in cols if z in x.columns]
    display = x[cols].rename(columns={
        "web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)",
        "total_points":"Pts","points_per_game":"Pts/Match","form":"Form","selected_pct":"Own %",
        "minutes":"Minutes","goals_scored":"Goals","assists":"Assists","clean_sheets":"CS",
        "expected_goals":"xG","expected_assists":"xA","expected_goal_involvements":"xGI",
        "bonus":"Bonus","status":"Status"})
    st.dataframe(display, use_container_width=True, hide_index=True)
    st.download_button("Download filtered players (CSV)", display.to_csv(index=False).encode("utf-8"), "fpl_players_filtered.csv", "text/csv")

with tabs[1]:
    st.subheader("Player Comparison")
    choices = players.sort_values("total_points",ascending=False).web_name.tolist()
    selected = st.multiselect("Select up to 4 players", choices, default=choices[:2], max_selections=4)
    comp = players[players.web_name.isin(selected)].copy()
    if not comp.empty:
        metrics = ["team_name","position","price","total_points","points_per_game","form","selected_pct","minutes","goals_scored","assists","expected_goals","expected_assists","bonus"]
        metrics = [m for m in metrics if m in comp]
        comp = comp[["web_name"]+metrics].set_index("web_name").T
        st.dataframe(comp, use_container_width=True)
    else: st.info("Select players to compare.")

with tabs[2]:
    st.subheader("Fixture Planner")
    f = fixtures.copy()
    team_names = {t["id"]:t["name"] for t in boot["teams"]}
    f["Home"] = f["team_h"].map(team_names)
    f["Away"] = f["team_a"].map(team_names)
    f["Kickoff"] = pd.to_datetime(f["kickoff_time"], utc=True, errors="coerce")
    f["GW"] = f["event"]
    team_filter = st.selectbox("Filter club", ["All"]+sorted(team_names.values()), key="fixture_team")
    gw_values = sorted([int(v) for v in f.event.dropna().unique()])
    if gw_values:
        lo,hi = st.select_slider("Gameweek range", options=gw_values, value=(gw_values[0],gw_values[min(7,len(gw_values)-1)]))
        f = f[f.event.between(lo,hi)]
    if team_filter != "All": f = f[(f.Home==team_filter)|(f.Away==team_filter)]
    out = f[["GW","Kickoff","Home","Away","team_h_difficulty","team_a_difficulty","finished","started"]].copy()
    out = out.rename(columns={"team_h_difficulty":"Home FDR","team_a_difficulty":"Away FDR","finished":"Finished","started":"Started"})
    out["Kickoff"] = out["Kickoff"].dt.strftime("%d %b %Y %H:%M UTC")
    st.dataframe(out.sort_values(["GW","Kickoff"]), use_container_width=True, hide_index=True)
    st.caption("FDR adalah rating fixture resmi FPL. Jadwal dapat berubah; periksa kembali sebelum deadline.")

with tabs[3]:
    st.subheader("Data provenance & methodology")
    st.markdown("""
**Primary source:** Official Fantasy Premier League public API.

- `bootstrap-static/`: player, team, position, price, ownership, season statistics and gameweek metadata.
- `fixtures/`: scheduled fixtures, home/away difficulty and match status.
- Player history and live event endpoints are planned for the next MVP iteration.

**Important limitations**
- This MVP displays actual API fields; it does not yet calculate expected points or rotation probabilities.
- xG/xA fields depend on availability in the current FPL API payload.
- Injury/news status is the status recorded by FPL and may lag press conferences.
- Data refresh uses a 15-minute application cache; live match scoring is not implemented in this first version.
- This is an independent analytics tool, not an official Premier League product.
""")
    st.write("API status:", "Loaded successfully")
    st.write("Season:", boot.get("game_settings",{}).get("season","Not supplied"))
    st.write("Last fetched (UTC):", datetime.now(timezone.utc).isoformat(timespec="seconds"))
