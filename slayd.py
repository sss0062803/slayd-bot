import asyncio
import io
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import qrcode
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from google import genai
from google.genai import types
from PIL import Image, ImageDraw, ImageFont

# ==========================================
# SOZLAMALAR
# ==========================================
BOT_TOKEN = "6413856589:AAEg4nnC8FWcZxTneJEMgnx4Sw5aZBdpbEM"
GEMINI_API_KEY = "AQ.Ab8RN6KxKHOtMQtbY2o23QmRHyN6tWXJ81WemveVodfiESe4Iw"
MODEL_NAME = "gemini-3.5-flash-lite"
DB_PATH = "bot_data.db"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
ai_client = genai.Client(api_key=GEMINI_API_KEY)


# ==========================================
# SQLITE BAZA
# ==========================================
def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS date_invites (
            invite_id TEXT PRIMARY KEY,
            creator_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            places_json TEXT NOT NULL,
            days_json TEXT NOT NULL,
            times_json TEXT NOT NULL,
            selected_place TEXT,
            selected_day TEXT,
            selected_time TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS wedding_events (
            rsvp_id TEXT PRIMARY KEY,
            creator_id INTEGER NOT NULL,
            names TEXT NOT NULL,
            datetime_str TEXT NOT NULL,
            venue TEXT NOT NULL,
            map_url TEXT,
            poem TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS wedding_rsvps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rsvp_id TEXT NOT NULL,
            guest_name TEXT NOT NULL,
            guest_username TEXT,
            attending INTEGER NOT NULL,
            guests_count INTEGER DEFAULT 1,
            note TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            partner_id INTEGER,
            message_text TEXT NOT NULL,
            remind_at TEXT NOT NULL,
            sent INTEGER DEFAULT 0
        )
        """
    )
    conn.commit()
    conn.close()


def db_create_date_invite(inv: Dict[str, Any]) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO date_invites (
            invite_id, creator_id, title, places_json, days_json, times_json,
            selected_place, selected_day, selected_time, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            inv["invite_id"],
            inv["creator_id"],
            inv["title"],
            json.dumps(inv["places"], ensure_ascii=False),
            json.dumps(inv["days"], ensure_ascii=False),
            json.dumps(inv["times"], ensure_ascii=False),
            inv.get("selected_place"),
            inv.get("selected_day"),
            inv.get("selected_time"),
            inv.get("status", "pending"),
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def db_get_date_invite(invite_id: str) -> Optional[Dict[str, Any]]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT * FROM date_invites WHERE invite_id = ?", (invite_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "invite_id": row[0],
        "creator_id": row[1],
        "title": row[2],
        "places": json.loads(row[3]),
        "days": json.loads(row[4]),
        "times": json.loads(row[5]),
        "selected_place": row[6],
        "selected_day": row[7],
        "selected_time": row[8],
        "status": row[9],
        "created_at": row[10],
    }


def db_update_date_invite(invite_id: str, **fields: Any) -> None:
    if not fields:
        return
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    for k, v in fields.items():
        if isinstance(v, (list, dict)):
            fields[k] = json.dumps(v, ensure_ascii=False)
    assignments = ", ".join(f"{k} = ?" for k in fields.keys())
    values = list(fields.values()) + [invite_id]
    cur.execute(f"UPDATE date_invites SET {assignments} WHERE invite_id = ?", values)
    conn.commit()
    conn.close()


def db_create_wedding_event(ev: Dict[str, Any]) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO wedding_events (
            rsvp_id, creator_id, names, datetime_str, venue, map_url, poem, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ev["rsvp_id"],
            ev["creator_id"],
            ev["names"],
            ev["datetime_str"],
            ev["venue"],
            ev.get("map_url"),
            ev["poem"],
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def db_get_wedding_event(rsvp_id: str) -> Optional[Dict[str, Any]]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT * FROM wedding_events WHERE rsvp_id = ?", (rsvp_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "rsvp_id": row[0],
        "creator_id": row[1],
        "names": row[2],
        "datetime_str": row[3],
        "venue": row[4],
        "map_url": row[5],
        "poem": row[6],
        "created_at": row[7],
    }


def db_add_rsvp(
    rsvp_id: str,
    guest_name: str,
    guest_username: Optional[str],
    attending: int,
    guests_count: int = 1,
    note: Optional[str] = None,
) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO wedding_rsvps (
            rsvp_id, guest_name, guest_username, attending, guests_count, note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rsvp_id,
            guest_name,
            guest_username,
            attending,
            guests_count,
            note,
            datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def db_get_rsvp_summary(rsvp_id: str) -> Tuple[int, int, int, List[str]]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT guest_name, attending, guests_count, note FROM wedding_rsvps WHERE rsvp_id = ?",
        (rsvp_id,),
    )
    rows = cur.fetchall()
    conn.close()

    yes_responses = 0
    total_guests = 0
    no_responses = 0
    lines: List[str] = []

    for name, att, cnt, note in rows:
        if att == 1:
            yes_responses += 1
            total_guests += cnt
            extra = f" ({note})" if note else ""
            lines.append(f"✅ {name} — {cnt} kishi{extra}")
        else:
            no_responses += 1
            extra = f" ({note})" if note else ""
            lines.append(f"❌ {name} — bora olmaydi{extra}")

    return yes_responses, total_guests, no_responses, lines


def db_add_reminder(
    user_id: int,
    partner_id: Optional[int],
    message_text: str,
    remind_at: datetime,
) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO reminders (user_id, partner_id, message_text, remind_at, sent)
        VALUES (?, ?, ?, ?, 0)
        """,
        (user_id, partner_id, message_text, remind_at.isoformat()),
    )
    conn.commit()
    conn.close()


# ==========================================
# HOLATLAR (FSM)
# ==========================================
class WeddingState(StatesGroup):
    choosing_style = State()
    entering_names = State()
    entering_datetime = State()
    entering_venue = State()
    entering_map_url = State()


class RsvpState(StatesGroup):
    entering_count_and_note = State()
    entering_decline_note = State()


class DatePrepState(StatesGroup):
    choosing_type = State()
    entering_details = State()
    waiting_photo_or_done = State()


class InviteCreateState(StatesGroup):
    entering_title = State()
    entering_places = State()
    entering_days = State()
    entering_times = State()


class InviteGuestCustomState(StatesGroup):
    entering_custom_place = State()
    entering_custom_time = State()
    entering_reschedule = State()


# ==========================================
# TUGMALAR (KEYBOARDS)
# ==========================================
def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💍 To‘y taklifnomasi + QR & RSVP",
                    callback_data="menu_wedding",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✨ Uchrashuvga tayyorgarlik (AI Stilist)",
                    callback_data="menu_date",
                )
            ],
            [
                InlineKeyboardButton(
                    text="💌 Uchrashuvga chaqirish (interaktiv silka)",
                    callback_data="menu_invite",
                )
            ],
        ]
    )


def wedding_styles_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🏛 Klassik Oltin", callback_data="wstyle_gold"),
                InlineKeyboardButton(text="🌿 Nafis Yashil", callback_data="wstyle_emerald"),
            ],
            [
                InlineKeyboardButton(text="🌸 Romantik Pushti", callback_data="wstyle_rose"),
                InlineKeyboardButton(text="🖤 Zamonaviy Minimal", callback_data="wstyle_noir"),
            ],
            [InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="back_main")],
        ]
    )


def skip_map_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Xarita havolasiz davom etish", callback_data="skip_map_url")],
            [InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="back_main")],
        ]
    )


def rsvp_kb(rsvp_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Albatta boraman",
                    callback_data=f"rsvp_yes:{rsvp_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Uzr, bora olmayman",
                    callback_data=f"rsvp_no:{rsvp_id}",
                ),
            ]
        ]
    )


def date_types_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="☕️ Kafe / Qahvaxona", callback_data="dtype_cafe"),
                InlineKeyboardButton(text="🍽 Restoran / Kechki ovqat", callback_data="dtype_resto"),
            ],
            [
                InlineKeyboardButton(text="🎬 Kino / Sayr", callback_data="dtype_walk"),
                InlineKeyboardButton(text="💫 Birinchi uchrashuv", callback_data="dtype_first"),
            ],
            [InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="back_main")],
        ]
    )


def date_finish_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Tayyor, boshqa uchrashuv", callback_data="menu_date")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="back_main")],
        ]
    )


def build_invite_picker_kb(invite_id: str) -> InlineKeyboardMarkup:
    inv = db_get_date_invite(invite_id)
    if not inv:
        return main_menu_kb()

    sel_place = inv.get("selected_place")
    sel_day = inv.get("selected_day")
    sel_time = inv.get("selected_time")
    rows: List[List[InlineKeyboardButton]] = []

    # 1. Joylar
    for idx, p in enumerate(inv["places"]):
        mark = "✅ " if sel_place == p else "📍 "
        rows.append(
            [InlineKeyboardButton(text=f"{mark}{p}", callback_data=f"ip:{invite_id}:{idx}")]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ O‘z joy variantimni yozaman",
                callback_data=f"icp:{invite_id}",
            )
        ]
    )

    # 2. Kunlar
    day_row: List[InlineKeyboardButton] = []
    for idx, d in enumerate(inv["days"]):
        mark = "✓ " if sel_day == d else ""
        day_row.append(
            InlineKeyboardButton(text=f"{mark}{d}", callback_data=f"id:{invite_id}:{idx}")
        )
        if len(day_row) == 2:
            rows.append(day_row)
            day_row = []
    if day_row:
        rows.append(day_row)

    # 3. Vaqtlar
    time_row: List[InlineKeyboardButton] = []
    for idx, t in enumerate(inv["times"]):
        mark = "✓ " if sel_time == t else ""
        time_row.append(
            InlineKeyboardButton(text=f"{mark}{t}", callback_data=f"it:{invite_id}:{idx}")
        )
        if len(time_row) == 2:
            rows.append(time_row)
            time_row = []
    if time_row:
        rows.append(time_row)

    rows.append(
        [
            InlineKeyboardButton(
                text="🕒 Boshqa vaqt yozaman",
                callback_data=f"ict:{invite_id}",
            ),
            InlineKeyboardButton(
                text="📅 Boshqa kunga ko‘chiraylik",
                callback_data=f"iresch:{invite_id}",
            ),
        ]
    )

    # 4. Tasdiqlash
    if sel_place and sel_day and sel_time:
        rows.append(
            [
                InlineKeyboardButton(
                    text="💖 Tanlovni tasdiqlash va yuborish",
                    callback_data=f"iconfirm:{invite_id}",
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def format_invite_text(inv: Dict[str, Any]) -> str:
    p_txt = inv.get("selected_place") or "Hali tanlanmagan"
    d_txt = inv.get("selected_day") or "Hali tanlanmagan"
    t_txt = inv.get("selected_time") or "Hali tanlanmagan"
    return (
        f"💌 **Uchrashuv taklifi**\n"
        f"_{inv['title']}_\n\n"
        f"O‘zingizga eng qulay joy, kun va vaqtni tanlang:\n\n"
        f"📍 **Joy:** {p_txt}\n"
        f"📅 **Kun:** {d_txt}\n"
        f"⏰ **Vaqt:** {t_txt}"
    )


# ==========================================
# GRAFIKA, QR-KOD VA PDF YARATISH
# ==========================================
def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "DejaVuSerif-Bold.ttf" if bold else "DejaVuSerif.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "arialbd.ttf" if bold else "arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def build_qr_image(data: str, box_size: int = 6, fg_color=(30, 30, 30), bg_color=(255, 255, 255)) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr.make_image(fill_color=fg_color, back_color=bg_color).convert("RGB")


def generate_invitation_assets(
    style_key: str,
    names: str,
    datetime_str: str,
    venue: str,
    poem_text: str,
    map_url: Optional[str] = None,
) -> Tuple[bytes, bytes]:
    """PNG taklifnoma va chop etish uchun PDF qaytaradi."""
    width, height = 1080, 1520

    palettes = {
        "gold": {
            "bg": (250, 246, 238),
            "border": (198, 162, 84),
            "accent": (158, 118, 42),
            "text": (42, 35, 28),
            "title": "TO‘Y TAKLIFNOMASI",
        },
        "emerald": {
            "bg": (243, 248, 245),
            "border": (46, 112, 86),
            "accent": (32, 84, 64),
            "text": (25, 42, 35),
            "title": "NIKOH OQSHOMIGA TAKLIFNOMA",
        },
        "rose": {
            "bg": (253, 245, 247),
            "border": (205, 118, 138),
            "accent": (168, 78, 100),
            "text": (58, 34, 40),
            "title": "MUHABBAT VA BAXT OQSHOMI",
        },
        "noir": {
            "bg": (24, 24, 27),
            "border": (212, 175, 55),
            "accent": (235, 200, 95),
            "text": (244, 244, 245),
            "title": "WEDDING INVITATION",
        },
    }
    pal = palettes.get(style_key, palettes["gold"])

    img = Image.new("RGB", (width, height), pal["bg"])
    draw = ImageDraw.Draw(img)

    # Tashqi va ichki ramkalar
    draw.rectangle([45, 45, width - 45, height - 45], outline=pal["border"], width=5)
    draw.rectangle([70, 70, width - 70, height - 70], outline=pal["border"], width=2)

    # Burchak bezaklari
    corner_len = 36
    for cx, cy, dx, dy in [
        (70, 70, 1, 1),
        (width - 70, 70, -1, 1),
        (70, height - 70, 1, -1),
        (width - 70, height - 70, -1, -1),
    ]:
        draw.line([(cx, cy), (cx + dx * corner_len, cy)], fill=pal["accent"], width=5)
        draw.line([(cx, cy), (cx, cy + dy * corner_len)], fill=pal["accent"], width=5)

    font_top = load_font(28, bold=True)
    font_names = load_font(60, bold=True)
    font_body = load_font(31, bold=False)
    font_info = load_font(32, bold=True)
    font_small = load_font(22, bold=False)

    def draw_centered_text(text: str, y: int, font, fill, max_width: int = 860, line_gap: int = 12) -> int:
        words = text.split()
        lines: List[str] = []
        current = ""
        for w in words:
            test = f"{current} {w}".strip()
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current = test
            else:
                if current:
                    lines.append(current)
                current = w
        if current:
            lines.append(current)

        cur_y = y
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text(((width - tw) // 2, cur_y), line, font=font, fill=fill)
            cur_y += th + line_gap
        return cur_y

    y = 135
    y = draw_centered_text(pal["title"], y, font_top, pal["accent"]) + 28
    draw.line([(width // 2 - 140, y), (width // 2 + 140, y)], fill=pal["border"], width=3)
    y += 45

    y = draw_centered_text(names, y, font_names, pal["text"], max_width=900, line_gap=14) + 38

    short_poem = poem_text.strip()[:320]
    y = draw_centered_text(short_poem, y, font_body, pal["text"], max_width=840, line_gap=13) + 42

    draw.line([(width // 2 - 180, y), (width // 2 + 180, y)], fill=pal["border"], width=2)
    y += 38

    y = draw_centered_text(f"SANA: {datetime_str}", y, font_info, pal["accent"], max_width=880) + 16
    y = draw_centered_text(f"MANZIL: {venue}", y, font_info, pal["text"], max_width=880) + 28

    # QR-kod (agar map_url kiritilgan bo'lsa)
    if map_url:
        qr_img = build_qr_image(map_url, box_size=5, fg_color=pal["text"], bg_color=pal["bg"])
        qr_size = 185
        qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.LANCZOS)
        qr_x = (width - qr_size) // 2
        qr_y = min(y, height - 270)
        img.paste(qr_img, (qr_x, qr_y))
        draw_centered_text("Xarita uchun QR-kod", qr_y + qr_size + 8, font_small, pal["accent"], max_width=400)

    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG", quality=95)
    png_bytes = png_buf.getvalue()

    pdf_buf = io.BytesIO()
    img.save(pdf_buf, format="PDF", resolution=150.0)
    pdf_bytes = pdf_buf.getvalue()

    return png_bytes, pdf_bytes


# ==========================================
# GEMINI AI YORDAMCHI FUNKSIYALAR
# ==========================================
async def ask_gemini(prompt: str, image_bytes: Optional[bytes] = None) -> str:
    contents: List[Any] = [prompt]
    if image_bytes:
        contents.append(
            types.Part.from_bytes(
                data=image_bytes,
                mime_type="image/jpeg",
            )
        )
    response = await asyncio.to_thread(
        ai_client.models.generate_content,
        model=MODEL_NAME,
        contents=contents,
    )
    return (response.text or "Javob olishda xatolik yuz berdi.").strip()


async def generate_auto_stylist_tip(place: str, day: str, time_str: str) -> str:
    prompt = (
        f"Sen zamonaviy va didli ayollar stilistisan. Qiz '{place}' joyida, '{day}' kuni, "
        f"soat '{time_str}' da uchrashuvga borishni tasdiqladi. "
        f"Unga qisqa, ilhomlantiruvchi va foydali tavsiya yoz (o'zbek tilida):\n"
        f"- Shu joy va vaqtga mos kiyim uslubi hamda ranglar;\n"
        f"- Poyabzal, sumka va yengil detal;\n"
        f"- Qisqa tayyorgarlik eslatmasi."
    )
    return await ask_gemini(prompt)


def parse_reminder_datetime(day_text: str, time_text: str) -> Optional[datetime]:
    """Agar matnda aniq sana va soat bo'lsa, undan 2 soat oldingi vaqtni hisoblaydi."""
    now = datetime.now()
    target_date = None

    d_low = day_text.lower()
    if "ertaga" in d_low:
        target_date = (now + timedelta(days=1)).date()
    elif "bugun" in d_low:
        target_date = now.date()
    else:
        m_date = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", day_text)
        if m_date:
            try:
                target_date = datetime(
                    int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
                ).date()
            except ValueError:
                pass
        else:
            m_dmy = re.search(r"\b(\d{1,2})[-./](\d{1,2})(?:[-./](\d{2,4}))?\b", day_text)
            if m_dmy:
                day_num = int(m_dmy.group(1))
                mon_num = int(m_dmy.group(2))
                yr_raw = m_dmy.group(3)
                year_num = int(yr_raw) if yr_raw else now.year
                if year_num < 100:
                    year_num += 2000
                try:
                    target_date = datetime(year_num, mon_num, day_num).date()
                except ValueError:
                    pass

    m_time = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", time_text)
    if not m_time:
        m_time = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", day_text)

    if target_date and m_time:
        hour = int(m_time.group(1))
        minute = int(m_time.group(2))
        event_dt = datetime(target_date.year, target_date.month, target_date.day, hour, minute)
        remind_dt = event_dt - timedelta(hours=2)
        if remind_dt > now:
            return remind_dt
    return None


async def reminder_worker() -> None:
    """Har 30 soniyada vaqti kelgan eslatmalarni yuboradi."""
    while True:
        try:
            now_iso = datetime.now().isoformat()
            conn = sqlite3.connect(DB_PATH)
            cur = conn.cursor()
            cur.execute(
                "SELECT id, user_id, partner_id, message_text FROM reminders WHERE sent = 0 AND remind_at <= ?",
                (now_iso,),
            )
            due_rows = cur.fetchall()
            for rem_id, user_id, partner_id, msg_text in due_rows:
                for target_id in {user_id, partner_id}:
                    if target_id:
                        try:
                            await bot.send_message(chat_id=target_id, text=msg_text, parse_mode="Markdown")
                        except Exception:
                            pass
                cur.execute("UPDATE reminders SET sent = 1 WHERE id = ?", (rem_id,))
            conn.commit()
            conn.close()
        except Exception:
            pass
        await asyncio.sleep(30)


# ==========================================
# /START VA ASOSIY MENYU
# ==========================================
@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command: CommandObject):
    await state.clear()
    args = (command.args or "").strip()

    # 1. Uchrashuv taklif havolasi (?start=inv_...)
    if args.startswith("inv_"):
        invite_id = args.replace("inv_", "", 1)
        inv = db_get_date_invite(invite_id)
        if not inv:
            await message.answer("Bu taklif havolasi topilmadi yoki eskirgan.", reply_markup=main_menu_kb())
            return

        await message.answer(
            format_invite_text(inv),
            reply_markup=build_invite_picker_kb(invite_id),
            parse_mode="Markdown",
        )
        return

    # 2. To'y RSVP havolasi (?start=rsvp_...)
    if args.startswith("rsvp_"):
        rsvp_id = args.replace("rsvp_", "", 1)
        ev = db_get_wedding_event(rsvp_id)
        if not ev:
            await message.answer("Bu RSVP havolasi topilmadi.", reply_markup=main_menu_kb())
            return

        map_line = f"\n🗺 Xarita: {ev['map_url']}" if ev.get("map_url") else ""
        await message.answer(
            f"💍 **To‘y taklifnomasi — Mehmon javobi (RSVP)**\n\n"
            f"Juftlik: **{ev['names']}**\n"
            f"📅 Sana va vaqt: **{ev['datetime_str']}**\n"
            f"📍 Manzil: **{ev['venue']}**{map_line}\n\n"
            f"Tantanali oqshomga tashrif buyura olasizmi?",
            reply_markup=rsvp_kb(rsvp_id),
            parse_mode="Markdown",
        )
        return

    await message.answer(
        "Assalomu alaykum! ✨\n\n"
        "Kerakli bo‘limni tanlang:",
        reply_markup=main_menu_kb(),
    )


@dp.callback_query(F.data == "back_main")
async def cb_back_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Asosiy menyu. Qaysi bo‘limdan foydalanamiz?", reply_markup=main_menu_kb())
    await callback.answer()


# ==========================================
# 1. TO'Y TAKLIFNOMASI + QR + RSVP + PDF
# ==========================================
@dp.callback_query(F.data == "menu_wedding")
async def cb_wedding_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(WeddingState.choosing_style)
    await callback.message.edit_text(
        "💍 **To‘y taklifnomasi yaratish**\n\nAvval dizayn uslubini tanlang:",
        reply_markup=wedding_styles_kb(),
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.callback_query(WeddingState.choosing_style, F.data.startswith("wstyle_"))
async def cb_wedding_style(callback: CallbackQuery, state: FSMContext):
    style_key = callback.data.replace("wstyle_", "")
    await state.update_data(style_key=style_key)
    await state.set_state(WeddingState.entering_names)
    await callback.message.edit_text(
        "Kelin va kuyovning ismlarini kiriting.\nMasalan: *Javohir & Madina*",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(WeddingState.entering_names)
async def msg_wedding_names(message: Message, state: FSMContext):
    await state.update_data(names=message.text.strip())
    await state.set_state(WeddingState.entering_datetime)
    await message.answer("To‘y sanasi va vaqtini kiriting.\nMasalan: *2026-yil 25-dekabr, soat 18:00*")


@dp.message(WeddingState.entering_datetime)
async def msg_wedding_datetime(message: Message, state: FSMContext):
    await state.update_data(datetime_str=message.text.strip())
    await state.set_state(WeddingState.entering_venue)
    await message.answer("To‘yxona / restoran nomi va manzilini kiriting.\nMasalan: *“Registon Saroyi”, Samarqand*")


@dp.message(WeddingState.entering_venue)
async def msg_wedding_venue(message: Message, state: FSMContext):
    await state.update_data(venue=message.text.strip())
    await state.set_state(WeddingState.entering_map_url)
    await message.answer(
        "Taklifnomaga **QR-kod** qo‘shish uchun Google Maps yoki Yandex Maps havolasini yuboring\n"
        "(yoki pastdagi tugma orqali o‘tkazib yuboring):",
        reply_markup=skip_map_kb(),
        parse_mode="Markdown",
    )


async def finalize_wedding_invitation(message: Message, state: FSMContext, map_url: Optional[str]) -> None:
    data = await state.get_data()
    names = data.get("names", "Baxtli juftlik")
    datetime_str = data.get("datetime_str", "")
    venue = data.get("venue", "")
    style_key = data.get("style_key", "gold")

    wait_msg = await message.answer("✨ Taklifnoma, QR-kod, PDF va RSVP havolasi tayyorlanmoqda...")

    prompt = (
        f"O'zbek tilida to'y taklifnomasi uchun juda samimiy, nafis va chiroyli 3-4 qatorli "
        f"taklif matni yoz. Kelin-kuyov: {names}. Sana/vaqt: {datetime_str}. Manzil: {venue}. "
        f"Faqat taklif matnining o'zini qaytar, ortiqcha izoh yozma."
    )
    try:
        poem = await ask_gemini(prompt)
        png_bytes, pdf_bytes = await asyncio.to_thread(
            generate_invitation_assets,
            style_key=style_key,
            names=names,
            datetime_str=datetime_str,
            venue=venue,
            poem_text=poem,
            map_url=map_url,
        )

        rsvp_id = secrets.token_urlsafe(5)
        db_create_wedding_event(
            {
                "rsvp_id": rsvp_id,
                "creator_id": message.from_user.id,
                "names": names,
                "datetime_str": datetime_str,
                "venue": venue,
                "map_url": map_url,
                "poem": poem,
            }
        )
        me = await bot.get_me()
        rsvp_link = f"https://t.me/{me.username}?start=rsvp_{rsvp_id}"

        await wait_msg.delete()
        await message.answer_photo(
            photo=BufferedInputFile(png_bytes, filename="taklifnoma.png"),
            caption=(
                f"💍 **Taklifnomangiz tayyor!**\n\n"
                f"📝 *Matn:*\n{poem}\n\n"
                f"🔗 **Mehmonlar javobi (RSVP) havolasi:**\n`{rsvp_link}`"
            ),
            parse_mode="Markdown",
        )
        await message.answer_document(
            document=BufferedInputFile(pdf_bytes, filename="taklifnoma.pdf"),
            caption="📄 Chop etish va sifatli yuborish uchun PDF nusxa.",
            reply_markup=main_menu_kb(),
        )
    except Exception as e:
        await wait_msg.edit_text(f"❌ Xatolik yuz berdi: {e}", reply_markup=main_menu_kb())

    await state.clear()


@dp.message(WeddingState.entering_map_url)
async def msg_wedding_map_url(message: Message, state: FSMContext):
    url_txt = message.text.strip()
    map_url = url_txt if url_txt.startswith(("http://", "https://")) else None
    await finalize_wedding_invitation(message, state, map_url=map_url)


@dp.callback_query(WeddingState.entering_map_url, F.data == "skip_map_url")
async def cb_skip_map_url(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await finalize_wedding_invitation(callback.message, state, map_url=None)


# RSVP javoblari
@dp.callback_query(F.data.startswith("rsvp_yes:"))
async def cb_rsvp_yes(callback: CallbackQuery, state: FSMContext):
    rsvp_id = callback.data.split(":", 1)[1]
    ev = db_get_wedding_event(rsvp_id)
    if not ev:
        await callback.answer("Taklif topilmadi", show_alert=True)
        return
    await state.set_state(RsvpState.entering_count_and_note)
    await state.update_data(rsvp_id=rsvp_id)
    await callback.message.edit_text(
        f"🎉 **{ev['names']}** to‘yiga tashrifingizdan xursandmiz!\n\n"
        "Nechta kishi borasiz va qisqa tilak/izoh bormi?\n"
        "Masalan: *2 kishi, baxt tilaymiz!* (yoki shunchaki *1* deb yozing)",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(RsvpState.entering_count_and_note)
async def msg_rsvp_yes_details(message: Message, state: FSMContext):
    data = await state.get_data()
    rsvp_id = data["rsvp_id"]
    ev = db_get_wedding_event(rsvp_id)
    if not ev:
        await state.clear()
        return

    txt = message.text.strip()
    m_cnt = re.search(r"\b(\d+)\b", txt)
    guests_count = max(1, int(m_cnt.group(1))) if m_cnt else 1
    note = txt if not re.fullmatch(r"\d+", txt) else None

    guest_name = message.from_user.full_name or "Mehmon"
    guest_user = f"@{message.from_user.username}" if message.from_user.username else None

    db_add_rsvp(rsvp_id, guest_name, guest_user, attending=1, guests_count=guests_count, note=note)
    yes_cnt, total_guests, no_cnt, lines = db_get_rsvp_summary(rsvp_id)

    try:
        summary_block = "\n".join(lines[-10:])
        await bot.send_message(
            chat_id=ev["creator_id"],
            text=(
                f"🎊 **Yangi RSVP javobi!**\n"
                f"Mehmon: **{guest_name}** ({guests_count} kishi)\n"
                f"{f'Izoh: _{note}_' if note else ''}\n\n"
                f"📊 **Umumiy statistika:**\n"
                f"Keladiganlar: {yes_cnt} ta javob ({total_guests} kishi) | Bora olmaydi: {no_cnt}\n\n"
                f"{summary_block}"
            ),
            parse_mode="Markdown",
        )
    except Exception:
        pass

    await state.clear()
    await message.answer("✅ Javobingiz to‘y egalariga yuborildi. Rahmat!", reply_markup=main_menu_kb())


@dp.callback_query(F.data.startswith("rsvp_no:"))
async def cb_rsvp_no(callback: CallbackQuery, state: FSMContext):
    rsvp_id = callback.data.split(":", 1)[1]
    ev = db_get_wedding_event(rsvp_id)
    if not ev:
        await callback.answer("Taklif topilmadi", show_alert=True)
        return
    await state.set_state(RsvpState.entering_decline_note)
    await state.update_data(rsvp_id=rsvp_id)
    await callback.message.edit_text(
        "Tushunarli. Qisqa uzr yoki tilak yozib qoldirishingiz mumkin (yoki *Yo‘q* deb yozing):",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(RsvpState.entering_decline_note)
async def msg_rsvp_no_details(message: Message, state: FSMContext):
    data = await state.get_data()
    rsvp_id = data["rsvp_id"]
    ev = db_get_wedding_event(rsvp_id)
    if not ev:
        await state.clear()
        return

    txt = message.text.strip()
    note = None if txt.lower() in {"yo'q", "yoq", "no", "-"} else txt
    guest_name = message.from_user.full_name or "Mehmon"
    guest_user = f"@{message.from_user.username}" if message.from_user.username else None

    db_add_rsvp(rsvp_id, guest_name, guest_user, attending=0, guests_count=0, note=note)
    yes_cnt, total_guests, no_cnt, _ = db_get_rsvp_summary(rsvp_id)

    try:
        await bot.send_message(
            chat_id=ev["creator_id"],
            text=(
                f"📩 **RSVP javobi (Bora olmaydi)**\n"
                f"Mehmon: **{guest_name}**\n"
                f"{f'Sabab/tilak: _{note}_' if note else ''}\n\n"
                f"📊 Keladiganlar: {yes_cnt} ta javob ({total_guests} kishi) | Bora olmaydi: {no_cnt}"
            ),
            parse_mode="Markdown",
        )
    except Exception:
        pass

    await state.clear()
    await message.answer("Javobingiz yuborildi. Sog‘-salomat bo‘ling!", reply_markup=main_menu_kb())


# ==========================================
# 2. QIZLARNI UCHRASHUVGA TAYYORLASH
# ==========================================
@dp.callback_query(F.data == "menu_date")
async def cb_date_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(DatePrepState.choosing_type)
    await callback.message.edit_text(
        "✨ **Uchrashuvga tayyorgarlik (AI Stilist)**\n\nUchrashuv qayerda yoki qanday formatda o‘tadi?",
        reply_markup=date_types_kb(),
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.callback_query(DatePrepState.choosing_type, F.data.startswith("dtype_"))
async def cb_date_type(callback: CallbackQuery, state: FSMContext):
    dtype_map = {
        "dtype_cafe": "Kafe / Qahvaxona",
        "dtype_resto": "Restoran / Kechki ovqat",
        "dtype_walk": "Kino / Sayr",
        "dtype_first": "Birinchi uchrashuv",
    }
    dtype_label = dtype_map.get(callback.data, "Uchrashuv")
    await state.update_data(dtype_label=dtype_label)
    await state.set_state(DatePrepState.entering_details)
    await callback.message.edit_text(
        f"Tanlandi: **{dtype_label}**\n\n"
        "Fasl/ob-havo, kunning qaysi qismi va qanday kayfiyat yaratmoqchiligingizni yozing:",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(DatePrepState.entering_details)
async def msg_date_details(message: Message, state: FSMContext):
    data = await state.get_data()
    dtype_label = data.get("dtype_label", "Uchrashuv")
    details = message.text.strip()

    wait_msg = await message.answer("💄 Shaxsiy stilist obraz va tavsiyalar tayyorlamoqda...")

    prompt = (
        f"Sen zamonaviy va didli ayollar stilisti hamda maslahatchisisan. "
        f"Qizni '{dtype_label}' uchrashuviga tayyorla. Qo'shimcha ma'lumot: {details}. "
        f"Javobni o'zbek tilida, chiroyli strukturalangan holda ber:\n"
        f"1. Kiyim uslubi va siluet (obraz)\n"
        f"2. Tavsiya etiladigan ranglar uyg'unligi\n"
        f"3. Poyabzal, sumka va aksessuarlar\n"
        f"4. Soch turmagi va yengil/tabiiy pardoz g'oyasi\n"
        f"5. Uchrashuvdan 1-2 soat oldin qisqa tayyorgarlik chek-listi va o'ziga ishonch bag'ishlovchi maslahat."
    )
    try:
        advice = await ask_gemini(prompt)
        await state.set_state(DatePrepState.waiting_photo_or_done)
        await wait_msg.edit_text(
            f"{advice}\n\n"
            "📸 *Ixtiyoriy:* Kiyimingiz yoki ko‘rinishingiz rasmini yuborsangiz, tahlil qilib beraman!",
            reply_markup=date_finish_kb(),
            parse_mode="Markdown",
        )
    except Exception as e:
        await wait_msg.edit_text(f"❌ Xatolik yuz berdi: {e}", reply_markup=main_menu_kb())
        await state.clear()


@dp.message(DatePrepState.waiting_photo_or_done, F.photo)
async def msg_date_photo_review(message: Message, state: FSMContext):
    data = await state.get_data()
    dtype_label = data.get("dtype_label", "Uchrashuv")

    wait_msg = await message.answer("🔍 Rasm tahlil qilinmoqda...")
    try:
        photo = message.photo[-1]
        file_io = io.BytesIO()
        await bot.download(photo, destination=file_io)
        img_bytes = file_io.getvalue()

        prompt = (
            f"Sen didli va muloyim ayollar stilistisan. Rasmga qarab, uchrashuv turi ('{dtype_label}') "
            f"uchun kiyim/ko'rinish qanchalik mos kelishini bahola. "
            f"Qisqa va foydali qilib: nima juda yaxshi turganini, qanday aksessuar/poyabzal/detal "
            f"obrazni yanada mukammal qilishini o'zbek tilida yoz."
        )
        review = await ask_gemini(prompt, image_bytes=img_bytes)
        await wait_msg.edit_text(
            f"✨ **Obraz tahlili:**\n\n{review}",
            reply_markup=date_finish_kb(),
            parse_mode="Markdown",
        )
    except Exception as e:
        await wait_msg.edit_text(f"❌ Rasmni tahlil qilishda xatolik: {e}", reply_markup=date_finish_kb())


# ==========================================
# 3. UCHRASHUVGA CHAQIRISH (INTERAKTIV SILKA)
# ==========================================
@dp.callback_query(F.data == "menu_invite")
async def cb_invite_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(InviteCreateState.entering_title)
    await callback.message.edit_text(
        "💌 **Uchrashuvga taklif havolasi yaratish**\n\n"
        "Taklif xabarini yozing.\nMasalan: *Birga qahva ichib, chiroyli suhbatlashsak nima deysiz?*",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(InviteCreateState.entering_title)
async def msg_invite_title(message: Message, state: FSMContext):
    await state.update_data(title=message.text.strip())
    await state.set_state(InviteCreateState.entering_places)
    await message.answer("Joy variantlarini vergul bilan yozing:\n*Bon Kafe, Sayilgoh, Silk Road Restoran*")


@dp.message(InviteCreateState.entering_places)
async def msg_invite_places(message: Message, state: FSMContext):
    places = [x.strip() for x in message.text.split(",") if x.strip()] or ["Kafe", "Sayr", "Restoran"]
    await state.update_data(places=places)
    await state.set_state(InviteCreateState.entering_days)
    await message.answer("Qulay kunlarni vergul bilan yozing:\n*Ertaga, 2026-12-06, Yakshanba*")


@dp.message(InviteCreateState.entering_days)
async def msg_invite_days(message: Message, state: FSMContext):
    days = [x.strip() for x in message.text.split(",") if x.strip()] or ["Ertaga", "Shanba", "Yakshanba"]
    await state.update_data(days=days)
    await state.set_state(InviteCreateState.entering_times)
    await message.answer("Qulay vaqtlarni vergul bilan yozing:\n*15:00, 17:30, 19:00*")


@dp.message(InviteCreateState.entering_times)
async def msg_invite_times(message: Message, state: FSMContext):
    times = [x.strip() for x in message.text.split(",") if x.strip()] or ["15:00", "17:00", "19:00"]
    data = await state.get_data()
    invite_id = secrets.token_urlsafe(5)
    me = await bot.get_me()

    db_create_date_invite(
        {
            "invite_id": invite_id,
            "creator_id": message.from_user.id,
            "title": data.get("title", "Sizni uchrashuvga taklif etaman!"),
            "places": data.get("places", []),
            "days": data.get("days", []),
            "times": times,
        }
    )

    invite_link = f"https://t.me/{me.username}?start=inv_{invite_id}"
    await state.clear()
    await message.answer(
        f"✅ **Taklif havolasi tayyor!**\n\n"
        f"Ushbu havolani yuboring — qiz o‘ziga qulay joy, kun va vaqtni o‘zi tanlaydi:\n\n"
        f"`{invite_link}`",
        reply_markup=main_menu_kb(),
        parse_mode="Markdown",
    )


@dp.callback_query(F.data.startswith("ip:"))
async def cb_pick_place(callback: CallbackQuery):
    _, invite_id, idx_str = callback.data.split(":", 2)
    inv = db_get_date_invite(invite_id)
    if not inv:
        await callback.answer("Taklif topilmadi", show_alert=True)
        return
    idx = int(idx_str)
    if 0 <= idx < len(inv["places"]):
        place = inv["places"][idx]
        db_update_date_invite(invite_id, selected_place=place)
        inv["selected_place"] = place
    await callback.message.edit_text(
        format_invite_text(inv),
        reply_markup=build_invite_picker_kb(invite_id),
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("id:"))
async def cb_pick_day(callback: CallbackQuery):
    _, invite_id, idx_str = callback.data.split(":", 2)
    inv = db_get_date_invite(invite_id)
    if not inv:
        await callback.answer("Taklif topilmadi", show_alert=True)
        return
    idx = int(idx_str)
    if 0 <= idx < len(inv["days"]):
        day = inv["days"][idx]
        db_update_date_invite(invite_id, selected_day=day)
        inv["selected_day"] = day
    await callback.message.edit_text(
        format_invite_text(inv),
        reply_markup=build_invite_picker_kb(invite_id),
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("it:"))
async def cb_pick_time(callback: CallbackQuery):
    _, invite_id, idx_str = callback.data.split(":", 2)
    inv = db_get_date_invite(invite_id)
    if not inv:
        await callback.answer("Taklif topilmadi", show_alert=True)
        return
    idx = int(idx_str)
    if 0 <= idx < len(inv["times"]):
        tm = inv["times"][idx]
        db_update_date_invite(invite_id, selected_time=tm)
        inv["selected_time"] = tm
    await callback.message.edit_text(
        format_invite_text(inv),
        reply_markup=build_invite_picker_kb(invite_id),
        parse_mode="Markdown",
    )
    await callback.answer()


# O'z joy variantini yozish
@dp.callback_query(F.data.startswith("icp:"))
async def cb_custom_place_start(callback: CallbackQuery, state: FSMContext):
    invite_id = callback.data.split(":", 1)[1]
    await state.set_state(InviteGuestCustomState.entering_custom_place)
    await state.update_data(invite_id=invite_id)
    await callback.message.answer("📍 O‘zingizga yoqqan joy nomini yozing:")
    await callback.answer()


@dp.message(InviteGuestCustomState.entering_custom_place)
async def msg_custom_place(message: Message, state: FSMContext):
    data = await state.get_data()
    invite_id = data["invite_id"]
    place = message.text.strip()
    db_update_date_invite(invite_id, selected_place=place)
    inv = db_get_date_invite(invite_id)
    await state.clear()
    if inv:
        await message.answer(
            format_invite_text(inv),
            reply_markup=build_invite_picker_kb(invite_id),
            parse_mode="Markdown",
        )


# O'z vaqtini yozish
@dp.callback_query(F.data.startswith("ict:"))
async def cb_custom_time_start(callback: CallbackQuery, state: FSMContext):
    invite_id = callback.data.split(":", 1)[1]
    await state.set_state(InviteGuestCustomState.entering_custom_time)
    await state.update_data(invite_id=invite_id)
    await callback.message.answer("🕒 O‘zingizga qulay soatni yozing (masalan: *18:30*):", parse_mode="Markdown")
    await callback.answer()


@dp.message(InviteGuestCustomState.entering_custom_time)
async def msg_custom_time(message: Message, state: FSMContext):
    data = await state.get_data()
    invite_id = data["invite_id"]
    tm = message.text.strip()
    db_update_date_invite(invite_id, selected_time=tm)
    inv = db_get_date_invite(invite_id)
    await state.clear()
    if inv:
        await message.answer(
            format_invite_text(inv),
            reply_markup=build_invite_picker_kb(invite_id),
            parse_mode="Markdown",
        )


# Boshqa kunga ko'chirish taklifi
@dp.callback_query(F.data.startswith("iresch:"))
async def cb_reschedule_start(callback: CallbackQuery, state: FSMContext):
    invite_id = callback.data.split(":", 1)[1]
    await state.set_state(InviteGuestCustomState.entering_reschedule)
    await state.update_data(invite_id=invite_id)
    await callback.message.answer(
        "📅 Qaysi kunga va qaysi vaqtga ko‘chirish qulayligini yozing (masalan: *Yakshanba, soat 16:00*):",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(InviteGuestCustomState.entering_reschedule)
async def msg_reschedule(message: Message, state: FSMContext):
    data = await state.get_data()
    invite_id = data["invite_id"]
    inv = db_get_date_invite(invite_id)
    proposal = message.text.strip()
    await state.clear()

    if not inv:
        return

    guest_name = message.from_user.full_name or "Foydalanuvchi"
    try:
        await bot.send_message(
            chat_id=inv["creator_id"],
            text=(
                f"🔄 **Uchrashuv vaqtini ko‘chirish taklifi**\n"
                f"Foydalanuvchi: **{guest_name}**\n"
                f"Taklif etilgan yangi vaqt: **{proposal}**"
            ),
            parse_mode="Markdown",
        )
    except Exception:
        pass

    await message.answer("Taklifingiz yuborildi! Javobni kutamiz.", reply_markup=main_menu_kb())


# Yakuniy tasdiqlash + Avtomatik Stilist + 2 soat oldin eslatma
@dp.callback_query(F.data.startswith("iconfirm:"))
async def cb_confirm_invite(callback: CallbackQuery):
    invite_id = callback.data.split(":", 1)[1]
    inv = db_get_date_invite(invite_id)
    if not inv:
        await callback.answer("Taklif topilmadi", show_alert=True)
        return

    place = inv.get("selected_place")
    day = inv.get("selected_day")
    tm = inv.get("selected_time")
    if not (place and day and tm):
        await callback.answer("Avval joy, kun va vaqtning barchasini tanlang!", show_alert=True)
        return

    db_update_date_invite(invite_id, status="confirmed")
    guest_name = callback.from_user.full_name or "Foydalanuvchi"
    guest_user = f"@{callback.from_user.username}" if callback.from_user.username else "username yo‘q"

    # Eslatma rejalashtirish (agar aniq sana/vaqt aniqlansa)
    rem_dt = parse_reminder_datetime(day, tm)
    if rem_dt:
        db_add_reminder(
            user_id=callback.from_user.id,
            partner_id=inv["creator_id"],
            message_text=(
                f"⏰ **Eslatma!** Uchrashuvga taxminan 2 soat qoldi.\n"
                f"📍 Joy: **{place}**\n"
                f"📅 Kun: **{day}** | ⏰ Vaqt: **{tm}**"
            ),
            remind_at=rem_dt,
        )

    # Yaratuvchiga xabar
    try:
        await bot.send_message(
            chat_id=inv["creator_id"],
            text=(
                f"🎉 **Uchrashuv tanlovi tasdiqlandi!**\n\n"
                f"👤 Javob bergan: **{guest_name}** ({guest_user})\n"
                f"📍 Joy: **{place}**\n"
                f"📅 Kun: **{day}**\n"
                f"⏰ Vaqt: **{tm}**"
            ),
            parse_mode="Markdown",
        )
    except Exception:
        pass

    await callback.message.edit_text(
        f"💖 **Tanlovingiz yuborildi!**\n\n"
        f"📍 Joy: **{place}**\n"
        f"📅 Kun: **{day}**\n"
        f"⏰ Vaqt: **{tm}**\n\n"
        f"✨ Shu joy va vaqtga mos shaxsiy obraz tavsiyasini ham tayyorlayapman...",
        parse_mode="Markdown",
    )
    await callback.answer("Tasdiqlandi!")

    try:
        stylist_tip = await generate_auto_stylist_tip(place, day, tm)
        await callback.message.answer(
            f"💄 **Avtomatik Stilist Tavsiyasi ({place}):**\n\n{stylist_tip}",
            reply_markup=main_menu_kb(),
            parse_mode="Markdown",
        )
    except Exception:
        await callback.message.answer("Asosiy menyu:", reply_markup=main_menu_kb())


async def main() -> None:
    init_db()
    asyncio.create_task(reminder_worker())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())