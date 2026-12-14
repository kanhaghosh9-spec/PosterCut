# Match Auto Crop Bot — Improved

Telegram bot that detects complete bright match cards in a screenshot and sends each card as a separate image.

## Output format
- Every poster is exactly **1536 × 666 px**.
- The complete detected card is fitted inside the output canvas without stretching or cutting off text/logos.
- Each detected match is sent as a separate Telegram photo.
- Supports screenshots sent as Telegram photos or image documents.

## Run locally
1. Install Python 3.10 or newer.
2. Install dependencies: `pip install -r requirements.txt`
3. Set `BOT_TOKEN` to your Telegram bot token.
4. Set `OWNER_ID` to your numeric Telegram user ID.
5. Run: `python bot.py`

## Deploy on Render
1. Upload these project files to your GitHub repository.
2. Create a Render Web Service connected to that repository.
3. Build command: `pip install -r requirements.txt`
4. Start command: `python bot.py`
5. Add environment variables:
   - `BOT_TOKEN`: your BotFather token
   - `OWNER_ID`: your numeric Telegram user ID

## Commands
- `/start` or `/help` — instructions
- `/id` — show your Telegram user ID
- `/auth USER_ID` — authorize a user (owner only)
- `/unauth USER_ID` — revoke access (owner only)
- `/users` — list authorized users (owner only)

Authorized user IDs are stored in `auth_users.json`. Render's free service uses an ephemeral filesystem, so this file can reset after redeploys or instance replacement. Re-authorize users if that happens.

## Detection note
Detection is tuned for screenshots with white match cards on a light-grey background. Different app themes or unusual card designs may need threshold tuning. Incomplete cards at the screen edges are intentionally ignored.
