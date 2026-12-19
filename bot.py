import os
import re
import time
import json
import asyncio
import datetime
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from bs4 import BeautifulSoup
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# ================= CẤU HÌNH =================
# Token lấy từ biến môi trường TELEGRAM_TOKEN trên Render
TOKEN = os.getenv("TELEGRAM_TOKEN", "DIEN_TOKEN_CUA_BAN_VAO_DAY")
SEMESTER_ID = "96"
YEAR_ID = "94"
REGISTER_URL = f"https://mydtu.duytan.edu.vn/sites/index.aspx?p=home_registeredall&semesterid={SEMESTER_ID}&yearid={YEAR_ID}"
DB_FILE = "bot_data.json"
CHECK_INTERVAL = 120  # Kiểm tra thay đổi chỗ trống mỗi 120 giây (2 phút)

# ================= MÁY CHỦ WEB GIẢ LẬP CHO RENDER =================
def start_dummy_server():
    port = int(os.environ.get("PORT", 10000))
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Bot is running!")
        def log_message(self, format, *args):
            pass
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()

# ================= QUẢN LÝ DỮ LIỆU =================
def load_db():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "track_gv": {},
        "track_mon": {},
        "track_room": {},
        "cache_course": {
            "ACC201": "301"
        }
    }

def save_db(db):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)

# ================= CÀO DỮ LIỆU TỪ DTU =================
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7"
}

def normalize_code(code: str) -> str:
    return re.sub(r"\s+", "", code).upper()

def get_course_id(course_code: str, db: dict) -> str:
    code = normalize_code(course_code)
    m = re.match(r"([A-Z]{2,5})(\d{3})", code)
    if not m:
        return None
    discipline, num = m.group(1), m.group(2)
    base_code = f"{discipline}{num}"

    if base_code in db.get("cache_course", {}):
        print(f"[CACHE] Dùng courseid={db['cache_course'][base_code]} cho {base_code}")
        return db["cache_course"][base_code]

    urls = [
        f"https://courses.duytan.edu.vn/Modules/academicprogram/CourseResultSearch.aspx?discipline={discipline}&keyword1={num}&hocky={SEMESTER_ID}&t={int(time.time()*1000)}",
        f"https://courses.duytan.edu.vn/Modules/academicprogram/CourseResultSearch.aspx?keyword2={discipline}${num}&scope=1&hocky={SEMESTER_ID}&t={int(time.time()*1000)}",
        f"https://courses.duytan.edu.vn/Modules/academicprogram/CourseResultSearch.aspx?keyword2={base_code}&scope=1&hocky={SEMESTER_ID}&t={int(time.time()*1000)}",
    ]

    for url in urls:
        try:
            res = requests.get(url, headers=HEADERS, timeout=15)
            print(f"[SEARCH] {url} -> HTTP {res.status_code}, len={len(res.text)}")
            soup = BeautifulSoup(res.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "courseid=" in href.lower():
                    cid_match = re.search(r"courseid=(\d+)", href, re.IGNORECASE)
                    if cid_match:
                        cid = cid_match.group(1)
                        db.setdefault("cache_course", {})[base_code] = cid
                        save_db(db)
                        return cid
        except Exception as e:
            print(f"[ERROR SEARCH] {url}: {e}")
    return None

def parse_course_classes(course_id: str):
    url = (
        f"https://courses.duytan.edu.vn/Modules/academicprogram/CourseClassResult.aspx"
        f"?courseid={course_id}&semesterid={SEMESTER_ID}&timespan={SEMESTER_ID}&t={int(time.time()*1000)}"
    )
    classes = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        print(f"[CLASSES] {url} -> HTTP {res.status_code}, len={len(res.text)}")
        soup = BeautifulSoup(res.text, "html.parser")
        rows = soup.select("table.tb-calendar tbody tr.lop")
        for tr in rows:
            tds = tr.find_all("td")
            if len(tds) < 10:
                continue
            ten_lop = " ".join(tds[0].get_text().split())
            ma_dang_ky = " ".join(tds[1].get_text().split())
            so_cho_raw = " ".join(tds[3].get_text().split())
            so_cho = 0 if "hết chỗ" in so_cho_raw.lower() else (int(re.search(r"\d+", so_cho_raw).group()) if re.search(r"\d+", so_cho_raw) else 0)
            tuan_hoc = " ".join(tds[5].get_text().split())
            gio_hoc = " ".join(tds[6].get_text(" ", strip=True).split())
            phong = " / ".join([s.strip() for s in tds[7].stripped_strings])
            dia_diem = " / ".join([s.strip() for s in tds[8].stripped_strings])
            giang_vien = " ".join(tds[9].get_text().split())

            classes.append({
                "ten_lop": ten_lop,
                "ma_dk": ma_dang_ky,
                "so_cho": so_cho,
                "so_cho_raw": so_cho_raw,
                "tuan_hoc": tuan_hoc,
                "gio_hoc": gio_hoc,
                "phong": phong,
                "dia_diem": dia_diem,
                "giang_vien": giang_vien
            })
    except Exception as e:
        print(f"[ERROR CLASSES] course_id={course_id}: {e}")
    return classes

def register_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 ĐĂNG KÝ LỚP NGAY BÂY GIỜ", url=REGISTER_URL)]
    ])

# ================= MENU & XỬ LÝ LỆNH =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("1️⃣ Check số chỗ còn lại", callback_data="menu_check")],
        [InlineKeyboardButton("2️⃣ Theo dõi Giảng viên", callback_data="menu_track_gv")],
        [InlineKeyboardButton("3️⃣ Theo dõi Môn học", callback_data="menu_track_mon")],
        [InlineKeyboardButton("4️⃣ Đăng ký báo Phòng/Online (20:00)", callback_data="menu_room")],
        [InlineKeyboardButton("5️⃣ Hủy lệnh theo dõi", callback_data="menu_cancel")],
    ]
    text = (
        "👋 **Chào bạn! Bot Săn Tín Chỉ & Theo Dõi Lịch Học DTU sẵn sàng.**\n\n"
        "Chọn chức năng bên dưới:"
    )
    if update.message:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    chat_id = str(query.message.chat_id)
    db = load_db()

    if data == "menu_check":
        context.user_data["mode"] = "check"
        await query.edit_message_text("🔍 Nhập **Mã môn** (ví dụ: `ACC201` hoặc `CHI414`):", parse_mode="Markdown")
    elif data == "menu_track_gv":
        context.user_data["mode"] = "track_gv"
        await query.edit_message_text("👨‍🏫 Nhập **Mã môn** bạn muốn theo dõi Giảng viên (ví dụ: `ACC201`):", parse_mode="Markdown")
    elif data == "menu_track_mon":
        context.user_data["mode"] = "track_mon"
        await query.edit_message_text("📚 Nhập **Mã môn** (ví dụ: `ACC201`) hoặc **Mã lớp chi tiết** (ví dụ: `ACC201202602003`):", parse_mode="Markdown")
    elif data == "menu_room":
        context.user_data["mode"] = "room"
        await query.edit_message_text("🏫 Nhập **Mã môn** bạn muốn nhận báo cáo Phòng học / Online lúc 20:00 mỗi tối (ví dụ: `ACC201`):", parse_mode="Markdown")
    elif data == "menu_cancel":
        elif data == "menu_cancel":
        kb = [
            [InlineKeyboardButton("Hủy Theo dõi Giảng viên", callback_data="cancel_gv")],
            [InlineKeyboardButton("Hủy Theo dõi Môn học", callback_data="cancel_mon")],
            [InlineKeyboardButton("Hủy Thông báo Phòng/Online", callback_data="cancel_room")],
            [InlineKeyboardButton("❌ Hủy TẤT CẢ", callback_data="cancel_all")],
            [InlineKeyboardButton("⬅️ Quay lại", callback_data="back_home")],
        ]
        await query.edit_message_text("Bạn muốn hủy mục theo dõi nào?", reply_markup=InlineKeyboardMarkup(kb))
