import os
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2
import numpy as np
import telebot
from PIL import Image, ImageOps

TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
AUTH_FILE = "auth_users.json"

# Every result is exported at this exact size (1536:666 ratio).
OUTPUT_SIZE = (1536, 666)

if not TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is missing")

bot = telebot.TeleBot(TOKEN, threaded=True)


def load_authorized_users():
    try:
        with open(AUTH_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        return {int(user_id) for user_id in data}
    except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError):
        return set()


authorized_users = load_authorized_users()


def save_authorized_users():
    with open(AUTH_FILE, "w", encoding="utf-8") as file:
        json.dump(sorted(authorized_users), file)


def is_owner(user_id):
    return OWNER_ID != 0 and user_id == OWNER_ID


def is_allowed(user_id):
    return is_owner(user_id) or user_id in authorized_users


def access_denied(message):
    bot.reply_to(
        message,
        "🔒 This bot is private. Only the owner and authorized users can use it.",
    )


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Match Auto Crop Bot is running")

    def log_message(self, *args):
        pass


def run_health_server():
    port = int(os.getenv("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()


def _find_horizontal_runs(active_rows, min_height):
    """Find tall bright card bands while bridging tiny gaps between rows."""
    active = active_rows.astype(np.uint8).reshape(-1, 1)
    # Do not close row gaps here: some fixture apps separate adjacent cards
    # with only a one-pixel grey divider, which must remain a card boundary.
    active = active.ravel().astype(bool)

    runs = []
    start = None
    for y, value in enumerate(active):
        if value and start is None:
            start = y
        elif not value and start is not None:
            if y - start >= min_height:
                runs.append((start, y))
            start = None
    if start is not None and len(active) - start >= min_height:
        runs.append((start, len(active)))
    return runs


def _fit_to_output(card):
    """Fit the complete detected card on a fixed 1536x666 canvas."""
    target_w, target_h = OUTPUT_SIZE
    card = card.convert("RGB")
    # Resize both upward and downward to use the target canvas fully while
    # preserving the original aspect ratio (thumbnail() never upscales).
    scale = min(target_w / card.width, target_h / card.height)
    resized = (
        max(1, int(round(card.width * scale))),
        max(1, int(round(card.height * scale))),
    )
    card = card.resize(resized, Image.Resampling.LANCZOS)

    canvas = Image.new("RGB", OUTPUT_SIZE, (255, 255, 255))
    left = (target_w - card.width) // 2
    top = (target_h - card.height) // 2
    canvas.paste(card, (left, top))
    return canvas


def detect_cards(pil_image):
    """Detect complete white match cards and export one fixed-size image/card."""
    image = ImageOps.exif_transpose(pil_image).convert("RGB")
    rgb = np.asarray(image)
    height, width = rgb.shape[:2]

    if width < 250 or height < 250:
        return []

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)

    # Match cards are near-white; tolerate JPEG noise and slightly warm whites.
    white_mask = ((gray >= 250) & (hsv[:, :, 1] <= 55)).astype(np.uint8)
    row_coverage = white_mask.mean(axis=1)
    active_rows = row_coverage >= 0.52

    min_card_height = max(150, int(height * 0.10))
    raw_runs = _find_horizontal_runs(active_rows, 3)
    if not raw_runs:
        return []

    # Merge tiny adjacent row fragments into a single band. The separator
    # between actual match cards is larger (typically 10+ px), so neighboring
    # cards remain independent while text-heavy headers stay attached.
    merged_runs = []
    for a, b in raw_runs:
        if merged_runs and a - merged_runs[-1][1] <= 3:
            merged_runs[-1] = (merged_runs[-1][0], b)
        else:
            merged_runs.append((a, b))

    full_runs = [(a, b) for a, b in merged_runs if b - a >= min_card_height]
    if not full_runs:
        return []

    # Scrolled screenshots often show the next card only partially at the
    # bottom. Reject bands noticeably shorter than the normal complete cards.
    median_height = float(np.median([b - a for a, b in full_runs]))
    min_complete_height = max(min_card_height, int(median_height * 0.72))

    candidates = []
    for y1, y2 in sorted(merged_runs):
        if (y2 - y1) < min_complete_height:
            continue

        band = white_mask[y1:y2, :]
        col_coverage = band.mean(axis=0)
        columns = np.where(col_coverage >= 0.35)[0]
        if columns.size == 0:
            continue

        x1 = int(columns[0])
        x2 = int(columns[-1] + 1)
        if (x2 - x1) < width * 0.55:
            continue

        # Expand beyond the detected white area. This protects the rounded
        # top/bottom corners, heading, and notification bell from tight crops.
        pad_x = max(6, int(width * 0.012))
        pad_y = max(8, int(height * 0.006))
        x1 = max(0, x1 - pad_x)
        x2 = min(width, x2 + pad_x)
        y1 = max(0, y1 - pad_y)
        y2 = min(height, y2 + pad_y)

        candidates.append((y1, y2, x1, x2))

    results = []
    for y1, y2, x1, x2 in candidates:
        card = Image.fromarray(rgb[y1:y2, x1:x2])
        results.append(_fit_to_output(card))
    return results

def process_image(message, file_id, status_text="🔍 Scanning screenshot and detecting match cards..."):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return

    status = bot.reply_to(message, status_text)
    try:
        file_info = bot.get_file(file_id)
        downloaded = bot.download_file(file_info.file_path)
        with Image.open(io.BytesIO(downloaded)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            crops = detect_cards(image)

        if not crops:
            bot.edit_message_text(
                "I couldn't confidently detect complete match cards. Please send a clearer screenshot with the cards fully visible.",
                message.chat.id,
                status.message_id,
            )
            return

        bot.edit_message_text(
            f"✅ Detected {len(crops)} match card(s). Sending each poster separately...",
            message.chat.id,
            status.message_id,
        )

        for index, crop in enumerate(crops, start=1):
            output = io.BytesIO()
            crop.save(output, format="JPEG", quality=95, optimize=True)
            output.seek(0)
            output.name = f"match_{index}_1536x666.jpg"
            bot.send_photo(
                message.chat.id,
                output,
                caption=f"🏏 Match {index}/{len(crops)} • 1536 × 666",
            )

    except Exception as exc:
        bot.reply_to(message, f"⚠️ Couldn't process that image: {exc}")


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
    lines = "\n".join(f"• `{user_id}`" for user_id in sorted(authorized_users))
    bot.reply_to(message, "👥 Authorized users:\n" + lines, parse_mode="Markdown")


@bot.message_handler(commands=["start", "help"])
def welcome(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return
    bot.reply_to(
        message,
        "🏏 Welcome to Match Auto Crop Bot!\n\n"
        "Send a screenshot containing multiple match cards. "
        "I'll detect complete cards and send each one separately.\n\n"
        "Every output poster is exactly 1536 × 666 pixels.\n\n"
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
    process_image(message, message.photo[-1].file_id)


@bot.message_handler(content_types=["document"])
def handle_document(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return
    mime = message.document.mime_type or ""
    if not mime.startswith("image/"):
        bot.reply_to(message, "Please send an image file or screenshot.")
        return
    process_image(message, message.document.file_id, "🔍 Processing image file...")


if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    print("Match Auto Crop Bot is starting...")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
