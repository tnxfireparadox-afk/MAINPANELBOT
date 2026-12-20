import os, requests, sqlite3, asyncio, uuid
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from dotenv import load_dotenv
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
bot = Bot(BOT_TOKEN)
dp = Dispatcher()

conn = sqlite3.connect("bot.db", check_same_thread=False)
cur = conn.cursor()
cur.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
cur.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, balance REAL DEFAULT 0)")
cur.execute("CREATE TABLE IF NOT EXISTS payments (order_id TEXT PRIMARY KEY, user_id INTEGER, amount REAL, utr TEXT, status TEXT)")
conn.commit()

def get_s(k, default=None):
    r = cur.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
    return r[0] if r else default
def set_s(k, v):
    cur.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (str(k), str(v))); conn.commit()
def get_bal(uid):
    r = cur.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone()
    return r[0] if r else 0.0

# ===== TMPANEL API =====
def api_headers(): return {"Authorization": f"Bearer {get_s('api_key')}"}
def fetch_plans():
    url = get_s('api_url')
    if not url: return []
    try:
        res = requests.get(f"{url}?action=plans", headers=api_headers(), timeout=25).json()
        return res.get("data", {}).get("plans", [])
    except: return []
def api_generate_key(plan_id, qty=1):
    url = get_s('api_url')
    payload = {"action": "generate_key", "plan_id": int(plan_id), "quantity": qty}
    return requests.post(url, headers=api_headers(), json=payload, timeout=30).json()
def calc_price(plan):
    rate = float(get_s('usd_rate', 83)); markup = float(get_s('markup', 0))
    base = float(plan.get("price_user", 0))
    return round((base + base*markup/100) * rate, 2)
def group_plans(plans):
    grouped = {}
    for p in plans:
        if p.get("api_enabled") != 1: continue
        if int(p.get("stock_available", 0)) <= 0: continue
        grouped.setdefault(p.get("category_name","Other"), {}).setdefault(p.get("product_name","Product"), []).append(p)
    return grouped

# ===== UPI QR SYSTEM =====
def make_upi_qr(upi_id, amount, name="MASTERMIND STORE"):
    upi_link = f"upi://pay?pa={upi_id}&pn={name}&am={amount}&cu=INR&tn=Add Balance"
    qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=500x500&data={upi_link}"
    return qr_url, upi_link

class ApiSetup(StatesGroup): url = State(); key = State()
class RateSetup(StatesGroup): rate = State()
class MarkupSetup(StatesGroup): markup = State()
class UpiSetup(StatesGroup): upi = State()
class AddBal(StatesGroup): amt = State()
class UtrState(StatesGroup): utr = State()

@dp.message(Command("setapi"))
async def setapi(msg: types.Message, state: FSMContext):
    if msg.from_user.id != ADMIN_ID: return
    await msg.answer("🔌 API URL bhejo:\nEx: https://tmpanel.shop/api.php")
    await state.set_state(ApiSetup.url)
@dp.message(ApiSetup.url)
async def s_url(msg: types.Message, state: FSMContext):
    await state.update_data(url=msg.text.strip()); await msg.answer("Ab API Key bhejo:"); await state.set_state(ApiSetup.key)
@dp.message(ApiSetup.key)
async def s_key(msg: types.Message, state: FSMContext):
    d = await state.get_data(); set_s('api_url', d['url']); set_s('api_key', msg.text.strip()); await state.clear()
    await msg.answer(f"✅ API Connected! Plans: {len(fetch_plans())}")

@dp.message(Command("setrate"))
async def setrate(msg: types.Message, state: FSMContext):
    if msg.from_user.id != ADMIN_ID: return
    await msg.answer(f"Current Rate: {get_s('usd_rate', 83)}\nNaya Rate bhejo:"); await state.set_state(RateSetup.rate)
@dp.message(RateSetup.rate)
async def s_rate(msg: types.Message, state: FSMContext):
    set_s('usd_rate', msg.text.strip()); await state.clear(); await msg.answer(f"✅ Rate set: ₹{msg.text}")

@dp.message(Command("setmarkup"))
async def setmarkup(msg: types.Message, state: FSMContext):
    if msg.from_user.id != ADMIN_ID: return
    await msg.answer(f"Current Markup: {get_s('markup', 0)}%\nNaya Markup % bhejo:"); await state.set_state(MarkupSetup.markup)
@dp.message(MarkupSetup.markup)
async def s_markup(msg: types.Message, state: FSMContext):
    set_s('markup', msg.text.strip()); await state.clear(); await msg.answer(f"✅ Markup set: {msg.text}%")

@dp.message(Command("setupi"))
async def setupi(msg: types.Message, state: FSMContext):
    if msg.from_user.id != ADMIN_ID: return
    await msg.answer("💳 Apni UPI ID bhejo:\nEx: 98765@okaxis"); await state.set_state(UpiSetup.upi)
@dp.message(UpiSetup.upi)
async def save_upi(msg: types.Message, state: FSMContext):
    set_s('upi_id', msg.text.strip()); await state.clear()
    await msg.answer(f"✅ UPI Set: `{msg.text.strip()}`", parse_mode="Markdown")

@dp.message(Command("addbalance"))
async def addbal_start(msg: types.Message, state: FSMContext):
    if not get_s('upi_id'): await msg.answer("⚠️ Admin ne UPI set nahi ki."); return
    await msg.answer("💰 Kitna ₹ add karna hai?"); await state.set_state(AddBal.amt)
@dp.message(AddBal.amt)
async def addbal_qr(msg: types.Message, state: FSMContext):
    try: amt = float(msg.text.strip())
    except: await msg.answer("Sahi amount bhejo"); return
    await state.clear()
    upi_id = get_s('upi_id'); qr_url, _ = make_upi_qr(upi_id, amt)
    oid = f"MM{uuid.uuid4().hex[:6].upper()}"
    cur.execute("INSERT INTO payments VALUES (?,?,?,?,?)", (oid, msg.from_user.id, amt, "", "pending")); conn.commit()
    kb = types.InlineKeyboardMarkup(inline_keyboard=[[types.InlineKeyboardButton(text="✅ Maine Pay Kar Diya", callback_data=f"paid_{oid}")]])
    await msg.answer_photo(qr_url, caption=f"💳 **₹{amt} Add Balance**\n\n**UPI ID:** `{upi_id}`\n**Order ID:** `{oid}`\n\n1. QR Scan karo\n2. Pay ke baad button dabao\n3. UTR bhejo", reply_markup=kb, parse_mode="Markdown")

@dp.callback_query(lambda c: c.data.startswith("paid_"))
async def ask_utr(call: types.CallbackQuery, state: FSMContext):
    oid = call.data.split("_")[1]; await state.update_data(order_id=oid)
    await call.message.answer("🧾 UTR / Transaction ID bhejo ya Screenshot bhejo:")
    await state.set_state(UtrState.utr)
@dp.message(UtrState.utr)
async def save_utr(msg: types.Message, state: FSMContext):
    d = await state.get_data(); oid = d['order_id']
    utr = msg.text if msg.text else "Screenshot Bheja"
    cur.execute("UPDATE payments SET utr=?, status='waiting' WHERE order_id=?", (utr, oid)); conn.commit()
    await state.clear(); await msg.answer("⏳ Request Admin ko bhej di.")
    row = cur.execute("SELECT user_id, amount FROM payments WHERE order_id=?", (oid,)).fetchone()
    kb = types.InlineKeyboardMarkup(inline_keyboard=[[types.InlineKeyboardButton(text="✅ Approve", callback_data=f"approve_{oid}"), types.InlineKeyboardButton(text="❌ Reject", callback_data=f"reject_{oid}")]])
    await bot.send_message(ADMIN_ID, f"💰 **New Payment**\n\nUser: `{row[0]}`\nAmount: ₹{row[1]}\nOrder: `{oid}`\nUTR: `{utr}`", reply_markup=kb, parse_mode="Markdown")
    if msg.photo: await bot.send_photo(ADMIN_ID, msg.photo[-1].file_id, caption=f"Payment Screenshot - {oid}")
@dp.callback_query(lambda c: c.data.startswith("approve_"))
async def approve_pay(call: types.CallbackQuery):
    if call.from_user.id != ADMIN_ID: return
    oid = call.data.split("_")[1]; row = cur.execute("SELECT user_id, amount FROM payments WHERE order_id=?", (oid,)).fetchone()
    if not row: return
    cur.execute("INSERT INTO users (id, balance) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET balance=balance+?", (row[0], row[1], row[1]))
    cur.execute("UPDATE payments SET status='done' WHERE order_id=?", (oid,)); conn.commit()
    await call.message.edit_text(f"✅ Approved ₹{row[1]} - {oid}")
    await bot.send_message(row[0], f"✅ **Payment Approved!**\n₹{row[1]} add ho gaya.\nBalance: ₹{get_bal(row[0])}", parse_mode="Markdown")
@dp.callback_query(lambda c: c.data.startswith("reject_"))
async def reject_pay(call: types.CallbackQuery):
    if call.from_user.id != ADMIN_ID: return
    oid = call.data.split("_")[1]; cur.execute("UPDATE payments SET status='rejected' WHERE order_id=?", (oid,)); conn.commit()
    await call.message.edit_text(f"❌ Rejected - {oid}")

@dp.message(Command("start"))
async def start(msg: types.Message):
    uid = msg.from_user.id; cur.execute("INSERT OR IGNORE INTO users (id) VALUES (?)", (uid,)); conn.commit()
    plans = fetch_plans()
    if not plans: await msg.answer("⚠️ API set nahi hai."); return
    grouped = group_plans(plans)
    kb = types.InlineKeyboardMarkup(inline_keyboard=[])
    for cat in grouped.keys(): kb.inline_keyboard.append([types.InlineKeyboardButton(text=f"📁 {cat}", callback_data=f"cat_{cat}")])
    kb.inline_keyboard.append([types.InlineKeyboardButton(text=f"💰 Balance: ₹{get_bal(uid)}", callback_data="mybal")])
    kb.inline_keyboard.append([types.InlineKeyboardButton(text="➕ Add Balance", callback_data="addbal_btn")])
    await msg.answer("🛒 **MASTERMIND PANELS STORE**\nCategory Select Karo:", reply_markup=kb, parse_mode="Markdown")

@dp.callback_query(lambda c: c.data.startswith("cat_"))
async def show_products(call: types.CallbackQuery):
    cat = call.data[4:]; grouped = group_plans(fetch_plans())
    kb = types.InlineKeyboardMarkup(inline_keyboard=[])
    for prod in grouped.get(cat, {}).keys(): kb.inline_keyboard.append([types.InlineKeyboardButton(text=f"🔥 {prod}", callback_data=f"prod_{cat}||{prod}")])
    kb.inline_keyboard.append([types.InlineKeyboardButton(text="⬅️ Back", callback_data="back_home")])
    await call.message.edit_text(f"📁 **{cat}**\nProduct Select Karo:", reply_markup=kb, parse_mode="Markdown")
@dp.callback_query(lambda c: c.data.startswith("prod_"))
async def show_durations(call: types.CallbackQuery):
    _, rest = call.data.split("prod_", 1); cat, prod = rest.split("||")
    items = group_plans(fetch_plans()).get(cat, {}).get(prod, [])
    kb = types.InlineKeyboardMarkup(inline_keyboard=[])
    for p in items: kb.inline_keyboard.append([types.InlineKeyboardButton(text=f"⏱️ {p.get('duration_name')} - ₹{calc_price(p)} | Stock: {p.get('stock_available')}", callback_data=f"buy_{p.get('plan_id')}")])
    kb.inline_keyboard.append([types.InlineKeyboardButton(text="⬅️ Back", callback_data=f"cat_{cat}")])
    desc = items[0].get("description","")[:500] if items else ""; img = items[0].get("image","")
    txt = f"🔥 **{prod}**\n\n{desc}\n\nDuration Select Karo:"
    try:
        if img: await call.message.answer_photo(img, caption=txt, reply_markup=kb, parse_mode="Markdown")
        else: await call.message.edit_text(txt, reply_markup=kb, parse_mode="Markdown")
    except: await call.message.edit_text(txt, reply_markup=kb, parse_mode="Markdown")
@dp.callback_query(lambda c: c.data.startswith("buy_"))
async def buy_now(call: types.CallbackQuery):
    plan_id = int(call.data.split("_")[1]); plans = fetch_plans()
    plan = next((p for p in plans if int(p.get("plan_id")) == plan_id), None)
    if not plan: await call.answer("Plan nahi mila.", show_alert=True); return
    price = calc_price(plan); uid = call.from_user.id; bal = get_bal(uid)
    if bal < price: await call.answer(f"❌ Balance kam hai!\nBalance: ₹{bal} | Chahiye: ₹{price}", show_alert=True); return
    await call.message.answer("⏳ Key generate ho rahi hai...")
    res = api_generate_key(plan_id, 1); keys = res.get("data", {}).get("keys", []) if isinstance(res, dict) else []
    if keys:
        cur.execute("UPDATE users SET balance=balance-? WHERE id=?", (price, uid)); conn.commit()
        await call.message.answer(f"✅ **Order Success!**\n\n📦 {plan.get('product_name')}\n⏱️ {plan.get('duration_name')}\n💸 ₹{price}\n\n🔑 **Key:**\n`{keys[0]}`", parse_mode="Markdown")
    else: await call.message.answer(f"❌ Key generate nahi hui.\nResponse: {res}")
@dp.callback_query(lambda c: c.data == "back_home")
async def back_home(call: types.CallbackQuery):
    grouped = group_plans(fetch_plans()); kb = types.InlineKeyboardMarkup(inline_keyboard=[])
    for cat in grouped.keys(): kb.inline_keyboard.append([types.InlineKeyboardButton(text=f"📁 {cat}", callback_data=f"cat_{cat}")])
    await call.message.edit_text("🛒 Category Select Karo:", reply_markup=kb)
@dp.callback_query(lambda c: c.data == "mybal")
async def mybal(call: types.CallbackQuery): await call.answer(f"Balance: ₹{get_bal(call.from_user.id)}", show_alert=True)
@dp.callback_query(lambda c: c.data == "addbal_btn")
async def addbal_btn(call: types.CallbackQuery):
    await call.message.answer("💰 Kitna ₹ add karna hai? /addbalance likh ke amount bhejo.")

async def main():
    print("Bot Started...")
    await dp.start_polling(bot)
if __name__ == "__main__":
    asyncio.run(main())
