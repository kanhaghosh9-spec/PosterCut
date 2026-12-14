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

AUTH_FILE = "auth_users.json"
OUTPUT_SIZE = (1536, 666)  # exact poster size requested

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
    bot.reply_to(
        message,
        "🔒 Sorry, this bot is private. Only the owner and authorized users can use it."
    )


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


def _find_row_runs(active):
    """Return contiguous True runs as (start, end) pairs."""
    runs = []
    start = None
    for y, value in enumerate(active):
        if value and start is None:
            start = y
        elif not value and start is not None:
            runs.append((start, y))
            start = None
    if start is not None:
        runs.append((start, len(active)))
    return runs


def _merge_tiny_gaps(runs, max_gap=5):
    """
    Merge only tiny interruptions caused by dark text/icons or compression.
    A larger gap between separate cards remains a card boundary.
    """
    merged = []
    for start, end in runs:
        if merged and start - merged[-1][1] <= max_gap:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _fit_to_fixed_canvas(crop, size=OUTPUT_SIZE):
    """Fit the whole card without cropping or stretching; pad with white."""
    target_w, target_h = size
    scale = min(target_w / crop.width, target_h / crop.height)
    new_w = max(1, int(round(crop.width * scale)))
    new_h = max(1, int(round(crop.height * scale)))
    resized = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGB", size, (255, 255, 255))
    canvas.paste(resized, ((target_w - new_w) // 2, (target_h - new_h) // 2))
    return canvas


def detect_cards(pil_image):
    """
    Detect individual white match cards in a screenshot.

    The detector merges short white-row interruptions inside a card, but does
    not merge adjacent cards. It also ignores a visibly incomplete final card.
    Every returned image is exactly 1536x666 and preserves the full card.
    """
    rgb = np.array(pil_image.convert("RGB"))
    height, width = rgb.shape[:2]

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # More tolerant than the old >=250 threshold, which fragmented headings.
    white_mask = (gray >= 247).astype(np.uint8)

    # Cards cover most of the screenshot width on these fixture screenshots.
    row_coverage = white_mask.mean(axis=1)
    active_rows = row_coverage > 0.50

    runs = _find_row_runs(active_rows)
    runs = _merge_tiny_gaps(runs, max_gap=5)

    # Ignore tiny white strips from text, separators, and icons.
    min_segment_height = max(70, int(height * 0.10))
    candidates = [
        (y1, y2) for y1, y2 in runs
        if (y2 - y1) >= min_segment_height
    ]

    if not candidates:
        return []

    # A clipped card at the bottom is normally much shorter than the complete
    # cards. Compare against the median candidate height rather than accepting
    # every white region as a card.
    median_height = float(np.median([y2 - y1 for y1, y2 in candidates]))
    min_complete_height = max(100, int(round(median_height * 0.75)))
    candidates = [
        (y1, y2) for y1, y2 in candidates
        if (y2 - y1) >= min_complete_height
    ]

    crops = []
    for y1, y2 in candidates:
        band = white_mask[y1:y2, :]
        column_coverage = band.mean(axis=0)
        columns = np.where(column_coverage > 0.45)[0]

        if len(columns) == 0:
            continue

        x1 = int(columns[0])
        x2 = int(columns[-1] + 1)

        pad_x = max(3, int(width * 0.008))
        pad_y = 4

        x1 = max(0, x1 - pad_x)
        x2 = min(width, x2 + pad_x)
        y1 = max(0, y1 - pad_y)
        y2 = min(height, y2 + pad_y)

        if (x2 - x1) <= width * 0.55 or (y2 - y1) < 100:
            continue

        card = Image.fromarray(rgb[y1:y2, x1:x2])
        crops.append(_fit_to_fixed_canvas(card))

    return crops


@bot.message_handler(commands=["id"])
def show_id(message):
    bot.reply_to(
        message,
        f"🆔 Your Telegram user ID: `{message.from_user.id}`",
        parse_mode="Markdown"
    )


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
    bot.reply_to(
        message,
        f"✅ User `{user_id}` is now authorized.",
        parse_mode="Markdown"
    )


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
        bot.reply_to(
            message,
            f"✅ Access removed for `{user_id}`.",
            parse_mode="Markdown"
        )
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

    user_lines = "\n".join(
        f"• `{user_id}`" for user_id in sorted(authorized_users)
    )
    bot.reply_to(
        message,
        "👥 Authorized users:\n" + user_lines,
        parse_mode="Markdown"
    )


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
        "Each poster is returned at exactly 1536 × 666 px.\n\n"
        "Commands:\n"
        "/start - Start bot\n"
        "/help - Help\n"
        "/id - Your Telegram ID\n"
        "/auth USER_ID - Authorize a user (owner only)\n"
        "/unauth USER_ID - Remove access (owner only)\n"
        "/users - List authorized users (owner only)"
    )


def process_image(message, image_bytes):
    status = bot.reply_to(message, "🔍 Scanning screenshot and detecting match cards...")
    try:
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        crops = detect_cards(image)

        if not crops:
            bot.edit_message_text(
                "I couldn't confidently detect complete match cards. "
                "Please send a clearer screenshot with full cards visible.",
                message.chat.id,
                status.message_id
            )
            return

        bot.edit_message_text(
            f"✅ Found {len(crops)} complete match card(s). Sending separately...",
            message.chat.id,
            status.message_id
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
        bot.reply_to(message, f"⚠️ Couldn't process that image: {exc}")


@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return

    try:
        photo = message.photo[-1]
        file_info = bot.get_file(photo.file_id)
        downloaded = bot.download_file(file_info.file_path)
        process_image(message, downloaded)
    except Exception as exc:
        bot.reply_to(message, f"⚠️ Couldn't download that image: {exc}")


@bot.message_handler(content_types=["document"])
def handle_document(message):
    if not is_allowed(message.from_user.id):
        access_denied(message)
        return

    mime = message.document.mime_type or ""
    if not mime.startswith("image/"):
        bot.reply_to(message, "Please send an image file or screenshot.")
        return

    try:
        info = bot.get_file(message.document.file_id)
        data = bot.download_file(info.file_path)
        process_image(message, data)
    except Exception as exc:
        bot.reply_to(message, f"⚠️ Error: {exc}")


if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    print("Bot is starting...")
    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )
