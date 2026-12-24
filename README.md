# FPL Analytics MVP

A personal, cloud-deployable Streamlit dashboard using the public Fantasy Premier League API.

## Features
- Full player database with search, position/club/price/availability filters
- Sorting by points, form, ownership, xG, xA, minutes, ICT
- Player comparison (up to 4 players)
- Fixture planner with gameweek range and club filters
- CSV export of filtered player results
- 15-minute cache and manual refresh

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

## Deploy to Streamlit Community Cloud
1. Create a private GitHub repository and upload `app.py` and `requirements.txt`.
2. Sign in to Streamlit Community Cloud and connect the repository.
3. Choose `app.py` as the main file and deploy.
4. The app fetches public FPL data at runtime; no FPL login or API key is required.

Do not commit private credentials. This MVP does not require any.

## Data and limitations
- Source: `https://fantasy.premierleague.com/api/bootstrap-static/` and `/fixtures/`.
- Refresh cache: 15 minutes, plus manual refresh.
- No live match scoring, historical price snapshots, expected-points model, rotation model, or personal squad import in this first iteration.
- The API is public but undocumented and may change. Error handling is included, but endpoint stability is not guaranteed.
- The timestamp shown is the fetch time, not the source's own last-updated timestamp.
