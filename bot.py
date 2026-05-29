import os
import json
import asyncio
import logging
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import anthropic

from database import Database

# ── Config ────────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Amsterdam")
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ANTHROPIC_KEY = os.environ["ANTHROPIC_API_KEY"]
BRAM_CHAT_ID = int(os.environ.get("BRAM_CHAT_ID", "0"))

db = Database("brams_health.db")
ai = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

FLIGHT_GOAL = 100_000
MONTH_BUDGET = 1_000
FIXED_COSTS = 670

# Conversation states
(ASK_SLEEP_QUALITY, ASK_BREATH, ASK_MOOD, ASK_ENERGY, ASK_STRESS,
 ASK_WAKEUPS, ASK_RUSHED, ASK_FEELING, DONE_MORNING,
 ASK_EXPENSE_AMOUNT, ASK_EXPENSE_CAT, ASK_EXPENSE_DESC) = range(12)

# ── Helpers ───────────────────────────────────────────────────────────────────
def today_str():
    return date.today().strftime("%Y-%m-%d")

def now_str():
    return datetime.now(TZ).strftime("%H:%M")

def eur(n):
    return f"€{float(n or 0):.2f}"

def stars(n, total=5):
    return "●" * int(n or 0) + "○" * (total - int(n or 0))

def rating_keyboard(key, label):
    buttons = [[InlineKeyboardButton(f"{i} {'★'*i}", callback_data=f"{key}:{i}") for i in range(1, 6)]]
    return InlineKeyboardMarkup(buttons)

def yn_keyboard(key):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Ja", callback_data=f"{key}:ja"),
        InlineKeyboardButton("❌ Nee", callback_data=f"{key}:nee"),
    ]])

def feeling_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("😵 Uitgeput", callback_data="feeling:uitgeput"),
        InlineKeyboardButton("😴 Moe", callback_data="feeling:moe"),
    ],[
        InlineKeyboardButton("😐 Matig", callback_data="feeling:matig"),
        InlineKeyboardButton("🙂 Goed", callback_data="feeling:goed"),
    ],[
        InlineKeyboardButton("💪 Fit!", callback_data="feeling:fit"),
    ]])

# ── Morning check-in ──────────────────────────────────────────────────────────
async def morning_checkin(context: ContextTypes.DEFAULT_TYPE):
    """Scheduled morning message"""
    if not BRAM_CHAT_ID:
        return
    now = datetime.now(TZ)
    db.set_today("wakeup_time", now.strftime("%H:%M"))
    await context.bot.send_message(
        chat_id=BRAM_CHAT_ID,
        text=(
            f"☀️ *Goedemorgen Bram!*\n\n"
            f"Het is {now.strftime('%H:%M')}. Hoe was je nacht?\n\n"
            f"_Stuur /morgen om je ochtend check-in te starten._"
        ),
        parse_mode="Markdown"
    )

async def cmd_morgen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start morning check-in"""
    db.set_today("wakeup_time", now_str())
    await update.message.reply_text(
        "☀️ *Ochtend check-in*\n\nHoe heb je geslapen? Geef een cijfer:",
        parse_mode="Markdown",
        reply_markup=rating_keyboard("sleep_quality", "Slaapkwaliteit")
    )
    return ASK_SLEEP_QUALITY

async def cb_sleep_quality(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = int(q.data.split(":")[1])
    db.set_today("sleep_quality", val)
    context.user_data["sleep_quality"] = val

    await q.edit_message_text(
        f"Slaapkwaliteit: {stars(val)} {val}/5 ✓\n\nHoe ruikt je adem? (1=heel sterk, 5=geen geur)",
        reply_markup=rating_keyboard("breath", "Adem")
    )
    return ASK_BREATH

async def cb_breath(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = int(q.data.split(":")[1])
    db.set_today("mouth_smell", val)

    if val <= 2:
        note = "⚠️ Sterke geur — check je glutamine dosis en drink meer water."
    elif val <= 3:
        note = "Matig — glutamine werkt, maar je darmen zijn nog aan het herstellen."
    else:
        note = "Goed! Darmherstel gaat de goede kant op."

    await q.edit_message_text(
        f"Adem: {stars(val)} {val}/5 ✓\n_{note}_\n\nHoe voel je je?",
        parse_mode="Markdown",
        reply_markup=feeling_keyboard()
    )
    return ASK_FEELING

async def cb_feeling(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = q.data.split(":")[1]
    db.set_today("feeling", val)

    await q.edit_message_text(
        f"Gevoel: {val} ✓\n\nEnergie niveau vandaag?",
        reply_markup=rating_keyboard("energy", "Energie")
    )
    return ASK_ENERGY

async def cb_energy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = int(q.data.split(":")[1])
    db.set_today("energy", val)

    await q.edit_message_text(
        f"Energie: {stars(val)} {val}/5 ✓\n\nHoe is je stressniveau? (1=veel stress, 5=heel rustig)",
        reply_markup=rating_keyboard("stress", "Stress")
    )
    return ASK_STRESS

async def cb_stress(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = int(q.data.split(":")[1])
    db.set_today("stress", val)

    await q.edit_message_text(
        f"Stress: {stars(val)} {val}/5 ✓\n\nHoe vaak moest je vannacht naar de wc?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(str(i), callback_data=f"wakeups:{i}") for i in range(6)
        ]])
    )
    return ASK_WAKEUPS

async def cb_wakeups(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = int(q.data.split(":")[1])
    db.set_today("wakeups", val)

    await q.edit_message_text(
        f"Nacht-wc: {val}x ✓\n\nBen je gehaast vertrokken?",
        reply_markup=yn_keyboard("rushed")
    )
    return ASK_RUSHED

async def cb_rushed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = q.data.split(":")[1] == "ja"
    db.set_today("rushed", val)

    # Build summary
    data = db.get_today()
    sq = data.get("sleep_quality", 0)
    breath = data.get("mouth_smell", 0)
    energy = data.get("energy", 0)
    stress = data.get("stress", 0)
    feeling = data.get("feeling", "?")
    wakeups = data.get("wakeups", 0)

    supplements_reminder = ""
    now_hour = datetime.now(TZ).hour
    if now_hour < 10:
        supplements_reminder = "\n\n💊 *Vergeet je creatine niet bij het ontbijt!*"

    summary = (
        f"✅ *Check-in compleet!*\n\n"
        f"😴 Slaap: {stars(sq)} {sq}/5\n"
        f"👄 Adem: {stars(breath)} {breath}/5\n"
        f"💪 Gevoel: {feeling}\n"
        f"⚡ Energie: {stars(energy)} {energy}/5\n"
        f"😤 Stress: {stars(stress)} {stress}/5\n"
        f"🚽 Nacht-wc: {wakeups}x\n"
        f"⏱ Gehaast: {'ja ⚠️' if val else 'nee ✓'}"
        f"{supplements_reminder}\n\n"
        f"_Gebruik /menu voor alle opties._"
    )
    await q.edit_message_text(summary, parse_mode="Markdown")
    return ConversationHandler.END

# ── Sleep / end of day ────────────────────────────────────────────────────────
async def cmd_slapen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Log sleep time and trigger analysis"""
    db.set_today("bedtime", now_str())
    data = db.get_today()

    await update.message.reply_text(
        f"🌙 *Welterusten Bram!*\n\n"
        f"Slaaptijd gelogd: {now_str()}\n\n"
        f"_Je daganalyse is over 30 minuten klaar. Ik stuur je een bericht._",
        parse_mode="Markdown"
    )

    # Schedule analysis in 30 minutes
    context.application.job_queue.run_once(
        send_analysis,
        when=timedelta(minutes=30),
        chat_id=update.effective_chat.id,
        name="daily_analysis"
    )

async def send_analysis(context: ContextTypes.DEFAULT_TYPE):
    """Send AI daily analysis"""
    await context.bot.send_message(
        chat_id=context.job.chat_id,
        text="🤖 _Analyseren..._",
        parse_mode="Markdown"
    )
    analysis = await generate_analysis()
    await context.bot.send_message(
        chat_id=context.job.chat_id,
        text=f"🤖 *Jouw daganalyse*\n\n{analysis}",
        parse_mode="Markdown"
    )

async def generate_analysis():
    data = db.get_today()
    month = date.today().strftime("%Y-%m")
    month_exp = db.get_month_expenses(month)
    m_total = sum(e["amount"] for e in month_exp)
    automaat_m = sum(e["amount"] for e in month_exp if e["cat"] == "automaat")
    samen_m = sum(e["amount"] for e in month_exp if e["cat"] == "samen")
    today_exp = db.get_today_expenses()
    automaat_today = sum(e["amount"] for e in today_exp if e["cat"] == "automaat")

    ctx = f"""
PROFIEL BRAM: Werkt bij Viggo Schiphol (wisselende 24/7 diensten). Woont alleen, moet verhuizen (stress).
Vriendin vliegt als CA bij KLC. Loopt bij psycholoog. Doel: €100.000 vliegopleiding sparen.
Gluten+lactose intolerant, gevoelige darmen, hoog cortisol. Creatine bij ontbijt + L-glutamine voor slapen.
Let op: L-glutamine kan ammoniak produceren in darmen en ademgeur verergeren bij hoge dosis.

DAGDATA:
- Slaap: {data.get('sleep_hours','?')}u, kwaliteit {data.get('sleep_quality','?')}/5, nacht-wc {data.get('wakeups','?')}x
- Gevoel: {data.get('feeling','?')}, energie {data.get('energy','?')}/5, stress {data.get('stress','?')}/5
- Wekker: {data.get('alarm','?')}, uit bed: {data.get('wakeup_time','?')}, gehaast: {data.get('rushed','?')}
- Schermtijd: {data.get('screen_hours','?')}u
- Creatine: {data.get('cr_done','?')}, Glutamine: {data.get('gl_done','?')}
- Mondgeur ochtend: {data.get('mouth_smell','?')}/5, na lunch: {data.get('mouth_pm','?')}/5
- Opgeblazen: {data.get('bloat','?')}/5, ontlasting: {data.get('stool','?')}/5
- Lunch gesplitst: {data.get('lunch_split','?')}
- Ontbijt: {data.get('breakfast','?')} om {data.get('breakfast_time','?')}
- Lunch: {data.get('lunch','?')} om {data.get('lunch_time','?')}
- Diner: {data.get('dinner','?')} om {data.get('dinner_time','?')}
- Water: {data.get('water_total',0)}ml
- Werkdag: {data.get('work_day','?')}, stappen: {data.get('steps','?')}
- Automaat vandaag: {eur(automaat_today)}, deze maand: {eur(automaat_m)}
- Samen uitgaven maand: {eur(samen_m)}
- Budget maand: {eur(m_total)} / {eur(MONTH_BUDGET)}
- Gespaard: {eur(data.get('total_saved',0))} van €100.000
- Notities: {data.get('notes','geen')}
- Agenda vandaag: {summarize_for_ai(data.get('calendar_events', []))}
""".strip()

    try:
        resp = ai.messages.create(
            model="claude-opus-4-5",
            max_tokens=600,
            system="""Je bent de persoonlijke coach van Bram. Analyseer zijn dag HOLISTISCH.
Kijk naar verbanden: slaap↔stress, haastigheid↔cortisol, darmen↔voeding, automaat↔spaardoel.
Schrijf 4 korte alinea's:
1. Wat ging er goed vandaag
2. Het meest opvallende patroon of verband
3. Één concreet verbeterpunt voor morgen
4. Één motiverende zin over zijn vliegdroom
Max 180 woorden. Nederlands. Warm en direct. Geen bullets.""",
            messages=[{"role": "user", "content": ctx}]
        )
        return resp.content[0].text
    except Exception as e:
        logger.error(f"AI error: {e}")
        return "Analyse kon niet worden opgehaald. Probeer /analyse."

# ── Expenses ──────────────────────────────────────────────────────────────────
CATS = [
    ("automaat",   "🏧 Automaat"),
    ("samen",      "👫 Samen"),
    ("boodschappen","🛒 Boodschappen"),
    ("eten_uit",   "🍔 Eten uit"),
    ("koffie",     "☕ Koffie"),
    ("dranken",    "🍺 Dranken"),
    ("transport",  "🚆 OV"),
    ("kleding",    "👕 Kleding"),
    ("gezondheid", "🏥 Gezondheid"),
    ("overig",     "📦 Overig"),
]
WARN_CATS = {"automaat", "samen", "eten_uit", "koffie", "dranken", "kleding"}

def cat_keyboard():
    rows = []
    row = []
    for i, (k, l) in enumerate(CATS):
        row.append(InlineKeyboardButton(l, callback_data=f"cat:{k}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)

async def cmd_uitgave(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Quick expense shortcuts"""
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💧 Water €1.50", callback_data="quick:automaat:Water:1.50"),
         InlineKeyboardButton("🫙 Cola Zero €2", callback_data="quick:automaat:Cola Zero:2.00")],
        [InlineKeyboardButton("🍵 Ice Tea €2", callback_data="quick:automaat:Ice Tea:2.00"),
         InlineKeyboardButton("🥔 Chips €2.50", callback_data="quick:automaat:Chips:2.50")],
        [InlineKeyboardButton("🍕 Eten samen €25", callback_data="quick:samen:Eten samen:25.00"),
         InlineKeyboardButton("☕ Koffie date €10", callback_data="quick:samen:Koffie date:10.00")],
        [InlineKeyboardButton("🎬 Uitje €30", callback_data="quick:samen:Uitje:30.00"),
         InlineKeyboardButton("➕ Andere uitgave", callback_data="quick:custom::")],
    ])
    await update.message.reply_text(
        "💶 *Uitgave loggen*\n\nSnel kiezen of zelf invullen:",
        parse_mode="Markdown",
        reply_markup=keyboard
    )

async def cb_quick_expense(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    parts = q.data.split(":", 3)

    if parts[1] == "custom":
        await q.edit_message_text(
            "Stuur het bedrag (bijv: `12.50`)",
            parse_mode="Markdown"
        )
        return ASK_EXPENSE_AMOUNT

    _, cat, desc, amt = parts
    amount = float(amt)
    db.add_expense(today_str(), cat, amount, desc, now_str())

    warn = " ⚠️ _Let-op categorie_" if cat in WARN_CATS else ""
    month_total = sum(e["amount"] for e in db.get_month_expenses(date.today().strftime("%Y-%m")))
    remaining = MONTH_BUDGET - month_total

    await q.edit_message_text(
        f"✅ *Gelogd: {desc} — {eur(amount)}*{warn}\n\n"
        f"Budget resterend: *{eur(remaining)}*",
        parse_mode="Markdown"
    )
    return ConversationHandler.END

async def receive_expense_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = float(update.message.text.replace(",", ".").replace("€", ""))
        context.user_data["expense_amount"] = amount
    except ValueError:
        await update.message.reply_text("Dat is geen geldig bedrag. Probeer bijv: `12.50`", parse_mode="Markdown")
        return ASK_EXPENSE_AMOUNT

    await update.message.reply_text(
        "Welke categorie?",
        reply_markup=cat_keyboard()
    )
    return ASK_EXPENSE_CAT

async def cb_expense_cat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["expense_cat"] = q.data.split(":")[1]
    await q.edit_message_text("Korte omschrijving? (of stuur `/skip`)")
    return ASK_EXPENSE_DESC

async def receive_expense_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    desc = "" if update.message.text == "/skip" else update.message.text
    amount = context.user_data.get("expense_amount", 0)
    cat = context.user_data.get("expense_cat", "overig")
    db.add_expense(today_str(), cat, amount, desc, now_str())

    month_total = sum(e["amount"] for e in db.get_month_expenses(date.today().strftime("%Y-%m")))
    remaining = MONTH_BUDGET - month_total
    cat_label = dict(CATS).get(cat, cat)
    warn = " ⚠️" if cat in WARN_CATS else ""

    await update.message.reply_text(
        f"✅ *Gelogd: {cat_label}{warn}*\n"
        f"Bedrag: {eur(amount)}{f' — {desc}' if desc else ''}\n\n"
        f"Budget resterend: *{eur(remaining)}*",
        parse_mode="Markdown"
    )
    return ConversationHandler.END

# ── Water ─────────────────────────────────────────────────────────────────────
async def cmd_water(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🍶 Fles 1L (+1000ml)", callback_data="water:1000"),
         InlineKeyboardButton("🫗 Flesje 0.5L (+500ml)", callback_data="water:500")],
        [InlineKeyboardButton("💊 Upfront + supp (+500ml)", callback_data="water:500"),
         InlineKeyboardButton("🥤 Glas (+200ml)", callback_data="water:200")],
        [InlineKeyboardButton("📊 Hoeveel vandaag?", callback_data="water:show")],
    ])
    current = db.get_today().get("water_total", 0)
    await update.message.reply_text(
        f"💧 *Water tracker*\nVandaag: *{current}ml* ({current/1000:.1f}L van 2.5L)",
        parse_mode="Markdown",
        reply_markup=keyboard
    )

async def cb_water(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = q.data.split(":")[1]

    if val == "show":
        current = db.get_today().get("water_total", 0)
        pct = min(100, (current / 2500) * 100)
        bar = "█" * int(pct / 10) + "░" * (10 - int(pct / 10))
        await q.edit_message_text(
            f"💧 *Water vandaag*\n\n"
            f"`{bar}` {pct:.0f}%\n"
            f"{current}ml van 2500ml\n\n"
            f"{'✅ Doel bereikt!' if current >= 2500 else f'Nog {2500-current}ml nodig'}",
            parse_mode="Markdown"
        )
        return

    ml = int(val)
    current = db.get_today().get("water_total", 0) + ml
    db.set_today("water_total", current)
    pct = min(100, (current / 2500) * 100)

    await q.edit_message_text(
        f"💧 +{ml}ml toegevoegd!\n\n"
        f"Totaal: *{current}ml* ({pct:.0f}% van doel)\n"
        f"{'✅ Doel bereikt! Goed bezig!' if current >= 2500 else f'Nog {2500-current}ml te gaan'}",
        parse_mode="Markdown"
    )

# ── Budget overview ────────────────────────────────────────────────────────────
async def cmd_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    month = date.today().strftime("%Y-%m")
    month_exp = db.get_month_expenses(month)
    m_total = sum(e["amount"] for e in month_exp)
    remaining = MONTH_BUDGET - m_total

    cat_totals = {}
    for e in month_exp:
        cat_totals[e["cat"]] = cat_totals.get(e["cat"], 0) + e["amount"]

    cats_text = ""
    for k, l in CATS:
        a = cat_totals.get(k, 0)
        if a > 0:
            warn = " ⚠️" if k in WARN_CATS else ""
            cats_text += f"  {l}{warn}: {eur(a)}\n"

    salary = db.get_today().get("monthly_salary", 0)
    salary_line = f"\n💰 Salaris: {eur(salary)}\n🏠 Vaste lasten: {eur(FIXED_COSTS)}\n💵 Over: {eur(salary - FIXED_COSTS - m_total)}" if salary else ""

    # Pay dates
    today = date.today()
    from pay_dates import get_pay_dates
    toeslag, salaris_date = get_pay_dates(today.year, today.month)
    t_days = (toeslag - today).days
    s_days = (salaris_date - today).days

    pay_text = (
        f"\n📬 Toeslagen: {toeslag.strftime('%d %b')}"
        f" ({f'nog {t_days}d' if t_days > 0 else 'vandaag! 🎉' if t_days == 0 else f'{abs(t_days)}d geleden'})\n"
        f"💰 Salaris: {salaris_date.strftime('%d %b')}"
        f" ({f'nog {s_days}d' if s_days > 0 else 'vandaag! 🎉' if s_days == 0 else f'{abs(s_days)}d geleden'})"
    )

    pct = min(100, (m_total / MONTH_BUDGET) * 100)
    bar = "█" * int(pct / 10) + "░" * (10 - int(pct / 10))

    msg = (
        f"💶 *Budget {today.strftime('%B %Y')}*\n\n"
        f"`{bar}` {pct:.0f}%\n"
        f"Uitgegeven: *{eur(m_total)}* / {eur(MONTH_BUDGET)}\n"
        f"Resterend: *{eur(remaining)}*"
        f"{salary_line}\n\n"
        f"*Per categorie:*\n{cats_text}"
        f"{pay_text}"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")

# ── Savings ────────────────────────────────────────────────────────────────────
async def cmd_sparen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    saved = db.get_global("total_saved") or 0
    pct = (saved / FLIGHT_GOAL) * 100
    bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
    remaining = FLIGHT_GOAL - saved

    scenarios = ""
    for mo in [600, 800, 1000, 1200]:
        months = -(-remaining // mo)
        years = months / 12
        target = date.today() + timedelta(days=months*30)
        scenarios += f"  {eur(mo)}/mnd → {years:.1f}j ({target.strftime('%b %Y')})\n"

    await update.message.reply_text(
        f"✈️ *Vliegopleiding €100.000*\n\n"
        f"`{bar}` {pct:.1f}%\n"
        f"Gespaard: *{eur(saved)}*\n"
        f"Nog: *{eur(remaining)}*\n\n"
        f"*Scenario's:*\n{scenarios}\n"
        f"Stuur `/spaarbedrag 500` om een bedrag toe te voegen.",
        parse_mode="Markdown"
    )

async def cmd_spaarbedrag(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if not args:
        await update.message.reply_text("Gebruik: `/spaarbedrag 500`", parse_mode="Markdown")
        return
    try:
        amount = float(args[0].replace(",", ".").replace("€", ""))
        current = db.get_global("total_saved") or 0
        new_total = current + amount
        db.set_global("total_saved", new_total)
        remaining = FLIGHT_GOAL - new_total
        await update.message.reply_text(
            f"✅ *{eur(amount)} gespaard!*\n\n"
            f"Totaal: {eur(new_total)}\n"
            f"Nog {eur(remaining)} te gaan ✈️",
            parse_mode="Markdown"
        )
    except ValueError:
        await update.message.reply_text("Ongeldig bedrag.")

async def cmd_salaris(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if not args:
        current = db.get_today().get("monthly_salary", 0)
        await update.message.reply_text(
            f"Huidig salaris: {eur(current)}\nGebruik: `/salaris 2800`",
            parse_mode="Markdown"
        )
        return
    try:
        amount = float(args[0].replace(",", ".").replace("€", ""))
        db.set_today("monthly_salary", amount)
        month_exp = db.get_month_expenses(date.today().strftime("%Y-%m"))
        m_total = sum(e["amount"] for e in month_exp)
        over = amount - FIXED_COSTS - m_total
        await update.message.reply_text(
            f"✅ Salaris {eur(amount)} opgeslagen\n\n"
            f"🏠 Vaste lasten: {eur(FIXED_COSTS)}\n"
            f"💸 Variabel: {eur(m_total)}\n"
            f"💵 Over: *{eur(over)}*",
            parse_mode="Markdown"
        )
    except ValueError:
        await update.message.reply_text("Ongeldig bedrag.")

# ── Log food / drinks ─────────────────────────────────────────────────────────
async def cmd_eten(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🌅 Ontbijt", callback_data="meal:breakfast"),
         InlineKeyboardButton("☀️ Lunch", callback_data="meal:lunch")],
        [InlineKeyboardButton("🌙 Diner", callback_data="meal:dinner"),
         InlineKeyboardButton("🍎 Tussendoor", callback_data="meal:snacks")],
    ])
    await update.message.reply_text(
        "🥗 *Maaltijd loggen*\nWelke maaltijd?",
        parse_mode="Markdown",
        reply_markup=keyboard
    )

async def cb_meal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    meal = q.data.split(":")[1]
    context.user_data["meal_key"] = meal
    labels = {"breakfast":"ontbijt","lunch":"lunch","dinner":"diner","snacks":"tussendoortje"}
    await q.edit_message_text(f"Wat at je voor {labels.get(meal,'maaltijd')}?")
    return "AWAIT_MEAL_TEXT"

async def receive_meal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    meal_key = context.user_data.get("meal_key", "snacks")
    time_key = meal_key + "_time"
    db.set_today(meal_key, update.message.text)
    db.set_today(time_key, now_str())
    labels = {"breakfast":"Ontbijt","lunch":"Lunch","dinner":"Diner","snacks":"Tussendoortje"}
    await update.message.reply_text(
        f"✅ {labels.get(meal_key,'Maaltijd')} gelogd om {now_str()}",
    )
    return ConversationHandler.END

# ── Quick log supplements ──────────────────────────────────────────────────────
async def cmd_supp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💊 Creatine ✓", callback_data="supp:cr_done"),
         InlineKeyboardButton("💊 Glutamine ✓", callback_data="supp:gl_done")],
    ])
    data = db.get_today()
    cr = "✅" if data.get("cr_done") else "❌"
    gl = "✅" if data.get("gl_done") else "❌"
    await update.message.reply_text(
        f"💊 *Supplementen vandaag*\n\nCreatine: {cr}\nGlutamine: {gl}",
        parse_mode="Markdown",
        reply_markup=keyboard
    )

async def cb_supp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    key = q.data.split(":")[1]
    db.set_today(key, True)
    db.set_today(key.replace("_done", "_time"), now_str())
    name = "Creatine" if key == "cr_done" else "Glutamine"
    await q.edit_message_text(f"✅ *{name} genomen om {now_str()}!*", parse_mode="Markdown")

# ── Notes ─────────────────────────────────────────────────────────────────────
async def cmd_notitie(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📝 Stuur je notitie:")
    return "AWAIT_NOTE"

async def receive_note(update: Update, context: ContextTypes.DEFAULT_TYPE):
    existing = db.get_today().get("notes", "")
    new_note = (existing + "\n" + update.message.text).strip() if existing else update.message.text
    db.set_today("notes", new_note)
    await update.message.reply_text("✅ Notitie opgeslagen!")
    return ConversationHandler.END

# ── Analyse ───────────────────────────────────────────────────────────────────
async def cmd_analyse(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("🤖 _Even analyseren..._", parse_mode="Markdown")
    analysis = await generate_analysis()
    await msg.edit_text(
        f"🤖 *Jouw daganalyse*\n\n{analysis}",
        parse_mode="Markdown"
    )

# ── Menu ──────────────────────────────────────────────────────────────────────
async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = db.get_today()
    water = data.get("water_total", 0)
    month_exp = db.get_month_expenses(date.today().strftime("%Y-%m"))
    m_total = sum(e["amount"] for e in month_exp)

    keyboard = ReplyKeyboardMarkup([
        ["☀️ /morgen", "😴 /slapen"],
        ["💶 /uitgave", "💧 /water"],
        ["🥗 /eten", "💊 /supp"],
        ["📊 /budget", "✈️ /sparen"],
        ["🤖 /analyse", "📝 /notitie"],
        ["📅 /agenda", "💰 /salaris"],
    ], resize_keyboard=True)

    await update.message.reply_text(
        f"🩺 *Bram's Health*\n\n"
        f"💧 Water: {water}ml\n"
        f"💶 Budget: {eur(m_total)} / {eur(MONTH_BUDGET)}\n"
        f"💊 Creatine: {'✅' if data.get('cr_done') else '❌'}  Glutamine: {'✅' if data.get('gl_done') else '❌'}",
        parse_mode="Markdown",
        reply_markup=keyboard
    )

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.message.reply_text(
        f"🩺 *Welkom bij Bram's Health Bot!*\n\n"
        f"Je chat ID is: `{chat_id}`\n"
        f"_(Zet dit als BRAM\\_CHAT\\_ID in je omgevingsvariabelen)_\n\n"
        f"Gebruik /menu voor alle opties.\n"
        f"Gebruik /morgen voor je ochtend check-in.",
        parse_mode="Markdown"
    )

# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Morning check-in conversation
    morning_conv = ConversationHandler(
        entry_points=[CommandHandler("morgen", cmd_morgen)],
        states={
            ASK_SLEEP_QUALITY: [CallbackQueryHandler(cb_sleep_quality, pattern="^sleep_quality:")],
            ASK_BREATH:        [CallbackQueryHandler(cb_breath, pattern="^breath:")],
            ASK_FEELING:       [CallbackQueryHandler(cb_feeling, pattern="^feeling:")],
            ASK_ENERGY:        [CallbackQueryHandler(cb_energy, pattern="^energy:")],
            ASK_STRESS:        [CallbackQueryHandler(cb_stress, pattern="^stress:")],
            ASK_WAKEUPS:       [CallbackQueryHandler(cb_wakeups, pattern="^wakeups:")],
            ASK_RUSHED:        [CallbackQueryHandler(cb_rushed, pattern="^rushed:")],
        },
        fallbacks=[CommandHandler("cancel", lambda u, c: ConversationHandler.END)],
    )

    # Expense conversation
    expense_conv = ConversationHandler(
        entry_points=[
            CommandHandler("uitgave", cmd_uitgave),
            CallbackQueryHandler(cb_quick_expense, pattern="^quick:"),
        ],
        states={
            ASK_EXPENSE_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_expense_amount)],
            ASK_EXPENSE_CAT:    [CallbackQueryHandler(cb_expense_cat, pattern="^cat:")],
            ASK_EXPENSE_DESC:   [MessageHandler(filters.TEXT, receive_expense_desc),
                                 CommandHandler("skip", receive_expense_desc)],
        },
        fallbacks=[CommandHandler("cancel", lambda u, c: ConversationHandler.END)],
    )

    # Meal conversation
    meal_conv = ConversationHandler(
        entry_points=[CommandHandler("eten", cmd_eten)],
        states={
            "AWAIT_MEAL_TEXT": [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_meal)],
        },
        states_per_user_per_conversation=True,
        fallbacks=[],
    )
    meal_conv.states["AWAIT_MEAL_TEXT_cb"] = [CallbackQueryHandler(cb_meal, pattern="^meal:")]

    # Note conversation
    note_conv = ConversationHandler(
        entry_points=[CommandHandler("notitie", cmd_notitie)],
        states={"AWAIT_NOTE": [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_note)]},
        fallbacks=[],
    )

    app.add_handler(morning_conv)
    app.add_handler(expense_conv)
    app.add_handler(meal_conv)
    app.add_handler(note_conv)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("menu", cmd_menu))
    app.add_handler(CommandHandler("slapen", cmd_slapen))
    app.add_handler(CommandHandler("water", cmd_water))
    app.add_handler(CommandHandler("budget", cmd_budget))
    app.add_handler(CommandHandler("sparen", cmd_sparen))
    app.add_handler(CommandHandler("spaarbedrag", cmd_spaarbedrag))
    app.add_handler(CommandHandler("salaris", cmd_salaris))
    app.add_handler(CommandHandler("supp", cmd_supp))
    app.add_handler(CommandHandler("analyse", cmd_analyse))
    app.add_handler(CallbackQueryHandler(cb_water, pattern="^water:"))
    app.add_handler(CallbackQueryHandler(cb_supp, pattern="^supp:"))
    app.add_handler(CallbackQueryHandler(cb_meal, pattern="^meal:"))
    app.add_handler(CommandHandler("kalender_update", cmd_kalender_update))
    app.add_handler(CommandHandler("agenda", cmd_agenda))

    # Scheduled morning message
    scheduler = AsyncIOScheduler(timezone=TZ)
    scheduler.add_job(
        morning_checkin,
        trigger="cron",
        hour=7, minute=30,
        args=[app]
    )
    scheduler.start()

    logger.info("Bot gestart!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()


# ── iOS Kalender integratie ────────────────────────────────────────────────────
from calendar_handler import (
    parse_calendar_message, format_agenda,
    detect_work_shift, detect_psych_appointment, summarize_for_ai
)

async def cmd_kalender_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Ontvangt kalender data van iOS Shortcut.
    De Shortcut stuurt: /kalender_update gevolgd door events op nieuwe regels.
    Formaat per event: HH:MM-HH:MM | Titel | Kalender naam
    """
    text = update.message.text
    # Verwijder het command zelf
    raw = text.replace("/kalender_update", "").strip()

    if not raw:
        await update.message.reply_text(
            "ℹ️ Geen kalender data ontvangen.\n"
            "Controleer je iOS Shortcut instelling."
        )
        return

    events = parse_calendar_message(raw)
    db.set_today("calendar_events", events)
    db.set_today("calendar_updated", datetime.now(TZ).strftime("%H:%M"))

    # Auto-detecteer werkdienst
    work = detect_work_shift(events)
    if work:
        db.set_today("work_day", True)
        if work.get("start"):
            db.set_today("work_start", work["start"])
        if work.get("end"):
            db.set_today("work_end", work["end"])

    # Auto-detecteer psycholoog
    if detect_psych_appointment(events):
        db.set_today("psych", True)

    formatted = format_agenda(events)
    work_note = f"\n\n🛫 _Werkdienst gedetecteerd en gelogd_" if work else ""
    psych_note = f"\n🧠 _Psycholoog afspraak gedetecteerd_" if detect_psych_appointment(events) else ""

    await update.message.reply_text(
        f"📅 *Agenda bijgewerkt — {len(events)} afspraken*\n\n"
        f"{formatted}"
        f"{work_note}{psych_note}",
        parse_mode="Markdown"
    )


async def cmd_agenda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Toon agenda van vandaag"""
    data = db.get_today()
    events = data.get("calendar_events", [])
    last_update = data.get("calendar_updated", None)

    if not events:
        await update.message.reply_text(
            "📅 *Geen agenda data*\n\n"
            "Je iOS Shortcut heeft nog geen events gestuurd.\n"
            "_Zorg dat de Shortcut draait, of check de SETUP guide._",
            parse_mode="Markdown"
        )
        return

    formatted = format_agenda(events)
    update_str = f"\n\n_Bijgewerkt om {last_update}_" if last_update else ""

    await update.message.reply_text(
        f"📅 *Agenda vandaag*\n\n{formatted}{update_str}",
        parse_mode="Markdown"
    )
