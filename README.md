# PosterCut – Fixed Crop Version

Telegram bot that detects separate match cards and sends each card as an individual PNG.

## Output
- Exact output dimensions: **1536 × 666 px**
- Full card is fitted inside the canvas; no stretching and no content crop.
- Tiny white-row interruptions inside a card are merged.
- Incomplete bottom card is filtered using the median card height.

## Deploy
1. Upload/replace `bot.py`, `requirements.txt`, and `render.yaml` in your repository.
2. On Render, use build command `pip install -r requirements.txt`.
3. Use start command `python bot.py`.
4. Set `BOT_TOKEN` and `OWNER_ID` environment variables.
5. Deploy.

## Bot commands
- `/start`, `/help`
- `/id`
- `/auth USER_ID` (owner only)
- `/unauth USER_ID` (owner only)
- `/users` (owner only)

Authorized user IDs are stored in `auth_users.json`. On ephemeral hosting, this file may reset after redeployment.
