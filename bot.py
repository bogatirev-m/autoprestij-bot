import re
import sqlite3
import threading
from datetime import datetime, timedelta

from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler

# ВСТАВЬТЕ СЮДА ВАШ АКТУАЛЬНЫЙ ТОКЕН ОТ @BotFather
TOKEN = "8972845479:AAH1ui-YcB1-WTaC-EIjMjYZ7fgjCBHNT84"
ADMIN_IDS = [8621244180, 740869889, 8983954588]
DB_FILE = "autoservice.db"

# ===================== БАЗА ДАННЫХ =====================
def get_conn():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS cars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vin TEXT UNIQUE,
            plate TEXT UNIQUE,
            plate_country TEXT DEFAULT 'РФ',
            brand TEXT DEFAULT '',
            model TEXT DEFAULT '',
            year INTEGER DEFAULT 0,
            client_name TEXT DEFAULT '',
            client_phone TEXT DEFAULT '',
            added_date TEXT DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            car_id INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
            date TEXT NOT NULL,
            mileage INTEGER NOT NULL,
            other_work TEXT DEFAULT '',
            total_amount REAL DEFAULT 0,
            master TEXT DEFAULT '',
            notes TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            car_info TEXT DEFAULT '',
            work TEXT DEFAULT '',
            client_name TEXT DEFAULT '',
            client_phone TEXT DEFAULT '',
            remind_at TEXT NOT NULL,
            sent INTEGER DEFAULT 0
        );
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(reminders)").fetchall()]
    if 'client_name' not in cols:
        conn.execute("ALTER TABLE reminders ADD COLUMN client_name TEXT DEFAULT ''")
    if 'client_phone' not in cols:
        conn.execute("ALTER TABLE reminders ADD COLUMN client_phone TEXT DEFAULT ''")
    conn.commit()
    conn.close()

init_db()

# ===================== КЛАВИАТУРЫ =====================
main_kb = ReplyKeyboardMarkup([
    ["🔍 Запросить историю"],
    ["ℹ️ О сервисе", "📞 Контакты"]
], resize_keyboard=True)

admin_kb = ReplyKeyboardMarkup([
    ["➕ Добавить автомобиль", "🔧 Добавить обслуживание"],
    ["📋 Все автомобили", "🔍 Найти авто"],
    ["✏️ Редактировать авто", "✏️ Редактировать обслуживание"],
    ["⏰ Напоминания", "📊 Статистика"],
    ["🗑 Удалить автомобиль", "💾 Экспорт базы"],
    ["📤 Экспорт CSV", "❌ Выйти из админки"]
], resize_keyboard=True)

cancel_kb = ReplyKeyboardMarkup([["❌ Отмена"]], resize_keyboard=True)

# ===================== СОСТОЯНИЯ =====================
(QUERY, CAR_VIN, CAR_PLATE, CAR_BRAND, CAR_MODEL, CAR_YEAR,
 CAR_NAME, CAR_PHONE, SVC_SELECT, SVC_DATE, SVC_MILEAGE, SVC_DETAILS,
 DEL_CAR, EDIT_SELECT_CAR, EDIT_SELECT_SVC, EDIT_ACTION, EDIT_FIELD,
 REM_SELECT, EDIT_CAR_SELECT, EDIT_CAR_FIELD) = range(20)

# ===================== ФУНКЦИИ =====================
def is_admin(uid): return uid in ADMIN_IDS

def plate_country(p):
    p = re.sub(r'\s+', '', p.upper())
    if re.match(r'^[АВЕКМНОРСТУХ]\d{3}[АВЕКМНОРСТУХ]{2}\d{2,3}$', p): return "РФ"
    if re.match(r'^\d{2}KG\d{3}[A-Z]{3}$', p): return "Киргизия"
    if re.match(r'^\d{2}[A-Z]{2}\d{3}$', p): return "Армения"
    return "РФ"

def normalize_phone(p):
    """Оставляем только цифры"""
    return re.sub(r'\D', '', p or '')

def find_car(q):
    q = re.sub(r'\s+', '', q.upper())
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM cars WHERE UPPER(REPLACE(vin,' ',''))=? OR UPPER(REPLACE(plate,' ',''))=?", (q,q))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None

def find_cars_by_name(q):
    """Пуленепробиваемый поиск: убираем всё, кроме букв и цифр, сравниваем в Python"""
    q_norm = re.sub(r'[^a-zа-яё0-9]', '', (q or '').strip().lower(), flags=re.IGNORECASE)
    if not q_norm:
        return []
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM cars ORDER BY id DESC")
    rows = cur.fetchall()
    conn.close()
    res = []
    for r in rows:
        r = dict(r)
        name_norm = re.sub(r'[^a-zа-яё0-9]', '', (r.get('client_name') or '').lower(), flags=re.IGNORECASE)
        if q_norm in name_norm:
            res.append(r)
    return res

def find_cars_by_phone(q):
    digits = normalize_phone(q)
    if not digits:
        return []
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM cars ORDER BY id DESC")
    rows = cur.fetchall()
    conn.close()
    res = []
    for r in rows:
        r = dict(r)
        if digits in normalize_phone(r.get('client_phone', '')):
            res.append(r)
    return res

def car_services(cid):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM services WHERE car_id=? ORDER BY date DESC", (cid,))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def all_cars():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM cars ORDER BY id DESC LIMIT 20")
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def car_by_id(cid):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM cars WHERE id=?", (cid,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None

def service_by_id(sid):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM services WHERE id=?", (sid,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None

def active_reminders():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM reminders WHERE sent=0 ORDER BY remind_at ASC")
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def fmt_services(rows):
    if not rows: return "📭 История обслуживания пуста"
    res = ""
    for s in rows:
        res += f"📅 <b>{s['date']}</b> | Пробег: <b>{s['mileage']:,}</b> км\n".replace(',',' ')
        if s['other_work']: res += f"🔧 <b>Работы:</b> {s['other_work']}\n"
        if s['master']: res += f"👨‍🔧 Мастер: <b>{s['master']}</b>\n"
        if s['total_amount']: res += f"💰 Сумма: <b>{s['total_amount']}</b> ₽\n"
        if s['notes']: res += f"📝 <i>Рекомендации: {s['notes']}</i>\n"
        res += "─" * 25 + "\n"
    return res

def format_remind_time(days: float) -> str:
    if days >= 1:
        if days == int(days): return f"{int(days)} дн."
        return f"{days} дн."
    total_min = int(days * 24 * 60)
    if total_min < 60: return f"{total_min} мин."
    h = total_min // 60
    m = total_min % 60
    if m: return f"{h} ч {m} мин."
    return f"{h} ч."

# ===================== ВОРКЕР НАПОМИНАНИЙ =====================
def reminder_worker():
    import time
    import httpx
    while True:
        try:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn = get_conn()
            cur = conn.cursor()
            cur.execute("SELECT * FROM reminders WHERE sent=0 AND remind_at <= ?", (now,))
            rows = cur.fetchall()
            for r in rows:
                r = dict(r)
                text = (
                    f"🔔 <b>Напоминание: позвонить клиенту</b>\n\n"
                    f"🚗 {r['car_info']}\n"
                    f"👤 Клиент: <b>{r.get('client_name') or '—'}</b>\n"
                    f"📞 Телефон: <b>{r.get('client_phone') or '—'}</b>\n"
                    f"🔧 Что делали: {r['work'] or '—'}\n\n"
                    f"Позвоните и спросите, всё ли в порядке."
                )
                for admin_id in ADMIN_IDS:
                    try:
                        httpx.post(
                            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                            json={"chat_id": admin_id, "text": text, "parse_mode": "HTML"},
                            timeout=10
                        )
                    except Exception as e:
                        print(f"Reminder send error: {e}")
                cur.execute("UPDATE reminders SET sent=1 WHERE id=?", (r['id'],))
            conn.commit()
            cur.close()
            conn.close()
        except Exception as e:
            print(f"Reminder worker error: {e}")
        time.sleep(30)

# ===================== ЕЖЕНЕДЕЛЬНЫЙ АВТОЭКСПОРТ =====================
def send_db_to_admins():
    """Отправляет файл базы всем админам"""
    import os
    import httpx
    if not os.path.exists(DB_FILE):
        print("Auto-export: файл базы не найден")
        return
    for admin_id in ADMIN_IDS:
        try:
            with open(DB_FILE, 'rb') as f:
                httpx.post(
                    f"https://api.telegram.org/bot{TOKEN}/sendDocument",
                    data={"chat_id": admin_id, "caption": "📦 Еженедельный автоэкспорт базы"},
                    files={"document": ("autoservice.db", f, "application/octet-stream")},
                    timeout=60
                )
        except Exception as e:
            print(f"Auto-export error for {admin_id}: {e}")

def weekly_export_worker():
    import time
    # Тестовый экспорт через 15 секунд после запуска
    time.sleep(15)
    try:
        send_db_to_admins()
        print("Auto-export: тестовый экспорт выполнен")
    except Exception as e:
        print(f"Auto-export test error: {e}")

    # Дальше — раз в 7 дней
    while True:
        time.sleep(7 * 24 * 60 * 60)
        try:
            send_db_to_admins()
            print("Auto-export: база отправлена админам")
        except Exception as e:
            print(f"Weekly export worker error: {e}")

# ===================== СТАРТ =====================
async def start(update, context):
    context.user_data.clear()
    kb = admin_kb if is_admin(update.effective_user.id) else main_kb
    await update.message.reply_text("👋 Вас приветствует Автопрестиж, Автосервис и Мойка", reply_markup=kb)

async def admin_cmd(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Доступ запрещён.")
        return
    await update.message.reply_text("🔐 Админ-панель", reply_markup=admin_kb)

# ===================== МЕНЮ =====================
async def menu_cars(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return
    cars = all_cars()
    if not cars:
        await update.message.reply_text("📭 База пуста.", reply_markup=admin_kb)
        return
    txt = "📋 <b>Автомобили:</b>\n\n"
    for i, c in enumerate(cars, 1):
        txt += (
            f"<b>{i}.</b> {c['brand']} {c['model']} | {c['plate']}\n"
            f"👤 {c.get('client_name') or '—'} | 📞 {c.get('client_phone') or '—'}\n"
        )
    txt += "\nОтправьте <b>цифру</b> — открою историю обслуживания этого авто."
    await update.message.reply_text(txt, parse_mode="HTML", reply_markup=admin_kb)
    context.user_data['cars_list'] = [c['id'] for c in cars]
    return QUERY

async def menu_about(update, context):
    context.user_data.clear()
    kb = admin_kb if is_admin(update.effective_user.id) else main_kb
    await update.message.reply_text(
        "🔧 <b>АвтоПрестиж</b>\n\n"
        "✅ Качественный ремонт и обслуживание\n"
        "✅ Оригинальные запчасти\n"
        "✅ Гарантия на все работы\n"
        "✅ Честные цены\n"
        "💦 Профессиональная автомойка",
        parse_mode="HTML",
        reply_markup=kb
    )

async def menu_contacts(update, context):
    context.user_data.clear()
    kb = admin_kb if is_admin(update.effective_user.id) else main_kb
    address_url = "https://yandex.ru/maps/?ll=150.800705,59.552484&z=17&pt=150.800705,59.552484"
    await update.message.reply_text(
        "📞 <b>Телефон:</b> +7 (922) 679-08-27\n"
        f"📍 <b>Адрес:</b> <a href='{address_url}'>г. Магадан, Марчеканский переулок, 2Б</a>\n"
        "🕐 <b>Режим работы:</b> Пн–Чт, Сб–Вс (Пятница — выходной)\n"
        "💬 <b>WhatsApp:</b> <a href='https://wa.me/79226790827'>Написать в WhatsApp</a>",
        parse_mode="HTML",
        reply_markup=kb,
        disable_web_page_preview=True
    )

async def menu_exit(update, context):
    context.user_data.clear()
    await update.message.reply_text("Вышли из админки.", reply_markup=main_kb)

# ===================== ЭКСПОРТ БАЗЫ =====================
async def export_db(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return
    import os
    if os.path.exists(DB_FILE):
        await update.message.reply_document(document=open(DB_FILE, 'rb'), filename="autoservice.db")
    else:
        await update.message.reply_text("❌ Файл базы не найден.")

# ===================== ЭКСПОРТ CSV =====================
async def export_csv(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return
    import csv
    import io
    import os

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM cars ORDER BY id ASC")
        cars = [dict(r) for r in cur.fetchall()]
    finally:
        cur.close()
        conn.close()

    if not cars:
        await update.message.reply_text("📭 База пуста — нечего экспортировать.", reply_markup=admin_kb)
        return

    buf = io.StringIO()
    buf.write('\ufeff')  # BOM для Excel
    writer = csv.writer(buf, delimiter=';')
    writer.writerow([
        "ID авто", "VIN", "Госномер", "Страна", "Марка", "Модель", "Год",
        "Клиент", "Телефон",
        "Дата обслуживания", "Пробег", "Работы", "Мастер", "Сумма", "Рекомендации"
    ])

    for c in cars:
        svcs = car_services(c['id'])
        if svcs:
            for s in svcs:
                writer.writerow([
                    c['id'], c['vin'], c['plate'], c['plate_country'],
                    c['brand'], c['model'], c['year'],
                    c.get('client_name') or '', c.get('client_phone') or '',
                    s['date'], s['mileage'], s['other_work'] or '',
                    s['master'] or '', s['total_amount'] or 0, s['notes'] or ''
                ])
        else:
            writer.writerow([
                c['id'], c['vin'], c['plate'], c['plate_country'],
                c['brand'], c['model'], c['year'],
                c.get('client_name') or '', c.get('client_phone') or '',
                "", "", "", "", "", ""
            ])

    data = buf.getvalue().encode('utf-8')
    bio = io.BytesIO(data)
    bio.name = "autoservice.csv"
    await update.message.reply_document(document=bio, filename="autoservice.csv", caption="📤 CSV-экспорт базы")

# ===================== СТАТИСТИКА =====================
async def stats_cmd(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) AS c FROM cars")
        cars_count = cur.fetchone()['c']

        cur.execute("SELECT COUNT(*) AS c, COALESCE(SUM(total_amount), 0) AS s FROM services")
        row = cur.fetchone()
        svc_count = row['c']
        svc_sum = row['s'] or 0

        month_prefix = datetime.now().strftime("%Y-%m")
        cur.execute("SELECT COUNT(*) AS c, COALESCE(SUM(total_amount), 0) AS s FROM services WHERE date LIKE ?", (month_prefix + "%",))
        row = cur.fetchone()
        month_count = row['c']
        month_sum = row['s'] or 0

        rems = active_reminders()
        rem_count = len(rems)
        next_rem = rems[0]['remind_at'] if rems else None
    finally:
        cur.close()
        conn.close()

    txt = "📊 <b>Статистика</b>\n\n"
    txt += f"🚗 Автомобилей в базе: <b>{cars_count}</b>\n"
    txt += f"🔧 Записей обслуживания: <b>{svc_count}</b>\n"
    txt += f"💰 Общая сумма: <b>{svc_sum:,.0f} ₽</b>\n\n".replace(',', ' ')
    txt += f"📅 За {month_prefix}: <b>{month_count}</b> обсл. на <b>{month_sum:,.0f} ₽</b>\n\n".replace(',', ' ')
    txt += f"⏰ Активных напоминаний: <b>{rem_count}</b>\n"
    if next_rem:
        txt += f"   ближайшее: <b>{next_rem}</b>\n"

    await update.message.reply_text(txt, parse_mode="HTML", reply_markup=admin_kb)

# ===================== ЗАПРОС ИСТОРИИ =====================
async def query_start(update, context):
    context.user_data.clear()
    if is_admin(update.effective_user.id):
        await update.message.reply_text(
            "Введите VIN, госномер, имя или телефон клиента:",
            reply_markup=cancel_kb
        )
    else:
        await update.message.reply_text("Введите VIN или госномер:", reply_markup=cancel_kb)
    return QUERY

def format_car_card(car, show_client=True):
    svc = car_services(car['id'])
    txt = f"🚗 <b>{car['brand']} {car['model']} ({car['year']})</b>\n📌 VIN: {car['vin']}\n📋 {car['plate']} ({car['plate_country']})\n"
    if show_client:
        txt += f"👤 Клиент: <b>{car.get('client_name') or '—'}</b>\n📞 Телефон: <b>{car.get('client_phone') or '—'}</b>\n"
    txt += f"\n{fmt_services(svc)}"
    return txt

async def query_process(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)

    text = update.message.text.strip()
    uid = update.effective_user.id
    admin = is_admin(uid)

    if admin and text.isdigit():
        list_key = None
        if 'cars_list' in context.user_data:
            list_key = 'cars_list'
        elif 'search_list' in context.user_data:
            list_key = 'search_list'
        if list_key:
            lst = context.user_data[list_key]
            idx = int(text)
            if 1 <= idx <= len(lst):
                car = car_by_id(lst[idx - 1])
                if car:
                    await update.message.reply_text(
                        format_car_card(car, show_client=True),
                        parse_mode="HTML",
                        reply_markup=admin_kb
                    )
                    context.user_data.pop(list_key, None)
                    return ConversationHandler.END

    car = find_car(text)
    if car:
        await update.message.reply_text(
            format_car_card(car, show_client=admin),
            parse_mode="HTML",
            reply_markup=admin_kb if admin else main_kb
        )
        return ConversationHandler.END

    if admin:
        results = []
        if re.search(r'\d', text) and not re.search(r'[А-Яа-яA-Za-z]', text):
            results = find_cars_by_phone(text)
        else:
            results = find_cars_by_name(text)
            if not results:
                phone_results = find_cars_by_phone(text)
                if phone_results:
                    results = phone_results

        if results:
            if len(results) == 1:
                await update.message.reply_text(
                    format_car_card(results[0], show_client=True),
                    parse_mode="HTML",
                    reply_markup=admin_kb
                )
                return ConversationHandler.END
            txt = f"🔎 Найдено: <b>{len(results)}</b>\n\n"
            for i, c in enumerate(results, 1):
                txt += (
                    f"<b>{i}.</b> {c['brand']} {c['model']} | {c['plate']}\n"
                    f"👤 {c.get('client_name') or '—'} | 📞 {c.get('client_phone') or '—'}\n"
                )
            txt += "\nОтправьте <b>цифру</b> — открою историю."
            await update.message.reply_text(txt, parse_mode="HTML", reply_markup=cancel_kb)
            context.user_data['search_list'] = [c['id'] for c in results]
            return QUERY

    await update.message.reply_text("❌ Не найдено.", reply_markup=cancel_kb)
    return QUERY

# ===================== ДОБАВЛЕНИЕ АВТО =====================
async def car_start(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    await update.message.reply_text("VIN (17 символов):", reply_markup=cancel_kb)
    return CAR_VIN

async def car_vin(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    vin = re.sub(r'\s+', '', update.message.text.strip().upper())
    if len(vin) != 17:
        await update.message.reply_text("❌ Ровно 17 символов:")
        return CAR_VIN
    context.user_data['vin'] = vin
    await update.message.reply_text("Госномер:")
    return CAR_PLATE

async def car_plate(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    p = update.message.text.strip().upper()
    if not p:
        await update.message.reply_text("❌ Введите номер:")
        return CAR_PLATE
    context.user_data['plate'] = p
    context.user_data['pcountry'] = plate_country(p)
    await update.message.reply_text("Марка:")
    return CAR_BRAND

async def car_brand(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    context.user_data['brand'] = update.message.text.strip()
    await update.message.reply_text("Модель:")
    return CAR_MODEL

async def car_model(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    context.user_data['model'] = update.message.text.strip()
    await update.message.reply_text("Год выпуска:")
    return CAR_YEAR

async def car_year(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        y = int(update.message.text.strip())
        if y < 1900 or y > 2100: raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Год от 1900 до 2100:")
        return CAR_YEAR
    context.user_data['year'] = y
    await update.message.reply_text("Имя клиента:")
    return CAR_NAME

async def car_name(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    context.user_data['client_name'] = update.message.text.strip() or "—"
    await update.message.reply_text("Телефон:")
    return CAR_PHONE

async def car_phone(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    phone = update.message.text.strip() or "—"

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM cars WHERE vin=? OR plate=?", (context.user_data['vin'], context.user_data['plate']))
        if cur.fetchone():
            await update.message.reply_text("❌ Такой VIN или номер уже существует.", reply_markup=admin_kb)
            context.user_data.clear()
            return ConversationHandler.END

        cur.execute(
            "INSERT INTO cars (vin, plate, plate_country, brand, model, year, client_name, client_phone) VALUES (?,?,?,?,?,?,?,?)",
            (context.user_data['vin'], context.user_data['plate'], context.user_data['pcountry'],
             context.user_data['brand'], context.user_data['model'], context.user_data['year'],
             context.user_data['client_name'], phone)
        )
        conn.commit()
        await update.message.reply_text(
            f"✅ Автомобиль добавлен!\n🚗 {context.user_data['brand']} {context.user_data['model']}\n📌 {context.user_data['vin']}",
            reply_markup=admin_kb
        )
    except sqlite3.IntegrityError:
        await update.message.reply_text("❌ Такой VIN или номер уже существует.", reply_markup=admin_kb)
    except Exception as e:
        await update.message.reply_text("❌ Ошибка при сохранении.", reply_markup=admin_kb)
    finally:
        cur.close()
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END

# ===================== ДОБАВЛЕНИЕ ОБСЛУЖИВАНИЯ =====================
async def svc_start(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    cars = all_cars()
    if not cars:
        await update.message.reply_text("❌ Нет автомобилей.", reply_markup=admin_kb)
        return ConversationHandler.END
    txt = "Выберите ID авто:\n\n"
    for c in cars:
        txt += f"🆔 {c['id']} | {c['brand']} {c['model']} | {c['plate']}\n"
    await update.message.reply_text(txt, reply_markup=cancel_kb)
    return SVC_SELECT

async def svc_select(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        cid = int(update.message.text.strip().replace(" ", ""))
    except ValueError:
        await update.message.reply_text("❌ Введите число (ID авто):")
        return SVC_SELECT
    car = car_by_id(cid)
    if not car:
        await update.message.reply_text("❌ Автомобиль с таким ID не найден.")
        return SVC_SELECT
    context.user_data['car_id'] = cid
    context.user_data['car_info'] = f"{car['brand']} {car['model']} ({car['plate']})"
    context.user_data['client_name'] = car.get('client_name') or '—'
    context.user_data['client_phone'] = car.get('client_phone') or '—'
    await update.message.reply_text(f"🚗 {car['brand']} {car['model']}\n\nДата (ДД.ММ.ГГГГ):")
    return SVC_DATE

async def svc_date(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    raw = update.message.text.strip()
    for fmt in ["%d.%m.%Y", "%Y-%m-%d"]:
        try:
            d = datetime.strptime(raw, fmt)
            context.user_data['svc_date'] = d.strftime("%Y-%m-%d")
            await update.message.reply_text("Пробег (км):")
            return SVC_MILEAGE
        except ValueError:
            continue
    await update.message.reply_text("❌ Формат ДД.ММ.ГГГГ:")
    return SVC_DATE

async def svc_mileage(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        m = int(update.message.text.strip().replace(" ", ""))
    except ValueError:
        await update.message.reply_text("❌ Введите число (пробег):")
        return SVC_MILEAGE
    context.user_data['svc_mileage'] = m
    await update.message.reply_text(
        "Введите данные:\n\n"
        "работы=Замена масла, фильтры\n"
        "мастер=Иванов\n"
        "сумма=5000\n"
        "рекомендации=Проверить тормоза\n"
        "напомнить=15\n\n"
        "напомнить — через сколько дней напомнить (дробные можно, например 0.001 ≈ 1.5 мин). 0 или не указывать — без напоминания."
    )
    return SVC_DETAILS

async def svc_details(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    fields = {}
    for line in update.message.text.strip().split('\n'):
        if '=' in line:
            k, v = line.split('=', 1)
            k, v = k.strip().lower(), v.strip()
            if k in ('работы',): fields['work'] = v
            elif k == 'мастер': fields['master'] = v
            elif k == 'сумма':
                try: fields['sum'] = float(v)
                except: pass
            elif k == 'рекомендации': fields['notes'] = v
            elif k == 'напомнить':
                try: fields['remind'] = float(v.replace(',', '.'))
                except: pass

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO services (car_id, date, mileage, other_work, total_amount, master, notes) VALUES (?,?,?,?,?,?,?)",
            (context.user_data['car_id'], context.user_data['svc_date'], context.user_data['svc_mileage'],
             fields.get('work',''), fields.get('sum',0), fields.get('master',''), fields.get('notes',''))
        )

        remind_days = fields.get('remind', 0)
        remind_text = ""
        if remind_days and remind_days > 0:
            remind_dt = datetime.now() + timedelta(days=remind_days)
            cur.execute(
                "INSERT INTO reminders (car_info, work, client_name, client_phone, remind_at, sent) VALUES (?,?,?,?,?,0)",
                (context.user_data['car_info'], fields.get('work',''),
                 context.user_data.get('client_name', '—'),
                 context.user_data.get('client_phone', '—'),
                 remind_dt.strftime("%Y-%m-%d %H:%M:%S"))
            )
            remind_text = f"\n⏰ Напоминание через {format_remind_time(remind_days)}"

        conn.commit()
        await update.message.reply_text(
            f"✅ Обслуживание добавлено!\n🚗 {context.user_data['car_info']}\n📅 {context.user_data['svc_date']}{remind_text}",
            reply_markup=admin_kb
        )
    except Exception as e:
        conn.rollback()
        await update.message.reply_text("❌ Ошибка при сохранении.", reply_markup=admin_kb)
    finally:
        cur.close()
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END

# ===================== УДАЛЕНИЕ АВТО =====================
async def del_start(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    cars = all_cars()
    if not cars:
        await update.message.reply_text("📭 База пуста.", reply_markup=admin_kb)
        return ConversationHandler.END
    txt = "🗑 ID авто для удаления:\n\n"
    for c in cars:
        txt += f"🆔 {c['id']} | {c['brand']} {c['model']} | {c['plate']}\n"
    await update.message.reply_text(txt, reply_markup=cancel_kb)
    return DEL_CAR

async def del_confirm(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        cid = int(update.message.text.strip().replace(" ", ""))
    except ValueError:
        await update.message.reply_text("❌ Введите число (ID авто):")
        return DEL_CAR
    car = car_by_id(cid)
    if not car:
        await update.message.reply_text("❌ Автомобиль с таким ID не найден.")
        return DEL_CAR

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("DELETE FROM cars WHERE id=?", (cid,))
        conn.commit()
        await update.message.reply_text(f"✅ Удалён: {car['brand']} {car['model']}", reply_markup=admin_kb)
    except Exception as e:
        conn.rollback()
        await update.message.reply_text("❌ Ошибка при удалении.", reply_markup=admin_kb)
    finally:
        cur.close()
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END

# ===================== РЕДАКТИРОВАНИЕ АВТО =====================
async def edit_car_start(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    cars = all_cars()
    if not cars:
        await update.message.reply_text("❌ Нет автомобилей.", reply_markup=admin_kb)
        return ConversationHandler.END
    txt = "✏️ Выберите ID авто для редактирования:\n\n"
    for c in cars:
        txt += f"🆔 {c['id']} | {c['brand']} {c['model']} | {c['plate']}\n"
    await update.message.reply_text(txt, reply_markup=cancel_kb)
    return EDIT_CAR_SELECT

async def edit_car_select(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        cid = int(update.message.text.strip().replace(" ", ""))
    except ValueError:
        await update.message.reply_text("❌ Введите число (ID авто):")
        return EDIT_CAR_SELECT
    car = car_by_id(cid)
    if not car:
        await update.message.reply_text("❌ Автомобиль с таким ID не найден.")
        return EDIT_CAR_SELECT
    context.user_data['edit_car_id'] = cid
    context.user_data['edit_car'] = car
    txt = (
        f"🚗 <b>{car['brand']} {car['model']} ({car['year']})</b>\n\n"
        f"📌 VIN: <code>{car['vin']}</code>\n"
        f"📋 Госномер: <b>{car['plate']}</b> ({car['plate_country']})\n"
        f"🏷 Марка: <b>{car['brand'] or '—'}</b>\n"
        f"🚙 Модель: <b>{car['model'] or '—'}</b>\n"
        f"📅 Год: <b>{car['year'] or '—'}</b>\n"
        f"👤 Клиент: <b>{car.get('client_name') or '—'}</b>\n"
        f"📞 Телефон: <b>{car.get('client_phone') or '—'}</b>\n\n"
        f"Введите новые данные в формате Ключ=Значение (можно несколько строк):\n\n"
        f"<code>марка=Toyota\n"
        f"модель=Camry\n"
        f"год=2023\n"
        f"имя=Иван Иванов\n"
        f"телефон=79226790827\n"
        f"номер=А123БВ177\n"
        f"vin=XW8ZZZ61Z...</code>\n\n"
        f"Указывайте только то, что нужно изменить."
    )
    await update.message.reply_text(txt, parse_mode="HTML", reply_markup=cancel_kb)
    return EDIT_CAR_FIELD

async def edit_car_field(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    cid = context.user_data['edit_car_id']
    fields = {}
    for line in update.message.text.strip().split('\n'):
        if '=' in line:
            k, v = line.split('=', 1)
            k, v = k.strip().lower(), v.strip()
            if k == 'марка': fields['brand'] = v
            elif k == 'модель': fields['model'] = v
            elif k == 'год':
                try: fields['year'] = int(v)
                except: pass
            elif k == 'имя': fields['client_name'] = v
            elif k == 'телефон': fields['client_phone'] = v
            elif k == 'номер':
                fields['plate'] = v.upper()
                fields['plate_country'] = plate_country(v)
            elif k == 'vin': fields['vin'] = re.sub(r'\s+', '', v.upper())

    if not fields:
        await update.message.reply_text("❌ Не распознано ни одно поле. Попробуйте снова:")
        return EDIT_CAR_FIELD

    conn = get_conn()
    cur = conn.cursor()
    try:
        sets = []
        vals = []
        for k, v in fields.items():
            sets.append(f"{k}=?")
            vals.append(v)
        vals.append(cid)
        cur.execute(f"UPDATE cars SET {', '.join(sets)} WHERE id=?", vals)
        conn.commit()
        await update.message.reply_text(
            f"✅ Автомобиль #{cid} обновлён.\nИзменено полей: {len(fields)}",
            reply_markup=admin_kb
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        await update.message.reply_text("❌ Такой VIN или номер уже существует у другого авто.", reply_markup=admin_kb)
    except Exception:
        conn.rollback()
        await update.message.reply_text("❌ Ошибка при сохранении.", reply_markup=admin_kb)
    finally:
        cur.close()
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END

# ===================== РЕДАКТИРОВАНИЕ ОБСЛУЖИВАНИЯ =====================
async def edit_start(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    cars = all_cars()
    if not cars:
        await update.message.reply_text("❌ Нет автомобилей.", reply_markup=admin_kb)
        return ConversationHandler.END
    txt = "✏️ Выберите ID авто:\n\n"
    for c in cars:
        txt += f"🆔 {c['id']} | {c['brand']} {c['model']} | {c['plate']}\n"
    await update.message.reply_text(txt, reply_markup=cancel_kb)
    return EDIT_SELECT_CAR

async def edit_select_car(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        cid = int(update.message.text.strip().replace(" ", ""))
    except ValueError:
        await update.message.reply_text("❌ Введите число (ID авто):")
        return EDIT_SELECT_CAR
    car = car_by_id(cid)
    if not car:
        await update.message.reply_text("❌ Автомобиль с таким ID не найден.")
        return EDIT_SELECT_CAR
    svcs = car_services(cid)
    if not svcs:
        await update.message.reply_text("📭 У этого авто нет записей обслуживания.", reply_markup=admin_kb)
        context.user_data.clear()
        return ConversationHandler.END
    context.user_data['car_id'] = cid
    txt = f"🚗 {car['brand']} {car['model']} ({car['plate']})\n\n📋 Записи обслуживания:\n\n"
    for s in svcs:
        txt += f"🆔 {s['id']} | 📅 {s['date']} | Пробег: {s['mileage']} км\n"
        if s['other_work']: txt += f"    🔧 {s['other_work']}\n"
        txt += "\n"
    txt += "Введите ID записи для редактирования/удаления:"
    await update.message.reply_text(txt, reply_markup=cancel_kb)
    return EDIT_SELECT_SVC

async def edit_select_svc(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    try:
        sid = int(update.message.text.strip().replace(" ", ""))
    except ValueError:
        await update.message.reply_text("❌ Введите число (ID записи):")
        return EDIT_SELECT_SVC
    svc = service_by_id(sid)
    if not svc:
        await update.message.reply_text("❌ Запись с таким ID не найдена.")
        return EDIT_SELECT_SVC
    context.user_data['svc_id'] = sid
    context.user_data['svc'] = svc
    txt = (
        f"📋 <b>Запись #{sid}</b>\n\n"
        f"📅 Дата: <b>{svc['date']}</b>\n"
        f"🔢 Пробег: <b>{svc['mileage']} км</b>\n"
        f"🔧 Работы: <b>{svc['other_work'] or '—'}</b>\n"
        f"👨‍🔧 Мастер: <b>{svc['master'] or '—'}</b>\n"
        f"💰 Сумма: <b>{svc['total_amount'] or 0} ₽</b>\n"
        f"📝 Рекомендации: <b>{svc['notes'] or '—'}</b>\n\n"
        f"Что сделать?\n"
        f"1 — ✏️ Изменить запись\n"
        f"2 — 🗑 Удалить запись\n"
        f"0 — ❌ Отмена"
    )
    await update.message.reply_text(txt, parse_mode="HTML", reply_markup=cancel_kb)
    return EDIT_ACTION

async def edit_action(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    act = update.message.text.strip()
    if act == "0":
        return await cancel(update, context)
    if act == "2":
        sid = context.user_data['svc_id']
        conn = get_conn()
        cur = conn.cursor()
        try:
            cur.execute("DELETE FROM services WHERE id=?", (sid,))
            conn.commit()
            await update.message.reply_text(f"✅ Запись #{sid} удалена.", reply_markup=admin_kb)
        except Exception:
            conn.rollback()
            await update.message.reply_text("❌ Ошибка при удалении.", reply_markup=admin_kb)
        finally:
            cur.close()
            conn.close()
            context.user_data.clear()
        return ConversationHandler.END
    if act == "1":
        await update.message.reply_text(
            "Введите новые данные <b>одним сообщением</b> в формате Ключ=Значение\n"
            "(можно указать только то, что хотите изменить):\n\n"
            "<code>дата=15.03.2026\n"
            "пробег=45000\n"
            "работы=Замена масла\n"
            "мастер=Иванов\n"
            "сумма=5000\n"
            "рекомендации=Проверить тормоза</code>",
            parse_mode="HTML",
            reply_markup=cancel_kb
        )
        return EDIT_FIELD
    await update.message.reply_text("❌ Введите 1, 2 или 0:")
    return EDIT_ACTION

async def edit_field(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    sid = context.user_data['svc_id']
    fields = {}
    for line in update.message.text.strip().split('\n'):
        if '=' in line:
            k, v = line.split('=', 1)
            k, v = k.strip().lower(), v.strip()
            if k == 'дата':
                for fmt in ["%d.%m.%Y", "%Y-%m-%d"]:
                    try:
                        d = datetime.strptime(v, fmt)
                        fields['date'] = d.strftime("%Y-%m-%d")
                        break
                    except ValueError:
                        continue
            elif k == 'пробег':
                try: fields['mileage'] = int(v.replace(" ", ""))
                except: pass
            elif k == 'работы': fields['other_work'] = v
            elif k == 'мастер': fields['master'] = v
            elif k == 'сумма':
                try: fields['total_amount'] = float(v)
                except: pass
            elif k == 'рекомендации': fields['notes'] = v

    if not fields:
        await update.message.reply_text("❌ Не распознано ни одно поле. Попробуйте снова:")
        return EDIT_FIELD

    conn = get_conn()
    cur = conn.cursor()
    try:
        sets = []
        vals = []
        for k, v in fields.items():
            sets.append(f"{k}=?")
            vals.append(v)
        vals.append(sid)
        cur.execute(f"UPDATE services SET {', '.join(sets)} WHERE id=?", vals)
        conn.commit()
        await update.message.reply_text(
            f"✅ Запись #{sid} обновлена.\nИзменено полей: {len(fields)}",
            reply_markup=admin_kb
        )
    except Exception:
        conn.rollback()
        await update.message.reply_text("❌ Ошибка при сохранении.", reply_markup=admin_kb)
    finally:
        cur.close()
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END

# ===================== НАПОМИНАНИЯ =====================
async def reminders_start(update, context):
    context.user_data.clear()
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    rems = active_reminders()
    if not rems:
        await update.message.reply_text("📭 Активных напоминаний нет.", reply_markup=admin_kb)
        return ConversationHandler.END
    txt = "⏰ <b>Активные напоминания:</b>\n\n"
    for i, r in enumerate(rems, 1):
        txt += (
            f"<b>{i}.</b> 📅 {r['remind_at']}\n"
            f"🚗 {r['car_info']}\n"
            f"👤 {r.get('client_name') or '—'} | 📞 {r.get('client_phone') or '—'}\n"
            f"🔧 {r['work'] or '—'}\n\n"
        )
    txt += "Отправьте <b>номер</b>, чтобы отменить напоминание, или <b>0</b> — назад."
    await update.message.reply_text(txt, parse_mode="HTML", reply_markup=cancel_kb)
    context.user_data['rem_list'] = [r['id'] for r in rems]
    return REM_SELECT

async def reminders_select(update, context):
    if update.message.text == "❌ Отмена": return await cancel(update, context)
    text = update.message.text.strip()
    if text == "0":
        return await cancel(update, context)
    if not text.isdigit():
        await update.message.reply_text("❌ Введите номер или 0:")
        return REM_SELECT
    idx = int(text)
    rem_list = context.user_data.get('rem_list', [])
    if not (1 <= idx <= len(rem_list)):
        await update.message.reply_text("❌ Нет напоминания с таким номером.")
        return REM_SELECT
    rid = rem_list[idx - 1]
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM reminders WHERE id=?", (rid,))
        conn.commit()
        await update.message.reply_text(f"✅ Напоминание №{idx} отменено.", reply_markup=admin_kb)
    except Exception:
        conn.rollback()
        await update.message.reply_text("❌ Ошибка при отмене.", reply_markup=admin_kb)
    finally:
        cur.close()
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END

# ===================== ОТМЕНА =====================
async def cancel(update, context):
    context.user_data.clear()
    kb = admin_kb if is_admin(update.effective_user.id) else main_kb
    await update.message.reply_text("❌ Отменено.", reply_markup=kb)
    return ConversationHandler.END

# ===================== Flask для порта =====================
from flask import Flask

flask_app = Flask(__name__)

@flask_app.route('/')
def home():
    return "OK"

def run_flask():
    flask_app.run(host='0.0.0.0', port=10000, debug=False, use_reloader=False)

# ===================== ЗАПУСК =====================
def main():
    import os
    import sys

    lock_file = "/tmp/bot.lock"
    if os.path.exists(lock_file):
        print("Бот уже запущен, выхожу...")
        sys.exit(0)
    with open(lock_file, "w") as f:
        f.write(str(os.getpid()))

    threading.Thread(target=run_flask, daemon=True).start()
    threading.Thread(target=reminder_worker, daemon=True).start()
    threading.Thread(target=weekly_export_worker, daemon=True).start()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_cmd))

    # --- ЗАПРОС ИСТОРИИ ---
    app.add_handler(ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^🔍 Найти авто$"), query_start),
            MessageHandler(filters.Regex("^🔍 Запросить историю$"), query_start),
            MessageHandler(filters.Regex("^📋 Все автомобили$"), menu_cars),
        ],
        states={QUERY: [MessageHandler(filters.TEXT & ~filters.COMMAND, query_process)]},
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start),
            MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start),
            MessageHandler(filters.Regex("^🗑 Удалить автомобиль$"), del_start),
        ],
        allow_reentry=True
    ))

    # --- ДОБАВЛЕНИЕ АВТО ---
    app.add_handler(ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start)],
        states={
            CAR_VIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_vin)],
            CAR_PLATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_plate)],
            CAR_BRAND: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_brand)],
            CAR_MODEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_model)],
            CAR_YEAR: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_year)],
            CAR_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_name)],
            CAR_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_phone)]
        },
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start),
            MessageHandler(filters.Regex("^📋 Все автомобили$"), menu_cars),
        ],
        allow_reentry=True
    ))

    # --- ДОБАВЛЕНИЕ ОБСЛУЖИВАНИЯ ---
    app.add_handler(ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start)],
        states={
            SVC_SELECT: [MessageHandler(filters.TEXT & ~filters.COMMAND, svc_select)],
            SVC_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, svc_date)],
            SVC_MILEAGE: [MessageHandler(filters.TEXT & ~filters.COMMAND, svc_mileage)],
            SVC_DETAILS: [MessageHandler(filters.TEXT & ~filters.COMMAND, svc_details)]
        },
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start),
            MessageHandler(filters.Regex("^📋 Все автомобили$"), menu_cars),
        ],
        allow_reentry=True
    ))

    # --- УДАЛЕНИЕ АВТО ---
    app.add_handler(ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^🗑 Удалить автомобиль$"), del_start)],
        states={DEL_CAR: [MessageHandler(filters.TEXT & ~filters.COMMAND, del_confirm)]},
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start),
            MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start),
        ],
        allow_reentry=True
    ))

    # --- РЕДАКТИРОВАНИЕ АВТО ---
    app.add_handler(ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^✏️ Редактировать авто$"), edit_car_start)],
        states={
            EDIT_CAR_SELECT: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_car_select)],
            EDIT_CAR_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_car_field)],
        },
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start),
            MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start),
            MessageHandler(filters.Regex("^📋 Все автомобили$"), menu_cars),
        ],
        allow_reentry=True
    ))

    # --- РЕДАКТИРОВАНИЕ ОБСЛУЖИВАНИЯ ---
    app.add_handler(ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^✏️ Редактировать обслуживание$"), edit_start)],
        states={
            EDIT_SELECT_CAR: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_select_car)],
            EDIT_SELECT_SVC: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_select_svc)],
            EDIT_ACTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_action)],
            EDIT_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_field)],
        },
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start),
            MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start),
            MessageHandler(filters.Regex("^📋 Все автомобили$"), menu_cars),
        ],
        allow_reentry=True
    ))

    # --- НАПОМИНАНИЯ ---
    app.add_handler(ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^⏰ Напоминания$"), reminders_start)],
        states={REM_SELECT: [MessageHandler(filters.TEXT & ~filters.COMMAND, reminders_select)]},
        fallbacks=[
            MessageHandler(filters.Regex("^❌ Отмена$"), cancel),
            MessageHandler(filters.Regex("^➕ Добавить автомобиль$"), car_start),
            MessageHandler(filters.Regex("^🔧 Добавить обслуживание$"), svc_start),
            MessageHandler(filters.Regex("^📋 Все автомобили$"), menu_cars),
        ],
        allow_reentry=True
    ))

    app.add_handler(MessageHandler(filters.Regex("^📊 Статистика$"), stats_cmd))
    app.add_handler(MessageHandler(filters.Regex("^💾 Экспорт базы$"), export_db))
    app.add_handler(MessageHandler(filters.Regex("^📤 Экспорт CSV$"), export_csv))
    app.add_handler(MessageHandler(filters.Regex("^ℹ️ О сервисе$"), menu_about))
    app.add_handler(MessageHandler(filters.Regex("^📞 Контакты$"), menu_contacts))
    app.add_handler(MessageHandler(filters.Regex("^❌ Выйти из админки$"), menu_exit))
    app.add_handler(MessageHandler(filters.Regex("^❌ Отмена$"), cancel))

    print("Бот запущен!")
    app.run_polling(drop_pending_updates=True)
    os.remove(lock_file)

if __name__ == "__main__":
    main()