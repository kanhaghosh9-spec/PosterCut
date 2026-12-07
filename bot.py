import os
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2
import numpy as np
import telebot
from PIL import Image

TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
TARGET_CHANNEL = "@spideypreditction"
AUTH_FILE = "auth_users.json"

if not TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is missing")

bot = telebot.TeleBot(TOKEN, threaded=True)


def load_authorized_users():
    try:
        with open(AUTH_FILE, "r", encoding="utf-8") as f:
            return set(int(user_id) for user_id in json.load(f))
    except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError):
        return set()

authorized_users = load_authorized_users()

def save_authorized_users():
    with open(AUTH_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(authorized_users), f)

def is_owner(user_id):
    return OWNER_ID != 0 and user_id == OWNER_ID

def is_allowed(user_id):
    return is_owner(user_id) or user_id in authorized_users

def access_denied(message):
    bot.reply_to(message, "🔒 Sorry, this bot is private. Only the owner and authorized users can use it.")

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Match Auto Crop Bot is running")
    def log_message(self, *args):
        pass

def run_health_server():
    port = int(os.getenv("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()

def detect_cards(pil_image):
    """Detect separate white match cards in a screenshot."""
    rgb = np.array(pil_image.convert("RGB"))
    h, w = rgb.shape[:2]

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # Detect bright white card surfaces.
    mask = (gray >= 250).astype(np.uint8)

    # Calculate white coverage in every horizontal row.
    row_ratio = mask.mean(axis=1)
    active = row_ratio > 0.50

    # Find separate card sections.
    runs = []
    start = None

    for y, value in enumerate(active):
        if value and start is None:
            start = y

        elif not value and start is not None:
            if y - start >= max(60, int(h * 0.035)):
                runs.append((start, y))
            start = None

    if start is not None:
        if h - start >= max(60, int(h * 0.035)):
            runs.append((start, h))

    crops = []

    for y1, y2 in runs:
        band = mask[y1:y2]

        # Find the left and right card edges.
        col_ratio = band.mean(axis=0)
        cols = np.where(col_ratio > 0.45)[0]

        if len(cols) == 0:
            continue

        x1 = int(cols[0])
        x2 = int(cols[-1] + 1)

        # Preserve a little border around the card.
        pad_x = max(3, int(w * 0.008))
        pad_y = max(3, int((y2 - y1) * 0.01))

        x1 = max(0, x1 - pad_x)
        x2 = min(w, x2 + pad_x)
        y1 = max(0, y1 - pad_y)
        y2 = min(h, y2 + pad_y)

                if x2 - x1 > w * 0.55 and y2 - y1 > 80:

            crop = Image.fromarray(rgb[y1:y2, x1:x2])

            target_w = w
            target_h = int(round(w * 628 / 1536))

            crop.thumbnail(
                (target_w, target_h),
                Image.Resampling.LANCZOS
            )

            canvas = Image.new("RGB", (target_w, target_h), "white")

            paste_x = (target_w - crop.width) // 2
            paste_y = (target_h - crop.height) // 2

            canvas.paste(crop, (paste_x, paste_y))

            crops.append(canvas)

    return crops

@bot.message_handler(commands=["id"])
def show_id(message):
    bot.reply_to(message, f"🆔 Your Telegram user ID: `{message.from_user.id}`", parse_mode="Markdown")

@bot.message_handler(commands=["auth"])
def authorize_user(message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, "⛔ Only the bot owner can authorize users.")
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Usage: /auth USER_ID\nExample: /auth 123456789")
        return
    user_id = int(parts[1])
    if is_owner(user_id):
        bot.reply_to(message, "The owner already has full access.")
        return
    authorized_users.add(user_id)
    save_authorized_users()
    bot.reply_to(message, f"✅ User `{user_id}` is now authorized.", parse_mode="Markdown")

@bot.message_handler(commands=["unauth"])
def unauthorize_user(message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, "⛔ Only the bot owner can remove authorized users.")
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Usage: /unauth USER_ID\nExample: /unauth 123456789")
        return
    user_id = int(parts[1])
    if user_id in authorized_users:
        authorized_users.remove(user_id)
        save_authorized_users()
        bot.reply_to(message, f"✅ Access removed for `{user_id}`.", parse_mode="Markdown")
    else:
        bot.reply_to(message, "That user is not in the authorized list.")

@bot.message_handler(commands=["users"])
def list_users(message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, "⛔ Only the bot owner can view authorized users.")
        return
    if not authorized_users:
        bot.reply_to(message, "No authorized users yet. Add one with /auth USER_ID")
        return
    user_lines = "\n".join(f"• `{user_id}`" for user_id in sorted(authorized_users))
    bot.reply_to(message, "👥 Authorized users:\n" + user_lines, parse_mode="Markdown")

@bot.message_handler(commands=["start", "help"])
def welcome(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return
    bot.reply_to(
        message,
        "🏏 Welcome to Match Auto Crop Bot!\n\n"
        "Send a screenshot containing multiple match cards. "
        "I'll detect the cards and send each one as a separate image.\n\n"
        "Commands:\n/start - Start bot\n/help - Help\n/id - Your Telegram ID\n"
        "/auth USER_ID - Authorize a user (owner only)\n"
        "/unauth USER_ID - Remove access (owner only)\n"
        "/users - List authorized users (owner only)"
    )

@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return
    status = bot.reply_to(message, "🔍 Scanning screenshot and detecting match cards...")
    try:
        photo = message.photo[-1]
        file_info = bot.get_file(photo.file_id)
        downloaded = bot.download_file(file_info.file_path)
        image = Image.open(io.BytesIO(downloaded)).convert("RGB")
        crops = detect_cards(image)

        if not crops:
            bot.edit_message_text(
                "I couldn't confidently detect separate cards. Please send a clearer screenshot with the full cards visible.",
                message.chat.id, status.message_id
            )
            return

        bot.edit_message_text(
            f"✅ Found {len(crops)} match card(s). Sending separately...",
            message.chat.id, status.message_id
        )
        for index, crop in enumerate(crops, start=1):
            output = io.BytesIO()
            crop.save(output, format="PNG")
            output.seek(0)
            output.name = f"match_{index}.png"
            bot.send_photo(
                message.chat.id,
                output,
                caption=f"🏏 Match {index}/{len(crops)}"
            )
    except Exception as exc:
        bot.reply_to(message, f"⚠️ Couldn't process that screenshot: {exc}")

@bot.message_handler(content_types=["document"])
def handle_document(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return
    mime = (message.document.mime_type or "")
    if not mime.startswith("image/"):
        bot.reply_to(message, "Please send an image file or screenshot.")
        return
    status = bot.reply_to(message, "🔍 Processing image...")
    try:
        info = bot.get_file(message.document.file_id)
        data = bot.download_file(info.file_path)
        image = Image.open(io.BytesIO(data)).convert("RGB")
        crops = detect_cards(image)
        if not crops:
            bot.edit_message_text("No separate match cards detected. Try sending the screenshot as a photo.", message.chat.id, status.message_id)
            return
        bot.edit_message_text(f"✅ Found {len(crops)} card(s).", message.chat.id, status.message_id)
        for i, crop in enumerate(crops, 1):
            out = io.BytesIO()
            crop.save(out, format="PNG")
            out.seek(0)
            out.name = f"match_{i}.png"
            bot.send_photo(message.chat.id, out, caption=f"🏏 Match {i}/{len(crops)}")
    except Exception as exc:
        bot.reply_to(message, f"⚠️ Error: {exc}")

if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    print("Bot is starting...")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
