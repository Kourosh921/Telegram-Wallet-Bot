import logging
import os
import sqlite3
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from telegram import (
    Update, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove,
    InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters,
)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("wallet-bot")

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")
SUPPORT = os.getenv("SUPPORT_USERNAME", "example").strip().lstrip("@")
TRACKING = os.getenv("TRACKING_USERNAME", "example").strip().lstrip("@")
AMOUNT = os.getenv("PAYMENT_AMOUNT", "").strip()
CARD = os.getenv("CARD_NUMBER", "").strip()
CARDHOLDER = os.getenv("CARDHOLDER_NAME", "").strip()
DB_PATH = os.getenv("DATABASE_PATH", "bot_data.sqlite3")
PAYMENT_ENABLED = all((AMOUNT, CARD, CARDHOLDER))

MENU = ReplyKeyboardMarkup([
    [KeyboardButton("💎 فعال‌سازی ولت تلگرام")],
    [KeyboardButton("🎧 پشتیبانی"), KeyboardButton("📦 پیگیری")],
], resize_keyboard=True)
CONTACT = ReplyKeyboardMarkup(
    [[KeyboardButton("📱 اشتراک‌گذاری شماره خودم", request_contact=True)]],
    resize_keyboard=True, one_time_keyboard=True,
)
CHOICE = ReplyKeyboardMarkup([
    [KeyboardButton("👤 برای خودم"), KeyboardButton("👥 برای شخص دیگر")],
    [KeyboardButton("⬅️ بازگشت به منو")],
], resize_keyboard=True)


def connect():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
            phone TEXT, consent_at TEXT)""")
        c.execute("""CREATE TABLE IF NOT EXISTS orders(
            order_id TEXT PRIMARY KEY, user_id INTEGER, order_type TEXT,
            recipient TEXT, status TEXT, payment_status TEXT,
            receipt_file_id TEXT, created_at TEXT)""")


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def saved_user(uid):
    with connect() as c:
        return c.execute("SELECT phone FROM users WHERE user_id=?", (uid,)).fetchone()


def welcome():
    return (
        "به ربات ثبت درخواست خوش آمدید.\n\n"
        "این ربات مستقل و غیررسمی است و وابسته به تلگرام یا Telegram Wallet نیست. "
        "ثبت درخواست به معنی تضمین فعال‌سازی نیست. فقط از روش‌های رسمی تلگرام استفاده کنید."
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    row = saved_user(user.id)
    context.user_data.clear()
    if row and row["phone"]:
        await update.message.reply_text(welcome(), reply_markup=MENU)
        return
    await update.message.reply_text(
        "برای ادامه، با دکمه زیر شماره خودتان را از طریق قابلیت رسمی تلگرام بفرستید. "
        "شماره برای پیگیری درخواست ذخیره می‌شود و فقط مدیر ربات به آن دسترسی دارد. "
        "با ارسال شماره با این موضوع موافقت می‌کنید. برای حذف اطلاعات هر زمان /delete_my_data را بزنید.",
        reply_markup=CONTACT,
    )


async def contact_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    user = update.effective_user
    if not contact or contact.user_id != user.id:
        await update.message.reply_text("لطفاً فقط شماره خودتان را با دکمه رسمی تلگرام ارسال کنید.")
        return
    with connect() as c:
        c.execute("""INSERT INTO users VALUES(?,?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
            full_name=excluded.full_name, phone=excluded.phone, consent_at=excluded.consent_at""",
            (user.id, user.username or "", user.full_name, contact.phone_number, timestamp()))
    await update.message.reply_text(welcome(), reply_markup=MENU)


async def delete_data(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    with connect() as c:
        c.execute("DELETE FROM orders WHERE user_id=?", (uid,))
        c.execute("DELETE FROM users WHERE user_id=?", (uid,))
    context.user_data.clear()
    await update.message.reply_text("اطلاعات ذخیره‌شده این حساب از پایگاه داده ربات پاک شد.",
                                    reply_markup=ReplyKeyboardRemove())


async def send_admin_order(context, oid, user, kind, recipient, receipt_id):
    with connect() as c:
        row = c.execute("SELECT phone FROM users WHERE user_id=?", (user.id,)).fetchone()
    phone = row["phone"] if row else "ثبت نشده"
    username = "@" + user.username if user.username else "ندارد"
    caption = (
        "🆕 <b>درخواست جدید</b>\n"
        f"شناسه: <code>{oid}</code>\nنام: {user.full_name}\n"
        f"نام کاربری: {username}\nTelegram ID: <code>{user.id}</code>\n"
        f"شماره: <code>{phone}</code>\nنوع: {kind}\n"
        f"گیرنده: {recipient or 'خود کاربر'}\nوضعیت پرداخت: رسید دریافت شد"
    )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ تأیید پرداخت", callback_data=f"payok:{oid}"),
        InlineKeyboardButton("❌ رد پرداخت", callback_data=f"payno:{oid}"),
    ]])
    if receipt_id:
        await context.bot.send_photo(ADMIN_ID, receipt_id, caption=caption,
                                     parse_mode=ParseMode.HTML, reply_markup=kb)
    else:
        await context.bot.send_message(ADMIN_ID, caption, parse_mode=ParseMode.HTML,
                                       reply_markup=kb)


async def create_order(update, context, receipt_id=None):
    user = update.effective_user
    oid = uuid.uuid4().hex[:10].upper()
    kind = context.user_data.get("kind", "نامشخص")
    recipient = context.user_data.get("recipient")
    with connect() as c:
        c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)",
                  (oid, user.id, kind, recipient, "در انتظار بررسی",
                   "رسید ارسال شد" if receipt_id else "در انتظار پرداخت",
                   receipt_id, timestamp()))
    await send_admin_order(context, oid, user, kind, recipient, receipt_id)
    context.user_data.clear()
    await update.message.reply_text(
        f"درخواست ثبت شد. شناسه پیگیری: <code>{oid}</code>",
        parse_mode=ParseMode.HTML, reply_markup=MENU)


async def user_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user = update.effective_user
    if not saved_user(user.id):
        await msg.reply_text("ابتدا /start را بزنید و شماره خودتان را ثبت کنید.", reply_markup=CONTACT)
        return
    text = msg.text or ""
    step = context.user_data.get("step")

    if text == "⬅️ بازگشت به منو":
        context.user_data.clear()
        await msg.reply_text("منوی اصلی:", reply_markup=MENU)
    elif text == "💎 فعال‌سازی ولت تلگرام":
        context.user_data.clear()
        context.user_data["step"] = "choose"
        await msg.reply_text("درخواست برای چه کسی است؟", reply_markup=CHOICE)
    elif text == "👤 برای خودم" and step == "choose":
        context.user_data.update(step="confirm", kind="برای خودم")
        await msg.reply_text("درخواست برای حساب خودتان ثبت می‌شود. برای ادامه «تأیید درخواست» را بنویسید.",
            reply_markup=ReplyKeyboardMarkup([["تأیید درخواست"], ["⬅️ بازگشت به منو"]], resize_keyboard=True))
    elif text == "👥 برای شخص دیگر" and step == "choose":
        context.user_data["step"] = "recipient"
        await msg.reply_text("نام کاربری تلگرام گیرنده را با @ ارسال کنید.")
    elif step == "recipient":
        recipient = text.strip()
        if not recipient.startswith("@") or len(recipient) < 3:
            await msg.reply_text("نام کاربری معتبر را با @ بفرستید.")
            return
        context.user_data.update(step="confirm", kind="برای شخص دیگر", recipient=recipient)
        await msg.reply_text(f"درخواست برای آیدی {recipient} ثبت خواهد شد. برای ادامه «تأیید درخواست» را بنویسید.")
    elif text == "تأیید درخواست" and step == "confirm":
        if not PAYMENT_ENABLED:
            context.user_data.clear()
            await msg.reply_text(
                "این نسخه در حالت آزمایشی است و پرداخت هنوز فعال نشده. "
                "فعلاً هیچ مبلغی واریز نکنید؛ ابتدا اطلاعات واقعی، شرایط سرویس و حریم خصوصی باید بررسی شوند.",
                reply_markup=MENU)
            return
        context.user_data["step"] = "receipt"
        await msg.reply_text(
            f"مبلغ: {AMOUNT}\nشماره کارت: {CARD}\nبه نام: {CARDHOLDER}\n\n"
            "در صورت تمایل تصویر رسید را ارسال کنید. هرگز کد ورود، رمز یا عبارت بازیابی کیف پول را نفرستید.",
            reply_markup=ReplyKeyboardRemove())
    elif msg.photo and step == "receipt":
        await create_order(update, context, msg.photo[-1].file_id)
    elif text == "🎧 پشتیبانی":
        await msg.reply_text(f"پشتیبانی: https://t.me/{SUPPORT}", reply_markup=MENU)
    elif text == "📦 پیگیری":
        await msg.reply_text(f"پیگیری: https://t.me/{TRACKING}", reply_markup=MENU)
    else:
        await msg.reply_text("از دکمه‌های منو استفاده کنید.", reply_markup=MENU)


async def admin_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("دسترسی ندارید.", show_alert=True)
        return
    await q.answer()
    action, oid = q.data.split(":", 1)
    with connect() as c:
        order = c.execute("SELECT user_id FROM orders WHERE order_id=?", (oid,)).fetchone()
        if not order:
            await q.edit_message_caption(caption="درخواست پیدا نشد.")
            return
        if action == "payok":
            c.execute("UPDATE orders SET payment_status=? WHERE order_id=?", ("پرداخت تأیید شد", oid))
            note = f"پرداخت درخواست {oid} تأیید شد. نتیجه نهایی سرویس جداگانه بررسی می‌شود."
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("📦 تکمیل درخواست", callback_data=f"done:{oid}")]])
        elif action == "payno":
            c.execute("UPDATE orders SET payment_status=? WHERE order_id=?", ("پرداخت رد شد", oid))
            note, kb = f"پرداخت درخواست {oid} تأیید نشد. با پشتیبانی تماس بگیرید.", None
        else:
            c.execute("UPDATE orders SET status=? WHERE order_id=?", ("تکمیل شد", oid))
            note, kb = f"وضعیت درخواست {oid}: تکمیل شد. نتیجه را از مسیر رسمی سرویس بررسی کنید.", None
    await context.bot.send_message(order["user_id"], note)
    if action == "payok":
        await q.edit_message_reply_markup(reply_markup=kb)
    else:
        await q.edit_message_caption(caption=f"درخواست {oid}: {'تکمیل شد' if action == 'done' else 'پرداخت رد شد'}")


async def admin_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    with connect() as c:
        rows = c.execute("SELECT order_id,user_id,order_type,payment_status,status FROM orders ORDER BY created_at DESC LIMIT 20").fetchall()
    lines = ["📋 آخرین درخواست‌ها:"]
    lines += [f"{r['order_id']} | {r['user_id']} | {r['order_type']} | {r['payment_status']} | {r['status']}" for r in rows]
    await update.message.reply_text("\n".join(lines) if rows else "هنوز درخواستی ثبت نشده است.")


async def admin_customers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    with connect() as c:
        rows = c.execute("SELECT user_id,username,full_name,phone FROM users ORDER BY full_name LIMIT 50").fetchall()
    lines = ["👥 کاربران (اطلاعات خصوصی؛ فقط مدیر):"]
    lines += [f"{r['full_name']} | @{r['username'] or '-'} | ID:{r['user_id']} | {r['phone']}" for r in rows]
    await update.message.reply_text("\n".join(lines) if rows else "کاربری ثبت نشده است.")


def main():
    if not TOKEN or ADMIN_ID <= 0:
        raise SystemExit("Set BOT_TOKEN and numeric ADMIN_ID in .env")
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("delete_my_data", delete_data))
    app.add_handler(CommandHandler("admin_orders", admin_orders))
    app.add_handler(CommandHandler("admin_customers", admin_customers))
    app.add_handler(CallbackQueryHandler(admin_action, pattern=r"^(payok|payno|done):"))
    app.add_handler(MessageHandler(filters.CONTACT, contact_received))
    app.add_handler(MessageHandler(filters.PHOTO | filters.TEXT, user_messages))
    log.info("Starting bot. Payment enabled: %s", PAYMENT_ENABLED)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
