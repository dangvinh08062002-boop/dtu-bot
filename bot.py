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
TOKEN = os.getenv("TELEGRAM_TOKEN", "DIEN_TOKEN_CUA_BAN_VAO_DAY")
SEMESTER_ID = "96"
YEAR_ID = "94"
REGISTER_URL = f"https://mydtu.duytan.edu.vn/sites/index.aspx?p=home_registeredall&semesterid={SEMESTER_ID}&yearid={YEAR_ID}"
DB_FILE = "bot_data.json"
CHECK_INTERVAL = 120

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
        await query.edit_message_text("👨🏫 Nhập **Mã môn** bạn muốn theo dõi Giảng viên (ví dụ: `ACC201`):", parse_mode="Markdown")
    elif data == "menu_track_mon":
        context.user_data["mode"] = "track_mon"
        await query.edit_message_text("📚 Nhập **Mã môn** (ví dụ: `ACC201`) hoặc **Mã lớp chi tiết** (ví dụ: `ACC201202602003`):", parse_mode="Markdown")
    elif data == "menu_room":
        context.user_data["mode"] = "room"
        await query.edit_message_text("🏫 Nhập **Mã môn** bạn muốn nhận báo cáo Phòng học / Online lúc 20:00 mỗi tối (ví dụ: `ACC201`):", parse_mode="Markdown")
    elif data == "menu_cancel":
        kb = [
            [InlineKeyboardButton("Hủy Theo dõi Giảng viên", callback_data="cancel_gv")],
            [InlineKeyboardButton("Hủy Theo dõi Môn học", callback_data="cancel_mon")],
            [InlineKeyboardButton("Hủy Thông báo Phòng/Online", callback_data="cancel_room")],
            [InlineKeyboardButton("❌ Hủy TẤT CẢ", callback_data="cancel_all")],
            [InlineKeyboardButton("⬅️ Quay lại", callback_data="back_home")],
        ]
        await query.edit_message_text("Bạn muốn hủy mục theo dõi nào?", reply_markup=InlineKeyboardMarkup(kb))
    elif data == "back_home":
        await start(update, context)

    elif data.startswith("cancel_"):
        if data == "cancel_gv":
            db["track_gv"].pop(chat_id, None)
            msg = "✅ Đã hủy tất cả theo dõi Giảng viên."
        elif data == "cancel_mon":
            db["track_mon"].pop(chat_id, None)
            msg = "✅ Đã hủy tất cả theo dõi Môn học."
        elif data == "cancel_room":
            db["track_room"].pop(chat_id, None)
            msg = "✅ Đã hủy thông báo Phòng học/Online 20:00."
        else:
            db["track_gv"].pop(chat_id, None)
            db["track_mon"].pop(chat_id, None)
            db["track_room"].pop(chat_id, None)
            msg = "✅ Đã hủy TẤT CẢ các lệnh theo dõi."
        save_db(db)
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Menu chính", callback_data="back_home")]]))

    elif data.startswith("chk_gv|"):
        _, cid, gv_idx = data.split("|")
        classes = parse_course_classes(cid)
        gvs = sorted(list({c["giang_vien"] for c in classes}))
        chosen_gv = gvs[int(gv_idx)]
        matched = [c for c in classes if c["giang_vien"] == chosen_gv]

        lines = [f"📋 **Kết quả cho GV: {chosen_gv}**\n(Bấm vào mã lớp để tự động copy)\n"]
        for c in matched:
            lines.append(
                f"• Lớp: **{c['ten_lop']}**\n"
                f"  Mã ĐK: `{c['ma_dk']}`\n"
                f"  Còn lại: **{c['so_cho_raw']}** chỗ\n"
                f"  Phòng/ĐĐ: {c['phong']} ({c['dia_diem']})\n"
            )
        await query.edit_message_text(
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=register_keyboard()
        )

    elif data.startswith("trk_gv|"):
        _, cid, course_code, gv_idx = data.split("|")
        classes = parse_course_classes(cid)
        gvs = sorted(list({c["giang_vien"] for c in classes}))
        chosen_gv = gvs[int(gv_idx)]
        last_state = {c["ma_dk"]: c["so_cho"] for c in classes if c["giang_vien"] == chosen_gv}

        db["track_gv"].setdefault(chat_id, [])
        db["track_gv"][chat_id] = [x for x in db["track_gv"][chat_id] if not (x["course"] == course_code and x["gv"] == chosen_gv)]
        db["track_gv"][chat_id].append({
            "course": course_code,
            "course_id": cid,
            "gv": chosen_gv,
            "last_state": last_state
        })
        save_db(db)
        await query.edit_message_text(
            f"✅ Đang **Theo dõi Giảng viên**\n• Môn: `{course_code}`\n• GV: **{chosen_gv}**\n\n"
            f"Chỉ cần số chỗ tăng/giảm, bot sẽ báo ngay cho bạn!",
            parse_mode="Markdown",
            reply_markup=register_keyboard()
        )

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get("mode")
    if not mode:
        await start(update, context)
        return

    raw_input = normalize_code(update.message.text)
    chat_id = str(update.message.chat_id)
    db = load_db()

    msg_wait = await update.message.reply_text("⏳ Đang lấy dữ liệu từ hệ thống DTU...")
    cid = get_course_id(raw_input, db)
    if not cid:
        await msg_wait.edit_text(f"❌ Không tìm thấy môn `{raw_input}` trên hệ thống DTU. Vui lòng kiểm tra lại mã môn!", parse_mode="Markdown")
        return

    classes = parse_course_classes(cid)
    if not classes:
        await msg_wait.edit_text(f"⚠️ Môn `{raw_input}` hiện chưa có lịch lớp học trong học kỳ này.", parse_mode="Markdown")
        return

    gvs = sorted(list({c["giang_vien"] for c in classes}))

    if mode == "check":
        kb = [[InlineKeyboardButton(gv, callback_data=f"chk_gv|{cid}|{i}")] for i, gv in enumerate(gvs)]
        await msg_wait.edit_text(f"👨🏫 Chọn Giảng viên môn `{raw_input}` để xem số chỗ:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    elif mode == "track_gv":
        kb = [[InlineKeyboardButton(gv, callback_data=f"trk_gv|{cid}|{raw_input}|{i}")] for i, gv in enumerate(gvs)]
        await msg_wait.edit_text(f"👀 Chọn Giảng viên môn `{raw_input}` bạn muốn **theo dõi liên tục**:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    elif mode == "track_mon":
        filter_lop = raw_input if len(raw_input) > 7 else None
        base_course = re.match(r"([A-Z]{2,5}\d{3})", raw_input).group(1) if filter_lop else raw_input
        if filter_lop:
            last_state = {c["ma_dk"]: c["so_cho"] for c in classes if normalize_code(c["ma_dk"]) == filter_lop}
        else:
            last_state = {c["ma_dk"]: c["so_cho"] for c in classes}

        db["track_mon"].setdefault(chat_id, [])
        db["track_mon"][chat_id].append({
            "course": base_course,
            "course_id": cid,
            "filter_lop": filter_lop,
            "last_state": last_state
        })
        save_db(db)
        await msg_wait.edit_text(
            f"✅ Đang **Theo dõi Môn học** `{raw_input}`.\n"
            f"(Nếu trùng với Giảng viên bạn đã theo dõi ở mục 2, bot sẽ ưu tiên báo mục 2 và bỏ qua lặp lại ở mục 3).",
            parse_mode="Markdown"
        )

    elif mode == "room":
        last_rooms = {c["ma_dk"]: f"{c['phong']} | {c['dia_diem']}" for c in classes}
        db["track_room"].setdefault(chat_id, [])
        db["track_room"][chat_id] = [x for x in db["track_room"][chat_id] if x["course"] != raw_input]
        db["track_room"][chat_id].append({
            "course": raw_input,
            "course_id": cid,
            "last_rooms": last_rooms
        })
        save_db(db)
        await msg_wait.edit_text(
            f"✅ Đã bật thông báo **Phòng học / Online** lúc **20:00 (GMT+7)** hàng ngày cho môn `{raw_input}`.\n"
            f"Nếu không có gì thay đổi, bot sẽ nhắn: *Yên tâm đi học nhé bạn*.",
            parse_mode="Markdown"
        )

    context.user_data["mode"] = None

# ================= TÁC VỤ CHẠY NGẦM (MỤC 2, 3, 4) =================
async def monitor_seats_job(context: ContextTypes.DEFAULT_TYPE):
    db = load_db()
    course_cache_now = {}

    def fetch_once(cid):
        if cid not in course_cache_now:
            course_cache_now[cid] = parse_course_classes(cid)
        return course_cache_now[cid]

    changed_db = False

    all_chats = set(list(db["track_gv"].keys()) + list(db["track_mon"].keys()))
    for chat_id in all_chats:
        notified_lops = set()

        for item in db["track_gv"].get(chat_id, []):
            classes = fetch_once(item["course_id"])
            for c in classes:
                if c["giang_vien"] != item["gv"]:
                    continue
                ma_dk = c["ma_dk"]
                old_cho = item["last_state"].get(ma_dk, c["so_cho"])
                new_cho = c["so_cho"]
                if new_cho != old_cho:
                    item["last_state"][ma_dk] = new_cho
                    notified_lops.add(ma_dk)
                    changed_db = True
                    diff = "TĂNG 🟢" if new_cho > old_cho else "GIẢM 🔴"
                    text = (
                        f"🔔 **[BIẾN ĐỘNG GIẢNG VIÊN - MỤC 2]**\n"
                        f"• Môn: `{item['course']}` | Lớp: **{c['ten_lop']}**\n"
                        f"• GV: **{item['gv']}**\n"
                        f"• Mã ĐK: `{ma_dk}`\n"
                        f"• Số chỗ: **{old_cho} ➡️ {new_cho}** ({diff})"
                    )
                    try:
                        await context.bot.send_message(chat_id=int(chat_id), text=text, parse_mode="Markdown", reply_markup=register_keyboard())
                    except Exception:
                        pass

        for item in db["track_mon"].get(chat_id, []):
            classes = fetch_once(item["course_id"])
            for c in classes:
                ma_dk = c["ma_dk"]
                if item.get("filter_lop") and normalize_code(ma_dk) != item["filter_lop"]:
                    continue
                old_cho = item["last_state"].get(ma_dk, c["so_cho"])
                new_cho = c["so_cho"]
                if new_cho != old_cho:
                    item["last_state"][ma_dk] = new_cho
                    changed_db = True
                    if ma_dk in notified_lops:
                        continue
                    diff = "TĂNG 🟢" if new_cho > old_cho else "GIẢM 🔴"
                    text = (
                        f"📢 **[BIẾN ĐỘNG MÔN HỌC - MỤC 3]**\n"
                        f"• Môn: `{item['course']}` | Lớp: **{c['ten_lop']}**\n"
                        f"• GV: {c['giang_vien']}\n"
                        f"• Mã ĐK: `{ma_dk}`\n"
                        f"• Số chỗ: **{old_cho} ➡️ {new_cho}** ({diff})"
                    )
                    try:
                        await context.bot.send_message(chat_id=int(chat_id), text=text, parse_mode="Markdown", reply_markup=register_keyboard())
                    except Exception:
                        pass

    if changed_db:
        save_db(db)

async def daily_room_check_job(context: ContextTypes.DEFAULT_TYPE):
    db = load_db()
    for chat_id, items in db.get("track_room", {}).items():
        changes = []
        for item in items:
            classes = parse_course_classes(item["course_id"])
            for c in classes:
                ma_dk = c["ma_dk"]
                new_info = f"{c['phong']} | {c['dia_diem']}"
                old_info = item["last_rooms"].get(ma_dk)
                if old_info and old_info != new_info:
                    changes.append(
                        f"• Lớp **{c['ten_lop']}** (`{ma_dk}`):\n"
                        f"  Cũ: {old_info}\n"
                        f"  Mới: **{new_info}**"
                    )
                    item["last_rooms"][ma_dk] = new_info
        if changes:
            text = "⚠️ **THÔNG BÁO THAY ĐỔI PHÒNG HỌC / ONLINE:**\n\n" + "\n\n".join(changes)
            save_db(db)
        else:
            text = "Yên tâm đi học nhé bạn 😊 (Không có thay đổi phòng học/online nào cho ngày mai)."
        try:
            await context.bot.send_message(chat_id=int(chat_id), text=text, parse_mode="Markdown")
        except Exception:
            pass

# ================= KHỞI ĐỘNG BOT =================
async def run_bot():
    app = Application.builder().token(TOKEN).connect_timeout(30).read_timeout(30).write_timeout(30).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.job_queue.run_repeating(monitor_seats_job, interval=CHECK_INTERVAL, first=15)

    vn_20h = datetime.time(hour=13, minute=0, second=0, tzinfo=datetime.timezone.utc)
    app.job_queue.run_daily(daily_room_check_job, time=vn_20h)

    print("Bot đã khởi động thành công!")
    await app.initialize()
    await app.start()
    await app.updater.start_polling()

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()

if __name__ == "__main__":
    threading.Thread(target=start_dummy_server, daemon=True).start()
    asyncio.run(run_bot())
