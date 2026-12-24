# FPL Analytics — Advanced MVP

A personal Streamlit dashboard using the public Fantasy Premier League API.

## Features
- Player database and filters
- Heuristic expected-points projection across a selectable gameweek horizon
- Rotation-risk proxy based on season minutes, starts and FPL availability
- Single-transfer replacement shortlist
- Captaincy ranking based on projected points
- Fixture difficulty planner using official FPL FDR
- Conditional chip-planning signals
- CSV exports, 15-minute cache and manual refresh

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

## Deploy
Commit `app.py` and `README.md` to the connected GitHub repository. Streamlit Community Cloud will redeploy automatically after the commit.

## Model caveats
All model outputs are heuristic decision-support estimates, not official FPL predictions or calibrated probabilities. Expected points use season PPG, xGI/90, position weights, availability, a minutes-based role proxy and official fixture difficulty. Rotation risk is a proxy, not a probability of being benched. Transfer recommendations are single-player shortlists and do not enforce squad formation, club quota, selling price, bank value or free-transfer rules. Chip signals are conditional and are not personalised to the user's squad. Recent player-history trends, injury-news scraping, full squad optimisation, price-change forecasts and live scoring are not implemented.

## Data
Public endpoints: `bootstrap-static/` and `fixtures/`. Data is cached for 15 minutes. No FPL credentials are required.
