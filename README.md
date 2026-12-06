# Match Auto Crop Bot

A Telegram bot that detects bright match-card panels in a screenshot and sends each detected card as a separate image.

## Run locally
1. Install Python 3.10 or newer.
2. Run `pip install -r requirements.txt`
3. Set the environment variable `BOT_TOKEN` to your BotFather token.
4. Run `python bot.py`

## Deploy on Render (free web service)
1. Upload these files to a GitHub repository.
2. In Render, create **New + > Web Service** and connect the repository.
3. Set Build Command: `pip install -r requirements.txt`
4. Set Start Command: `python bot.py`
5. Add Environment Variable: `BOT_TOKEN` = your BotFather token.
6. Deploy.

The free Render service may sleep when inactive, so the bot may take time to wake up. Detection is tuned for screenshots where white cards sit on a light-grey background; other app designs may need threshold tuning.


## Private bot: owner and authorized users
Set `OWNER_ID` in Render to your numeric Telegram user ID (get it by messaging `/id` after temporarily setting yourself as owner, or use a Telegram ID bot). Only this owner and users approved with `/auth USER_ID` can use the bot.

Owner commands:
- `/id` — show your Telegram user ID
- `/auth USER_ID` — grant crop access
- `/unauth USER_ID` — revoke crop access
- `/users` — list authorized users

Authorized-user IDs are stored in `auth_users.json`. Render's free service has an ephemeral filesystem, so this list may reset when the service is redeployed or its instance is replaced. Keep a note of authorized IDs so you can add them again if needed.
