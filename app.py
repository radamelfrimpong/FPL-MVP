import streamlit as st
import pandas as pd
import requests
import numpy as np
from datetime import datetime, timezone

st.set_page_config(page_title="FPL Analytics", page_icon="⚽", layout="wide")
API = "https://fantasy.premierleague.com/api"
HEADERS = {"User-Agent": "Mozilla/5.0 FPL-Analytics"}

@st.cache_data(ttl=900, show_spinner=False)
def get_json(path):
    r = requests.get(f"{API}/{path}", headers=HEADERS, timeout=30)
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
    numeric = ["total_points","minutes","goals_scored","assists","clean_sheets","bonus","bps",
               "expected_goals","expected_assists","expected_goal_involvements","influence","creativity",
               "saves","threat","ict_index","points_per_game","form","starts","yellow_cards","red_cards"]
    for c in numeric:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    fx = pd.DataFrame(fixtures)
    done = fx[fx["finished"].fillna(False)]
    played = pd.concat([done["team_h"], done["team_a"]]).value_counts()
    df["team_games"] = df["team"].map(played).fillna(0)
    boot["_fetched"] = datetime.now(timezone.utc)
    return boot, df, fx, teams


@st.cache_data(ttl=900, show_spinner=False)
def load_manager(team_id, last_gw):
    """Public manager data: profile, chip history and last submitted squad."""
    entry = get_json(f"entry/{team_id}/")
    history = get_json(f"entry/{team_id}/history/")
    picks = get_json(f"entry/{team_id}/event/{last_gw}/picks/")
    if picks.get("active_chip") == "freehit" and last_gw > 1:
        picks = get_json(f"entry/{team_id}/event/{last_gw - 1}/picks/")
    return entry, history, picks


def current_and_next(events):
    current = next((e for e in events if e.get("is_current")), None)
    nxt = next((e for e in events if e.get("is_next")), None)
    return current, nxt


def upcoming_for_team(fixtures, team_id, horizon):
    f = fixtures[(fixtures["event"].notna()) & (~fixtures["finished"].fillna(False))].copy()
    f = f[f["event"].between(horizon[0], horizon[1])]
    f = f[(f["team_h"] == team_id) | (f["team_a"] == team_id)]
    return f.sort_values(["event", "kickoff_time"])


def fixture_factor(fdr, is_home):
    # Transparent heuristic multiplier; FDR 1 is easiest and 5 hardest.
    base = {1: 1.18, 2: 1.09, 3: 1.00, 4: 0.88, 5: 0.76}.get(int(fdr) if pd.notna(fdr) else 3, 1.0)
    return base * (1.04 if is_home else 0.96)


def start_probability(row):
    """Share of team matches started, lightly shrunk towards 50% for small samples."""
    games = float(row.get("team_games", 0) or 0)
    starts = float(row.get("starts", 0) or 0)
    return float(np.clip((starts + 1) / (games + 2), 0.02, 0.98))


def play_chance(row, is_next):
    chance = row.get("chance_of_playing_next_round")
    status = str(row.get("status", "a"))
    if chance is not None and not pd.isna(chance):
        value = float(chance) / 100
    else:
        value = {"a": 1.0, "d": 0.75}.get(status, 0.0)
    # The FPL "chance" only describes the next round; doubts usually ease later.
    if not is_next and status == "d":
        value = max(value, 0.75)
    return value


def rotation_risk(row):
    return float(np.clip(100 * (1 - start_probability(row) * play_chance(row, True)), 0, 100))


def player_projection(row, fixtures, horizon):
    fs = upcoming_for_team(fixtures, int(row["team"]), horizon)
    if fs.empty:
        return 0.0, 0, "No scheduled fixture"
    mins = float(row.get("minutes", 0) or 0)
    pos = row.get("position")
    per90 = 90 / max(mins, 270)  # floor stops tiny samples from exploding
    goal_pts = {"GKP": 10, "DEF": 6, "MID": 5, "FWD": 4}.get(pos, 4)
    cs_pts = {"GKP": 4, "DEF": 4, "MID": 1}.get(pos, 0)
    attack = (float(row.get("expected_goals", 0) or 0) * goal_pts
              + float(row.get("expected_assists", 0) or 0) * 3) * per90
    defence = min(float(row.get("clean_sheets", 0) or 0) * per90, 0.6) * cs_pts
    extras = float(row.get("bonus", 0) or 0) * per90
    if pos == "GKP":
        extras += float(row.get("saves", 0) or 0) * per90 / 3
    ppg = float(row.get("points_per_game", 0) or 0)
    # Blend the component estimate with actual scoring history.
    when_starting = 0.6 * (2 + attack + defence + extras) + 0.4 * ppg
    p_start = start_probability(row)
    total, details = 0.0, []
    for _, fx in fs.iterrows():
        home = int(fx["team_h"]) == int(row["team"])
        fdr = fx["team_h_difficulty"] if home else fx["team_a_difficulty"]
        avail = play_chance(row, int(fx["event"]) == next_gw)
        # Non-starters get a small cameo allowance.
        cameo = (1 - p_start) * (0.35 if mins > 0 else 0.0)
        total += (p_start * when_starting + cameo) * fixture_factor(fdr, home) * avail
        opp = teams.get(int(fx["team_a"] if home else fx["team_h"]), "?")
        details.append(f"GW{int(fx['event'])} {'H' if home else 'A'} {opp} ({int(fdr)})")
    return total, len(fs), "; ".join(details)

try:
    boot, players, fixtures, teams = load_data()
except Exception as e:
    st.error("Tidak dapat mengambil data FPL saat ini. Periksa koneksi atau coba refresh.")
    st.caption(f"Detail teknis: {e}")
    st.stop()

st.markdown("""
<style>
[data-testid="stMetric"] {background:#131f33;padding:14px;border-radius:12px}
div[data-testid="stDataFrame"] {border:1px solid #263751;border-radius:10px}
@media (max-width: 640px) {
  h1 {font-size:1.7rem !important}
  .st-key-summary [data-testid="stHorizontalBlock"] {flex-direction:row;flex-wrap:wrap;gap:.5rem}
  .st-key-summary [data-testid="stColumn"] {min-width:calc(50% - .5rem) !important;flex:1 1 calc(50% - .5rem) !important}
  [data-testid="stMetric"] {padding:8px 10px}
  [data-testid="stMetricValue"] {font-size:1.25rem}
}
</style>
""", unsafe_allow_html=True)

st.title("⚽ FPL Analytics Dashboard")
st.caption("Advanced personal FPL decision support · Official FPL API · 15-minute cache")
events = boot.get("events", [])
current, nxt = current_and_next(events)
active_event = current or nxt
gw_now = int(active_event["id"]) if active_event else 1
max_gw = max([int(e["id"]) for e in events] or [38])
next_gw = int(nxt["id"]) if nxt else min(gw_now + 1, max_gw)

c1,c2,c3,c4 = st.container(key="summary").columns(4)
c1.metric("Players", f"{len(players):,}")
c2.metric("Teams", f"{players.team_name.nunique()}")
c3.metric("Gameweek", active_event["name"] if active_event else "—")
c4.metric("Last API fetch", boot["_fetched"].strftime("%H:%M UTC"))
st.caption("Projection, rotation and strategy outputs are heuristic decision-support estimates, not official FPL predictions or guaranteed outcomes.")
st.caption("📱 On a phone, tap » (top left) for your Team ID and the GW snapshot.")
if st.button("↻ Refresh data now"):
    st.cache_data.clear(); st.rerun()

with st.sidebar:
    st.header("My team")
    saved_id = st.query_params.get("team", "")
    team_id = st.text_input("FPL Team ID", value=saved_id, help="The number in fantasy.premierleague.com/entry/<ID>/").strip()
    st.caption("Bookmark this page after entering it: your settings are kept in the URL.")
    if st.button("Reset my settings"):
        st.query_params.clear(); st.session_state.clear(); st.rerun()

manager, squad_ids, bank, used_history = None, [], None, []
if not team_id and "team" in st.query_params:
    del st.query_params["team"]
if team_id.isdigit():
    st.query_params["team"] = team_id
    last_gw = int(current["id"]) if current else 1
    try:
        manager, history, picks = load_manager(int(team_id), last_gw)
        squad_ids = [p["element"] for p in picks.get("picks", [])]
        bank = picks.get("entry_history", {}).get("bank", 0) / 10
        used_history = history.get("chips", [])
        st.sidebar.success(f"{manager.get('name', 'Team')} · bank £{bank:.1f}m")
    except Exception:
        st.sidebar.error("Could not load that Team ID. Check the number and try again.")
elif team_id:
    st.sidebar.error("Team ID must be a number.")

# Shared horizon selector used by all forward-looking models.
with st.expander("Model settings", expanded=False):
    default_hi = min(max_gw, max(next_gw, next_gw + 4))
    horizon = st.select_slider("Projection horizon (gameweeks)", options=list(range(1, max_gw + 1)), value=(next_gw, default_hi))
    st.caption("The model uses the next scheduled fixtures in this range. Blank gameweeks contribute zero fixture projections.")

# Precompute forward-looking metrics once per page run.
with st.spinner("Calculating projections and fixture metrics…"):
    proj_rows = []
    for _, r in players.iterrows():
        xp, nfx, fixture_text = player_projection(r, fixtures, horizon)
        proj_rows.append((xp, nfx, fixture_text, rotation_risk(r)))
    players["xpts_model"] = [x[0] for x in proj_rows]
    players["fixtures_model"] = [x[1] for x in proj_rows]
    players["fixture_summary"] = [x[2] for x in proj_rows]
    players["rotation_risk"] = [x[3] for x in proj_rows]

# Fixture difficulty score per team for the selected horizon.
team_fixture_rows = []
for tid, tname in teams.items():
    fs = upcoming_for_team(fixtures, tid, horizon)
    fdrs = []
    labels = []
    for _, fx in fs.iterrows():
        home = int(fx["team_h"]) == tid
        fdr = int(fx["team_h_difficulty"] if home else fx["team_a_difficulty"])
        opp = teams.get(int(fx["team_a"] if home else fx["team_h"]), "?")
        fdrs.append(fdr); labels.append(f"{'H' if home else 'A'} {opp} ({fdr})")
    team_fixture_rows.append({"Club":tname,"Fixtures":len(fs),"Avg FDR":round(float(np.mean(fdrs)),2) if fdrs else np.nan,"Fixture run":" · ".join(labels) if labels else "No fixture"})
fixture_summary = pd.DataFrame(team_fixture_rows).sort_values(["Avg FDR","Fixtures"], ascending=[True,False], na_position="last")

with st.sidebar:
    st.header(f"Snapshot GW{next_gw}")
    taken = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    snap = players[["id","web_name","team_name","position","price"]].copy()
    snap["xpts"] = [round(player_projection(r, fixtures, (next_gw, next_gw))[0], 2) for _, r in players.iterrows()]
    snap["rotation_risk"] = players["rotation_risk"].round(1)
    snap["in_my_squad"] = players["id"].isin(squad_ids)
    snap.insert(0, "gw", next_gw)
    snap["taken_at"] = taken
    st.download_button("Download snapshot (CSV)", snap.sort_values("xpts", ascending=False).to_csv(index=False).encode(), f"fpl_snapshot_gw{next_gw}.csv", "text/csv")
    st.caption("Save before the deadline, then compare with actual points.")

# Tabs
tabs = st.tabs(["Player Screener", "Expected Points", "Rotation Risk", "Transfer Optimiser", "Captaincy", "Fixture Difficulty", "Chip Strategy", "Data & Methodology"])

with tabs[0]:
    st.subheader("Player Screener")
    a,b,c,d = st.columns(4)
    positions = ["All"] + sorted(players.position.dropna().unique().tolist())
    pos = a.selectbox("Position", positions)
    clubs = ["All"] + sorted(players.team_name.dropna().unique().tolist())
    club = b.selectbox("Club", clubs)
    min_price,max_price = c.slider("Price range (£m)", 3.0, float(max(20.0, players.price.max())), (3.0, float(max(20.0, players.price.max()))), 0.1)
    availability = d.selectbox("Availability", ["All","Available","Injured / unavailable","Doubtful"])
    q = st.text_input("Search player", placeholder="Player name…")
    sort_options = {"Total points":"total_points","Model xPts":"xpts_model","Rotation risk":"rotation_risk","Form":"form","Price":"price","Ownership":"selected_pct","xG":"expected_goals","xA":"expected_assists","Minutes":"minutes","Points per match":"points_per_game","ICT":"ict_index"}
    sort_label = st.selectbox("Sort by", list(sort_options.keys()), index=0)
    ascending = st.checkbox("Ascending order")
    x = players.copy()
    if pos != "All": x = x[x.position == pos]
    if club != "All": x = x[x.team_name == club]
    x = x[x.price.between(min_price,max_price)]
    if q: x = x[x.web_name.str.contains(q, case=False, na=False, regex=False) | x.first_name.str.contains(q, case=False, na=False, regex=False) | x.second_name.str.contains(q, case=False, na=False, regex=False)]
    if availability == "Available": x = x[x.status == "a"]
    elif availability == "Injured / unavailable": x = x[x.status.isin(["i","s","u"])]
    elif availability == "Doubtful": x = x[x.status == "d"]
    x = x.sort_values(sort_options[sort_label], ascending=ascending, na_position="last")
    st.caption(f"{len(x)} players match your filters.")
    cols = ["web_name","team_name","position","price","total_points","xpts_model","rotation_risk","points_per_game","form","selected_pct","minutes","goals_scored","assists","expected_goals","expected_assists","bonus","status"]
    display = x[[z for z in cols if z in x.columns]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","total_points":"Pts","xpts_model":"Model xPts","rotation_risk":"Rotation risk %","points_per_game":"Pts/Match","form":"Form","selected_pct":"Own %","minutes":"Minutes","goals_scored":"Goals","assists":"Assists","expected_goals":"xG","expected_assists":"xA","bonus":"Bonus","status":"Status"})
    st.dataframe(display, width="stretch", hide_index=True)
    st.download_button("Download filtered players (CSV)", display.to_csv(index=False).encode("utf-8"), "fpl_players_filtered.csv", "text/csv")

with tabs[1]:
    st.subheader("Expected Points Model")
    st.info("Model xPts over the selected horizon. See Data & Methodology for the formula.")
    topn = st.slider("Players to display", 10, 50, 25, key="xp_topn")
    p = players[(players["fixtures_model"] > 0) & (players["status"].isin(["a","d"]))].sort_values("xpts_model", ascending=False).head(topn)
    out = p[["web_name","team_name","position","price","xpts_model","fixtures_model","rotation_risk","fixture_summary"]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","xpts_model":"Model xPts","fixtures_model":"Fixtures","rotation_risk":"Rotation risk %","fixture_summary":"Fixture details"})
    st.dataframe(out, width="stretch", hide_index=True)
    st.download_button("Export xPts shortlist", out.to_csv(index=False).encode(), "fpl_expected_points.csv", "text/csv")

with tabs[2]:
    st.subheader("Rotation Risk Monitor")
    st.caption("Risk score is a proxy derived from season minutes, starts, availability and FPL status. It is not a predicted probability of being benched.")
    r1,r2 = st.columns(2)
    risk_filter = r1.selectbox("Risk band", ["All","High (≥60)","Medium (35–59)","Low (<35)"])
    pos_filter = r2.selectbox("Position", ["All"]+sorted(players.position.dropna().unique().tolist()), key="risk_pos")
    rr = players.copy()
    if risk_filter == "High (≥60)": rr = rr[rr.rotation_risk >= 60]
    elif risk_filter == "Medium (35–59)": rr = rr[rr.rotation_risk.between(35,59.999)]
    elif risk_filter == "Low (<35)": rr = rr[rr.rotation_risk < 35]
    if pos_filter != "All": rr = rr[rr.position == pos_filter]
    rr = rr.sort_values("rotation_risk", ascending=False)
    rout = rr[["web_name","team_name","position","price","rotation_risk","minutes","starts","chance_of_playing_next_round","status","points_per_game"]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","rotation_risk":"Risk score %","minutes":"Minutes","starts":"Starts","chance_of_playing_next_round":"Chance to play %","status":"FPL status","points_per_game":"Pts/Match"})
    status_labels = {
        "a": "Available", "d": "Doubtful", "i": "Injured",
        "s": "Suspended", "u": "Unavailable", "n": "Not available"
    }
    rout["FPL status"] = rout["FPL status"].map(status_labels).fillna("Unknown")
    rout["Chance to play %"] = rout["Chance to play %"].apply(
        lambda value: "Not stated" if pd.isna(value) else f"{float(value):.0f}%"
    )
    st.dataframe(rout, width="stretch", hide_index=True)

with tabs[3]:
    st.subheader("Transfer Optimiser — single-transfer shortlist")
    st.warning("One-player shortlist. With a Team ID it uses your squad, bank and the 3-per-club limit. Your true selling price is private, so check the budget.")
    t1,t2,t3 = st.columns(3)
    pool = players[players.id.isin(squad_ids)] if squad_ids else players
    names = {r.id: f"{r.web_name} ({r.team_name}, £{r.price:.1f}m)" for r in pool.itertuples()}
    out_id = t1.selectbox("Player to sell", list(names), format_func=names.get)
    horizon_gws = max(1, horizon[1]-horizon[0]+1)
    sold = players[players.id == out_id].iloc[0]
    default_budget = float(np.clip(sold.price + (bank or 0), 0, 20))
    budget = t2.number_input("Available budget after sale (£m)", 0.0, 20.0, round(default_budget, 1), 0.1, key=f"budget_{out_id}")
    pos_lock = t3.checkbox("Keep same position", value=True)
    candidates = players[(players.price <= budget) & (players.id != out_id) & (~players.id.isin(squad_ids)) & (players.status.isin(["a","d"]))].copy()
    if pos_lock: candidates = candidates[candidates.element_type == sold.element_type]
    if squad_ids:
        counts = players[players.id.isin(squad_ids) & (players.id != out_id)].team.value_counts()
        candidates = candidates[~candidates.team.isin(counts[counts >= 3].index)]
    # Divide element-wise: candidates["fixtures_model"] is a pandas Series.
    # Using Python max() on a Series raises an ambiguous-truth ValueError.
    candidates["xPts per GW"] = candidates["xpts_model"] / candidates["fixtures_model"].clip(lower=1)
    sold_xp, sold_n, _ = player_projection(sold, fixtures, horizon)
    candidates["Net xPts gain"] = candidates["xpts_model"] - sold_xp
    candidates = candidates.sort_values("Net xPts gain", ascending=False).head(20)
    st.caption(f"Replacement horizon: GW{horizon[0]}–GW{horizon[1]}. Selected outgoing player model xPts: {sold_xp:.2f}.")
    tout = candidates[["web_name","team_name","position","price","xpts_model","xPts per GW","rotation_risk","Net xPts gain","selected_pct"]].rename(columns={"web_name":"Buy candidate","team_name":"Club","position":"Pos","price":"Price (£m)","xpts_model":"Model xPts (horizon)","rotation_risk":"Rotation risk %","selected_pct":"Ownership %"})
    st.dataframe(tout, width="stretch", hide_index=True)
    st.caption("Use the shortlist as a starting point. Consider free transfers, hits, team structure, price changes and confirmed team news before committing.")

with tabs[4]:
    st.subheader("Captaincy Model")
    st.caption(f"Ranks projections for GW{next_gw} only." + (" Limited to your squad." if squad_ids else ""))
    cap = players[players["status"].isin(["a","d"])].copy()
    if squad_ids: cap = cap[cap.id.isin(squad_ids)]
    res = [player_projection(r, fixtures, (next_gw, next_gw)) for _, r in cap.iterrows()]
    cap["xpts_model"] = [r[0] for r in res]
    cap["fixture_summary"] = [r[2] for r in res]
    cap["Captain xPts"] = cap["xpts_model"] * 2
    cap = cap.sort_values("xpts_model", ascending=False).head(20)
    cout = cap[["web_name","team_name","position","price","xpts_model","Captain xPts","rotation_risk","fixture_summary"]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","xpts_model":"Model xPts","rotation_risk":"Rotation risk %","fixture_summary":"Fixtures"})
    st.dataframe(cout, width="stretch", hide_index=True)
    st.caption("Captain xPts is simply twice the model projection. Vice-captain choice should account for start probability and kickoff timing.")

with tabs[5]:
    st.subheader("Fixture Difficulty Planner")
    st.caption("Official FPL fixture difficulty ratings (FDR); lower average FDR indicates an easier run. This is not an opponent-adjusted player projection.")
    st.dataframe(fixture_summary, width="stretch", hide_index=True)
    st.download_button("Export fixture difficulty", fixture_summary.to_csv(index=False).encode(), "fpl_fixture_difficulty.csv", "text/csv")

with tabs[6]:
    st.subheader("Chip Strategy Planner")
    st.write(
        "Chip rules and playable gameweek windows are read dynamically from the current FPL API. "
        "Because the public API does not expose your personal remaining-chip state, set each chip's "
        "availability below."
    )

    chip_labels = {
        "wildcard": "Wildcard",
        "freehit": "Free Hit",
        "bboost": "Bench Boost",
        "3xc": "Triple Captain",
    }
    api_chips = boot.get("chips", [])
    chip_rows = []
    for api_chip in api_chips:
        raw_name = str(api_chip.get("name", "")).lower()
        label = chip_labels.get(raw_name, raw_name.replace("_", " ").title())
        start_event = api_chip.get("start_event")
        stop_event = api_chip.get("stop_event")
        number = api_chip.get("number", 1)
        existing = next((r for r in chip_rows if r["Chip"] == label), None)
        if existing is None:
            chip_rows.append({
                "Chip": label,
                "API windows": [],
                "Uses per window": [],
            })
            existing = chip_rows[-1]
        if start_event is not None and stop_event is not None:
            existing["API windows"].append(f"GW{int(start_event)}–GW{int(stop_event)}")
        existing["Uses per window"].append(str(number))

    if not chip_rows:
        st.warning("The current FPL API response does not contain chip metadata. Chip rules cannot be verified right now.")
    else:
        for row in chip_rows:
            row["API windows"] = ", ".join(row["API windows"]) or "Not supplied by API"
            row["Uses per window"] = ", ".join(row["Uses per window"]) or "Not supplied"

        api_chip_names = [r["Chip"] for r in chip_rows]
        raw_by_label = {chip_labels.get(str(c.get("name")).lower(), str(c.get("name")).replace("_", " ").title()): str(c.get("name")) for c in api_chips}

        def window_for(raw):
            return next((c for c in api_chips if c.get("name") == raw and c.get("start_event", 1) <= next_gw <= c.get("stop_event", 38)), None)

        saved_used = st.query_params.get_all("used")
        status = {}
        for label in api_chip_names:
            raw = raw_by_label[label]
            window = window_for(raw)
            if window is None:
                status[label] = "Unavailable"
            elif manager:
                n = sum(1 for u in used_history if u["name"] == raw and window["start_event"] <= u["event"] <= window["stop_event"])
                status[label] = "Used" if n >= window.get("number", 1) else "Available"
            else:
                key = f"{raw}-{window['start_event']}"
                ticked = st.checkbox(f"I have used {label} in the current window", value=key in saved_used, key=key)
                status[label] = "Used" if ticked else "Available"
        if not manager:
            keys = [f"{raw_by_label[l]}-{window_for(raw_by_label[l])['start_event']}" for l in api_chip_names if status[l] == "Used"]
            if keys != saved_used:
                st.query_params["used"] = keys
        else:
            st.caption("Status read from your public FPL chip history. A chip activated for an upcoming deadline shows only after that deadline.")
        st.dataframe(pd.DataFrame([{"Chip": r["Chip"], f"Status (GW{next_gw})": status[r["Chip"]], "API windows": r["API windows"]} for r in chip_rows]), width="stretch", hide_index=True)
        selected_chip = st.selectbox("Chip to assess", api_chip_names)
        selected_status = status[selected_chip]
        selected_windows = next(r["API windows"] for r in chip_rows if r["Chip"] == selected_chip)
        st.caption(f"Next gameweek: GW{next_gw} · API window(s) for {selected_chip}: {selected_windows}")
        if squad_ids:
            mine = players[players.id.isin(squad_ids)]
            vals = [player_projection(r, fixtures, (next_gw, next_gw))[0] for _, r in mine.iterrows()]
            bench = sum(sorted(vals)[:4])
            m1, m2 = st.columns(2)
            m1.metric("Lowest 4 squad projections (Bench Boost proxy)", f"{bench:.1f}")
            m2.metric("Best squad projection (Triple Captain extra)", f"{max(vals, default=0):.1f}")
        if selected_status != "Available":
            st.info(f"{selected_chip} is **{selected_status.lower()}**. The planner will not generate a usage signal.")
        else:
            event_fixtures = fixtures[
                (fixtures.event.notna())
                & (fixtures.event.between(horizon[0], horizon[1]))
                & (~fixtures.finished.fillna(False))
            ]
            gw_counts = event_fixtures.groupby("event").size().rename("Scheduled matches").reset_index()
            gw_counts["GW"] = gw_counts["event"].astype(int)
            team_games = []
            for _, ev in gw_counts.iterrows():
                gwfx = event_fixtures[event_fixtures.event == ev["event"]]
                team_counts = pd.concat([gwfx.team_h, gwfx.team_a]).value_counts()
                team_games.append({
                    "GW": int(ev["GW"]),
                    "Matches": int(ev["Scheduled matches"]),
                    "Teams with 2+ fixtures": int((team_counts >= 2).sum()),
                    "Teams with no fixture": int(max(0, 20 - team_counts.gt(0).sum())),
                })
            chip_df = pd.DataFrame(team_games)
            st.dataframe(chip_df, width="stretch", hide_index=True)
            doubles = int(chip_df["Teams with 2+ fixtures"].max()) if not chip_df.empty else 0
            blanks = int(chip_df["Teams with no fixture"].max()) if not chip_df.empty else 0

            if selected_chip == "Triple Captain":
                st.write("**Planning signal:** Prioritise a confirmed double gameweek, strong single-GW xPts and reliable expected minutes.")
                st.metric("Maximum teams with 2+ fixtures in horizon", doubles)
            elif selected_chip == "Bench Boost":
                st.write("**Planning signal:** Prefer a gameweek when all 15 squad players have fixtures and reliable expected minutes. Enter your Team ID to see squad-specific numbers.")
                st.metric("Maximum teams without a fixture in any GW", blanks)
            elif selected_chip == "Free Hit":
                st.write("**Planning signal:** Assess blank-gameweek coverage and the value of a one-week squad restructure.")
                st.metric("Maximum teams without a fixture in any GW", blanks)
            elif selected_chip == "Wildcard":
                st.write("**Planning signal:** Assess long-term squad structure, fixture swings and the number of transfers required. This planner does not yet calculate a full wildcard-versus-save value.")
            st.caption("The public FPL API supplies chip names, usage windows and rules metadata, but not whether you personally have used a chip.")

with tabs[7]:
    st.subheader("Data provenance & model methodology")
    st.markdown("""
**Primary source:** Official Fantasy Premier League public API.

- `bootstrap-static/`: player, team, position, price, ownership, season statistics, availability and gameweek metadata.
- `fixtures/`: scheduled fixtures, home/away FDR and match status.
- Refresh cache: 15 minutes, with manual refresh.

**Model definitions**
- **Expected points:** start probability x (60% FPL scoring components from xG, xA, clean sheets, bonus and saves + 40% points-per-match), adjusted for fixture difficulty and availability. Not yet back-tested.
- **Rotation risk:** 100 minus (share of team matches started x availability). A proxy, not a calibrated probability.
- **Transfer optimiser:** ranks affordable single-player replacements against the selected outgoing player's projected points over the same horizon. It does not optimise a complete squad.
- **Captaincy:** next gameweek projection, doubled.
- **Fixture difficulty:** aggregates official FPL FDR across the selected horizon.
- **Chip strategy:** windows come from the API. Used chips come from your public history (with a Team ID) or your own ticks saved in the URL.

**Limitations**
- No player-level recent-history endpoint is queried for every player; recent starts and substitution trends are not yet incorporated.
- No injury-news scraping, press-conference analysis, price-change model, full squad optimiser or live scoring.
- Outputs are estimates, not official FPL predictions. Check team news and deadlines before decisions.
- This is an independent analytics tool, not an official Premier League product.
""")
    st.write("API status: Loaded successfully")
    st.write("Season:", boot.get("game_settings",{}).get("season","Not supplied"))
    st.write("Last fetched (UTC):", boot["_fetched"].isoformat(timespec="seconds"))
