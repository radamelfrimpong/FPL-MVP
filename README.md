# FPL Analytics Advanced v2

## What's new
- Chip names, playable windows (`start_event` / `stop_event`) and per-window use limits are read dynamically from the FPL `bootstrap-static/` API response.
- Users can manually mark each chip as `Available`, `Used`, or `Unavailable`.
- The selected status controls whether the chip planner displays a planning signal.
- Existing Advanced MVP modules and the Transfer Optimiser pandas fix are retained.

## Important limitation
The public FPL API provides season chip definitions/windows but does not provide the logged-in manager's personal remaining-chip state. The status editor is therefore a manual user override, not an account sync. It is held in the current Streamlit session and may need to be set again in a new session.

## Deploy
Replace the repository's `app.py` with this version and commit to `main`. `requirements.txt` is unchanged in substance. Streamlit Cloud redeploys after the commit.
