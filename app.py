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
               "threat","ict_index","points_per_game","form","starts","yellow_cards","red_cards"]
    for c in numeric:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return boot, df, pd.DataFrame(fixtures), teams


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


def rotation_risk(row):
    mins = float(row.get("minutes", 0) or 0)
    ppg = float(row.get("points_per_game", 0) or 0)
    chance = row.get("chance_of_playing_next_round")
    status = str(row.get("status", "a"))
    # Season minutes are a proxy for manager trust, not a direct start probability.
    mins_score = min(mins / 1500, 1.0)
    risk = 62 - mins_score * 42
    if chance is not None and not pd.isna(chance):
        risk += (100 - float(chance)) * 0.75
    if status in ["i", "s", "u"]: risk += 35
    elif status == "d": risk += 18
    if mins < 450: risk += 12
    if ppg == 0 and mins > 0: risk += 4
    return float(np.clip(risk, 3, 97))


def player_projection(row, fixtures, horizon):
    fs = upcoming_for_team(fixtures, int(row["team"]), horizon)
    if fs.empty:
        return 0.0, 0, "No scheduled fixture"
    mins = max(float(row.get("minutes", 0) or 0), 1)
    xgi = float(row.get("expected_goal_involvements", 0) or 0)
    xgi90 = xgi / mins * 90
    ppg = float(row.get("points_per_game", 0) or 0)
    # Baseline appearance/role value plus attacking contribution proxy.
    role = min(float(row.get("minutes", 0) or 0) / max(1, float(row.get("starts", 0) or 0) * 90), 1.0) if float(row.get("starts", 0) or 0) > 0 else 0.55
    role = float(np.clip(role, 0.25, 1.0))
    chance = row.get("chance_of_playing_next_round")
    availability = (float(chance) / 100) if chance is not None and not pd.isna(chance) else (0.45 if row.get("status") in ["i", "s", "u"] else 0.82 if row.get("status") == "d" else 1.0)
    rotation = max(0.25, 1 - rotation_risk(row) / 125)
    position = row.get("position")
    attacking_weight = {"GKP": 2.0, "DEF": 3.0, "MID": 3.4, "FWD": 3.5}.get(position, 3.2)
    per_fixture_base = max(1.0, ppg * 0.72) * role
    per_fixture_attack = xgi90 * attacking_weight * 0.42
    total = 0.0
    details = []
    for _, fx in fs.iterrows():
        home = int(fx["team_h"]) == int(row["team"])
        fdr = fx["team_h_difficulty"] if home else fx["team_a_difficulty"]
        factor = fixture_factor(fdr, home)
        total += (per_fixture_base + per_fixture_attack) * factor * availability * rotation
        opp_id = int(fx["team_a"] if home else fx["team_h"])
        details.append(f"{'H' if home else 'A'} vs {opp_id} (FDR {int(fdr)})")
    return total, len(fs), "; ".join(details)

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
st.caption("Advanced personal FPL decision support · Official FPL API · 15-minute cache")
events = boot.get("events", [])
current, nxt = current_and_next(events)
active_event = current or nxt
gw_now = int(active_event["id"]) if active_event else 1
max_gw = max([int(e["id"]) for e in events] or [38])
next_gw = int(nxt["id"]) if nxt else min(gw_now + 1, max_gw)

c1,c2,c3,c4 = st.columns(4)
c1.metric("Players", f"{len(players):,}")
c2.metric("Teams", f"{players.team_name.nunique()}")
c3.metric("Gameweek", active_event["name"] if active_event else "—")
c4.metric("Last API fetch", datetime.now(timezone.utc).strftime("%H:%M UTC"))
st.caption("Projection, rotation and strategy outputs are heuristic decision-support estimates, not official FPL predictions or guaranteed outcomes.")
if st.button("↻ Refresh data now"):
    st.cache_data.clear(); st.rerun()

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

# Tabs
tabs = st.tabs(["Player Screener", "Expected Points", "Rotation Risk", "Transfer Optimiser", "Captaincy", "Fixture Difficulty", "Chip Strategy", "Data & Methodology"])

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
    sort_options = {"Total points":"total_points","Model xPts":"xpts_model","Rotation risk":"rotation_risk","Form":"form","Price":"price","Ownership":"selected_pct","xG":"expected_goals","xA":"expected_assists","Minutes":"minutes","Points per match":"points_per_game","ICT":"ict_index"}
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
    cols = ["web_name","team_name","position","price","total_points","xpts_model","rotation_risk","points_per_game","form","selected_pct","minutes","goals_scored","assists","expected_goals","expected_assists","bonus","status"]
    display = x[[z for z in cols if z in x.columns]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","total_points":"Pts","xpts_model":"Model xPts","rotation_risk":"Rotation risk %","points_per_game":"Pts/Match","form":"Form","selected_pct":"Own %","minutes":"Minutes","goals_scored":"Goals","assists":"Assists","expected_goals":"xG","expected_assists":"xA","bonus":"Bonus","status":"Status"})
    st.dataframe(display, use_container_width=True, hide_index=True)
    st.download_button("Download filtered players (CSV)", display.to_csv(index=False).encode("utf-8"), "fpl_players_filtered.csv", "text/csv")

with tabs[1]:
    st.subheader("Expected Points Model")
    st.info("Model xPts estimates points over the selected horizon using season points-per-match, xGI per 90, minutes-based role proxy, FPL availability status, rotation-risk proxy and official fixture difficulty.")
    topn = st.slider("Players to display", 10, 50, 25, key="xp_topn")
    p = players[(players["fixtures_model"] > 0) & (players["status"].isin(["a","d"]))].sort_values("xpts_model", ascending=False).head(topn)
    out = p[["web_name","team_name","position","price","xpts_model","fixtures_model","rotation_risk","fixture_summary"]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","xpts_model":"Model xPts","fixtures_model":"Fixtures","rotation_risk":"Rotation risk %","fixture_summary":"Fixture details"})
    st.dataframe(out, use_container_width=True, hide_index=True)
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
    st.dataframe(rout, use_container_width=True, hide_index=True)

with tabs[3]:
    st.subheader("Transfer Optimiser — single-transfer shortlist")
    st.warning("This is a one-player replacement shortlist, not a full 15-player squad optimiser. It does not yet enforce formation, club quota, bank value or selling-price rules.")
    t1,t2,t3 = st.columns(3)
    out_name = t1.selectbox("Player to sell", players.sort_values("total_points").web_name.tolist(), index=0)
    horizon_gws = max(1, horizon[1]-horizon[0]+1)
    budget = t2.number_input("Available budget after sale (£m)", min_value=0.0, max_value=20.0, value=6.0, step=0.1)
    pos_lock = t3.checkbox("Keep same position", value=True)
    sold = players[players.web_name == out_name].iloc[0]
    candidates = players[(players.price <= budget) & (players.web_name != out_name) & (players.status.isin(["a","d"]))].copy()
    if pos_lock: candidates = candidates[candidates.element_type == sold.element_type]
    # Divide element-wise: candidates["fixtures_model"] is a pandas Series.
    # Using Python max() on a Series raises an ambiguous-truth ValueError.
    candidates["xPts per GW"] = candidates["xpts_model"] / candidates["fixtures_model"].clip(lower=1)
    sold_xp, sold_n, _ = player_projection(sold, fixtures, horizon)
    candidates["Net xPts gain"] = candidates["xpts_model"] - sold_xp
    candidates = candidates.sort_values("Net xPts gain", ascending=False).head(20)
    st.caption(f"Replacement horizon: GW{horizon[0]}–GW{horizon[1]}. Selected outgoing player model xPts: {sold_xp:.2f}.")
    tout = candidates[["web_name","team_name","position","price","xpts_model","xPts per GW","rotation_risk","Net xPts gain","selected_pct"]].rename(columns={"web_name":"Buy candidate","team_name":"Club","position":"Pos","price":"Price (£m)","xpts_model":"Model xPts (horizon)","rotation_risk":"Rotation risk %","selected_pct":"Ownership %"})
    st.dataframe(tout, use_container_width=True, hide_index=True)
    st.caption("Use the shortlist as a starting point. Consider free transfers, hits, team structure, price changes and confirmed team news before committing.")

with tabs[4]:
    st.subheader("Captaincy Model")
    cap = players[(players["fixtures_model"] > 0) & (players["status"].isin(["a","d"]))].copy()
    cap["Captain xPts"] = cap["xpts_model"] * 2
    cap = cap.sort_values("xpts_model", ascending=False).head(20)
    cout = cap[["web_name","team_name","position","price","xpts_model","Captain xPts","rotation_risk","fixture_summary"]].rename(columns={"web_name":"Player","team_name":"Club","position":"Pos","price":"Price (£m)","xpts_model":"Model xPts","rotation_risk":"Rotation risk %","fixture_summary":"Fixtures"})
    st.dataframe(cout, use_container_width=True, hide_index=True)
    st.caption("Captain xPts is simply twice the model projection. Vice-captain choice should account for start probability and kickoff timing.")

with tabs[5]:
    st.subheader("Fixture Difficulty Planner")
    st.caption("Official FPL fixture difficulty ratings (FDR); lower average FDR indicates an easier run. This is not an opponent-adjusted player projection.")
    st.dataframe(fixture_summary, use_container_width=True, hide_index=True)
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

        chip_state_key = "fpl_chip_availability_v2"
        api_chip_names = [r["Chip"] for r in chip_rows]
        if chip_state_key not in st.session_state:
            st.session_state[chip_state_key] = pd.DataFrame([
                {"Chip": r["Chip"], "Availability": "Available", "API windows": r["API windows"]}
                for r in chip_rows
            ])
        else:
            saved = st.session_state[chip_state_key].copy()
            saved_map = saved.set_index("Chip").to_dict("index") if not saved.empty else {}
            merged = []
            for r in chip_rows:
                prior = saved_map.get(r["Chip"], {})
                merged.append({
                    "Chip": r["Chip"],
                    "Availability": prior.get("Availability", "Available"),
                    "API windows": r["API windows"],
                })
            st.session_state[chip_state_key] = pd.DataFrame(merged)

        st.markdown("**Set your personal chip status**")
        st.caption("Choose Available, Used, or Unavailable for each chip. These settings are manual and are not synchronised with your FPL account.")
        edited_chips = st.data_editor(
            st.session_state[chip_state_key],
            hide_index=True,
            use_container_width=True,
            disabled=["Chip", "API windows"],
            column_config={
                "Chip": st.column_config.TextColumn("Chip"),
                "Availability": st.column_config.SelectboxColumn(
                    "Availability",
                    options=["Available", "Used", "Unavailable"],
                    required=True,
                ),
                "API windows": st.column_config.TextColumn("API gameweek window(s)"),
            },
            key="chip_availability_editor_v2",
        )
        st.session_state[chip_state_key] = edited_chips.copy()

        selected_chip = st.selectbox("Chip to assess", api_chip_names)
        selected_status = edited_chips.loc[
            edited_chips["Chip"] == selected_chip, "Availability"
        ].iloc[0]
        selected_windows = next(r["API windows"] for r in chip_rows if r["Chip"] == selected_chip)

        st.caption(f"Current gameweek: GW{gw_now} · API window(s) for {selected_chip}: {selected_windows}")
        if selected_status != "Available":
            st.info(f"{selected_chip} is marked **{selected_status.lower()}** by you. The planner will not generate a usage signal.")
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
            st.dataframe(chip_df, use_container_width=True, hide_index=True)
            doubles = int(chip_df["Teams with 2+ fixtures"].max()) if not chip_df.empty else 0
            blanks = int(chip_df["Teams with no fixture"].max()) if not chip_df.empty else 0

            if selected_chip == "Triple Captain":
                st.write("**Planning signal:** Prioritise a confirmed double gameweek, strong single-GW xPts and reliable expected minutes.")
                st.metric("Maximum teams with 2+ fixtures in horizon", doubles)
            elif selected_chip == "Bench Boost":
                st.write("**Planning signal:** Prefer a gameweek when all 15 squad players have fixtures and reliable expected minutes. Squad-specific bench points are not available until you enter/import your squad.")
                st.metric("Maximum teams without a fixture in any GW", blanks)
            elif selected_chip == "Free Hit":
                st.write("**Planning signal:** Assess blank-gameweek coverage and the value of a one-week squad restructure.")
                st.metric("Maximum teams without a fixture in any GW", blanks)
            elif selected_chip == "Wildcard":
                st.write("**Planning signal:** Assess long-term squad structure, fixture swings and the number of transfers required. This planner does not yet calculate a full wildcard-versus-save value.")
            st.caption("The public FPL API supplies chip names, usage windows and rules metadata, but not whether you personally have used a chip. Your manual status selection controls this planner.")

with tabs[7]:
    st.subheader("Data provenance & model methodology")
    st.markdown("""
**Primary source:** Official Fantasy Premier League public API.

- `bootstrap-static/`: player, team, position, price, ownership, season statistics, availability and gameweek metadata.
- `fixtures/`: scheduled fixtures, home/away FDR and match status.
- Refresh cache: 15 minutes, with manual refresh.

**Model definitions**
- **Expected points:** heuristic projection using points-per-match, xGI per 90, position weights, minutes-based role proxy, FPL availability, rotation proxy and fixture-difficulty multiplier.
- **Rotation risk:** heuristic risk score based on season minutes, starts, availability and FPL status. It is not a calibrated probability of benching.
- **Transfer optimiser:** ranks affordable single-player replacements against the selected outgoing player's projected points over the same horizon. It does not optimise a complete squad.
- **Captaincy:** doubles the model xPts for captain scoring; it does not model captaincy-specific variance.
- **Fixture difficulty:** aggregates official FPL FDR across the selected horizon.
- **Chip strategy:** chip names, usage windows and per-window limits are read dynamically from `bootstrap-static/`; personal chip availability is manually set by the user because the public API does not expose the manager's remaining-chip state. Planning signals use scheduled fixture counts and are not yet squad-specific.

**Limitations**
- No player-level recent-history endpoint is queried for every player; recent starts and substitution trends are not yet incorporated.
- No injury-news scraping, press-conference analysis, price-change model, full squad optimiser or live scoring.
- Outputs are estimates, not official FPL predictions. Check team news and deadlines before decisions.
- This is an independent analytics tool, not an official Premier League product.
""")
    st.write("API status: Loaded successfully")
    st.write("Season:", boot.get("game_settings",{}).get("season","Not supplied"))
    st.write("Last fetched (UTC):", datetime.now(timezone.utc).isoformat(timespec="seconds"))
