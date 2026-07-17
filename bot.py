import logging
import os
import re
import sys
import json
import requests
import io
import asyncio
import time
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

# Enable logging
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

# Config
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API_URL = os.environ.get("API_URL", "")

OWNER_ID = 6021047784
CHANNEL_ID = -1003577527979
GROUP_ID = -1002599309410

CHANNEL_LINK = "https://t.me/+DoN0sPcvut8yMzE0"
GROUP_LINK = "https://t.me/+y00sDNEkFbtiZjc1"

# Credit mark
CREDIT = "@xoxhunterxd"

# Database simulation
DB_FILE = "/data/db.json" if os.path.exists("/data") else "db.json"

def load_db():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r") as f:
                data = json.load(f)
                if "premium" not in data: data["premium"] = {}
                if "banned" not in data: data["banned"] = []
                if "users" not in data: data["users"] = []
                if "stats" not in data: data["stats"] = {"total_checks": 0}
                if "usage_log" not in data: data["usage_log"] = []
                return data
        except Exception:
            pass
    return {"premium": {}, "banned": [], "users": [], "stats": {"total_checks": 0}, "usage_log": []}

def save_db(db):
    try:
        with open(DB_FILE, "w") as f:
            json.dump(db, f, indent=4)
    except Exception as e:
        logger.error(f"Error saving db: {e}")

db = load_db()

def log_user_activity(user_id: int):
    if user_id not in db["users"]:
        db["users"].append(user_id)
    
    db["usage_log"].append({
        "user_id": user_id,
        "timestamp": datetime.now().isoformat()
    })
    day_ago = datetime.now() - timedelta(hours=24)
    db["usage_log"] = [
        item for item in db["usage_log"]
        if datetime.fromisoformat(item["timestamp"]) > day_ago
    ]
    save_db(db)

def get_stats_summary() -> dict:
    now = datetime.now()
    one_hour_ago = now - timedelta(hours=1)
    twenty_four_hours_ago = now - timedelta(hours=24)
    
    active_1h = set()
    active_24h = set()
    
    for item in db["usage_log"]:
        ts = datetime.fromisoformat(item["timestamp"])
        if ts > one_hour_ago:
            active_1h.add(item["user_id"])
        if ts > twenty_four_hours_ago:
            active_24h.add(item["user_id"])
            
    return {
        "total_users": len(db["users"]),
        "active_1h": len(active_1h),
        "active_24h": len(active_24h),
        "total_checks": db["stats"].get("total_checks", 0),
        "total_premium": len(db["premium"]),
        "total_banned": len(db["banned"])
    }

def increment_checks(count=1):
    db["stats"]["total_checks"] = db["stats"].get("total_checks", 0) + count
    save_db(db)

def is_user_premium(user_id: int) -> bool:
    if user_id == OWNER_ID:
        return True
    uid_str = str(user_id)
    if uid_str in db["premium"]:
        expiry_str = db["premium"][uid_str]
        try:
            expiry_date = datetime.fromisoformat(expiry_str)
            if datetime.now() < expiry_date:
                return True
        except Exception:
            pass
    return False

def get_premium_time_left(user_id: int) -> str:
    if user_id == OWNER_ID:
        return "Unlimited (Owner)"
    uid_str = str(user_id)
    if uid_str in db["premium"]:
        expiry_str = db["premium"][uid_str]
        try:
            expiry_date = datetime.fromisoformat(expiry_str)
            diff = expiry_date - datetime.now()
            if diff.total_seconds() > 0:
                hours = int(diff.total_seconds() // 3600)
                minutes = int((diff.total_seconds() % 3600) // 60)
                return f"{diff.days} days, {hours % 24} hours, {minutes} minutes"
        except Exception:
            pass
    return "Expired / None"

def is_banned(user_id: int) -> bool:
    return user_id in db["banned"]

thread_pool = ThreadPoolExecutor(max_workers=20)

def get_bin_info(bin_number: str) -> dict:
    try:
        res = requests.get(f"https://bins.antipublic.cc/bins/{bin_number}", timeout=5)
        if res.status_code == 200:
            data = res.json()
            return {
                "brand": data.get("brand", "UNKNOWN").upper(),
                "type": data.get("type", "UNKNOWN").upper(),
                "level": data.get("level", "UNKNOWN").upper(),
                "issuer": data.get("bank", "UNKNOWN").upper(),
                "country": data.get("country", "UNKNOWN").upper(),
                "flag": data.get("country_flag", "")
            }
    except Exception:
        pass

    try:
        res = requests.get(f"https://api.juspay.in/cardbins/{bin_number}", timeout=5)
        if res.status_code == 200:
            data = res.json()
            return {
                "brand": data.get("card_brand", "UNKNOWN").upper(),
                "type": data.get("card_type", "UNKNOWN").upper(),
                "level": data.get("card_class", "UNKNOWN").upper(),
                "issuer": data.get("bank_name", "UNKNOWN").upper(),
                "country": data.get("country_code", "UNKNOWN").upper(),
                "flag": ""
            }
    except Exception:
        pass

    return {
        "brand": "UNKNOWN",
        "type": "UNKNOWN",
        "level": "UNKNOWN",
        "issuer": "UNKNOWN",
        "country": "UNKNOWN",
        "flag": ""
    }

async def check_membership(app: Application, user_id: int) -> bool:
    if user_id == OWNER_ID:
        return True
    try:
        member_chan = await app.bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        if member_chan.status in ['left', 'kicked']:
            return False
        member_grp = await app.bot.get_chat_member(chat_id=GROUP_ID, user_id=user_id)
        if member_grp.status in ['left', 'kicked']:
            return False
        return True
    except Exception as e:
        logger.error(f"Error checking membership: {e}")
        return False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if is_banned(user_id):
        await update.message.reply_text("You are banned from using this bot.", reply_to_message_id=update.message.message_id)
        return

    log_user_activity(user_id)
    is_joined = await check_membership(context.application, user_id)
    
    if is_joined:
        await update.message.reply_text(
            "Welcome to Raven Bot!\n\n"
            "**Available Commands:**\n"
            "• `/chk cc|mm|yy|cvv` - Check a single card (Allowed for everyone)\n"
            "• `/mchk` - Mass check cards (Group limit: 10 cards, File: Premium only)\n"
            "• `/bin BIN` - Lookup BIN info (Min 6 digits)\n"
            "• `/help` - Show help menu & owner contact details\n\n"
            f"Bot by {CREDIT}",
            reply_to_message_id=update.message.message_id,
            parse_mode="Markdown"
        )
    else:
        keyboard = [
            [
                InlineKeyboardButton("Join Channel 📢", url=CHANNEL_LINK),
                InlineKeyboardButton("Join Group 👥", url=GROUP_LINK)
            ],
            [
                InlineKeyboardButton("Verify ✅", callback_data="verify_join")
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "Please join our Channel and Group to use the bot!",
            reply_markup=reply_markup,
            reply_to_message_id=update.message.message_id
        )

async def verify_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    is_joined = await check_membership(context.application, user_id)
    
    if is_joined:
        await query.edit_message_text(
            f"Success! Join verification completed. Use /chk, /mchk or /bin commands.\n\nBot by {CREDIT}"
        )
    else:
        keyboard = [
            [
                InlineKeyboardButton("Join Channel 📢", url=CHANNEL_LINK),
                InlineKeyboardButton("Join Group 👥", url=GROUP_LINK)
            ],
            [
                InlineKeyboardButton("Verify ✅", callback_data="verify_join")
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text(
            "Please join both links before clicking verify!",
            reply_markup=reply_markup
        )

async def help_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if is_banned(user_id):
        return
    log_user_activity(user_id)
    
    help_text = (
        "🤖 **Raven Bot - Help & Support** 🤖\n\n"
        "**Regular User Commands:**\n"
        "• `/chk cc|mm|yy|cvv` - Verify details of a single card.\n"
        "• `/bin <number>` - Extract details for any 6+ digit BIN.\n"
        "• `/mchk <cards>` - Check up to 10 cards in support group.\n\n"
        "**Premium User Benefits:**\n"
        "• Check up to 2000 cards concurrently using mass check files.\n"
        "• Filter outputs, clean formatting, and run on high priority threads.\n\n"
        f"📩 For query, pricing, and premium setup, contact Owner: {CREDIT}\n\n"
        f"Bot by {CREDIT}"
    )
    
    keyboard = [
        [InlineKeyboardButton("Contact Support/Owner 👑", url=f"https://t.me/{CREDIT.replace('@','')}")],
        [InlineKeyboardButton("Official Group 👥", url=GROUP_LINK)]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        help_text,
        reply_markup=reply_markup,
        reply_to_message_id=update.message.message_id,
        parse_mode="Markdown"
    )

async def bin_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if is_banned(user_id):
        return
    is_joined = await check_membership(context.application, user_id)
    if not is_joined:
        await update.message.reply_text("Please join our Channel and Group first to use the bot!", reply_to_message_id=update.message.message_id)
        return

    log_user_activity(user_id)
    text = ""
    if context.args:
        text = " ".join(context.args)
    elif update.message.reply_to_message:
        text = update.message.reply_to_message.text or ""

    match = re.search(r'\b\d{6,8}\b', text)
    if not match:
        await update.message.reply_text("Please provide a valid BIN! (Minimum 6 digits). Example: `/bin 515676`", reply_to_message_id=update.message.message_id)
        return

    bin_num = match.group(0)
    sent_msg = await update.message.reply_text(f"Looking up BIN `{bin_num}`...", reply_to_message_id=update.message.message_id)
    
    bin_info = get_bin_info(bin_num)
    flag_suffix = f" {bin_info['flag']}" if bin_info["flag"] else ""
    
    output = (
        f"🔍 **BIN Lookup Result**\n\n"
        f"𝐁𝐈𝐍: `{bin_num}`\n"
        f"𝗜𝗻𝗳𝗼: {bin_info['brand']} - {bin_info['type']} - {bin_info['level']}\n"
        f"𝐈𝐬𝐬𝐮𝐞𝐫: {bin_info['issuer']}\n"
        f"𝐂𝐨𝐮𝐧𝐭𝐫𝐲: {bin_info['country']}{flag_suffix}\n\n"
        f"Bot by {CREDIT}"
    )
    await sent_msg.edit_text(output, parse_mode="Markdown")

def parse_cards_from_text(text: str) -> list:
    lines = text.split('\n')
    cards = []
    for line in lines:
        match = re.search(r'(\d{15,16})\D+(\d{2})\D+(\d{2,4})\D+(\d{3,4})', line)
        if match:
            cards.append(f"{match.group(1)}|{match.group(2)}|{match.group(3)}|{match.group(4)}")
        else:
            match_alt = re.search(r'(\d{15,16})[\s|:|/|,]+(\d{2})[\s|:|/|,]+(\d{2,4})[\s|:|/|,]+(\d{3,4})', line)
            if match_alt:
                cards.append(f"{match_alt.group(1)}|{match_alt.group(2)}|{match_alt.group(3)}|{match_alt.group(4)}")
    return cards

def request_checker_api(card_query: str) -> dict:
    try:
        res = requests.get(f"{API_URL}{card_query}", timeout=25)
        if res.status_code == 200:
            return res.json()
    except Exception:
        pass
    return {"card": card_query, "gateway": "Braintree Auth", "response": "API Request Failed ❌", "time": "0s"}

async def chk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if is_banned(user_id):
        return
    is_joined = await check_membership(context.application, user_id)
    if not is_joined:
        return

    log_user_activity(user_id)
    text = ""
    if context.args:
        text = " ".join(context.args)
    elif update.message.reply_to_message:
        text = update.message.reply_to_message.text or ""
        if not text and update.message.reply_to_message.caption:
            text = update.message.reply_to_message.caption

    if not text:
        await update.message.reply_text("Please provide card details! Example: `/chk cc|mm|yy|cvv`", reply_to_message_id=update.message.message_id)
        return

    match = re.search(r'(\d{15,16})\D+(\d{2})\D+(\d{2,4})\D+(\d{3,4})', text)
    if not match:
        match = re.search(r'(\d{15,16})[\s|:|/|,]+(\d{2})[\s|:|/|,]+(\d{2,4})[\s|:|/|,]+(\d{3,4})', text)
    
    if not match:
        all_digits = re.findall(r'\d+', text)
        if len(all_digits) >= 4:
            for i in range(len(all_digits) - 3):
                if len(all_digits[i]) in (15, 16):
                    cc = all_digits[i]
                    mm = all_digits[i+1]
                    yy = all_digits[i+2]
                    cvv = all_digits[i+3]
                    if len(mm) == 2 and len(yy) in (2, 4) and len(cvv) in (3, 4):
                        match = True
                        break
            if not match:
                await update.message.reply_text("Could not parse card details properly! Use cc|mm|yy|cvv format.", reply_to_message_id=update.message.message_id)
                return
        else:
            await update.message.reply_text("Could not parse card details properly! Use cc|mm|yy|cvv format.", reply_to_message_id=update.message.message_id)
            return
    else:
        cc, mm, yy, cvv = match.groups()

    card_query = f"{cc}|{mm}|{yy}|{cvv}"
    bin_num = cc[:6]
    
    # Custom Checking Card status in Bold
    sent_msg = await update.message.reply_text(f"**Checking your card...**", reply_to_message_id=update.message.message_id, parse_mode="Markdown")
    
    loop = asyncio.get_running_loop()
    bin_future = loop.run_in_executor(None, get_bin_info, bin_num)
    api_future = loop.run_in_executor(None, request_checker_api, card_query)
    
    try:
        bin_info, api_res = await asyncio.gather(bin_future, api_future)
        response_msg = api_res.get("response", "No response")
        
        if "error saving your payment method. reason:" in response_msg.lower():
            prefix_match = re.search(r'reason:\s*(.*)', response_msg, re.IGNORECASE)
            if prefix_match:
                response_msg = prefix_match.group(1).strip()
                
        gateway = api_res.get("gateway", "Braintree Auth")
        elapsed = api_res.get("time", "0.0s")
        
        status_header = "𝐀𝐩𝐩𝐫𝐨𝐯𝐞𝐝 ✅" if "approved" in response_msg.lower() else "𝐃𝐞𝐜𝐥𝐢𝐧𝐞𝐝 ❌"
        flag_suffix = f" {bin_info['flag']}" if bin_info["flag"] else ""
        
        increment_checks(1)
        
        # New formatted card response layout
        output = (
            f"{status_header}\n"
            f"--------------------\n"
            f"Card: `{card_query}`\n"
            f"Response: {response_msg}\n"
            f"--------------------\n"
            f"𝐁𝐈𝐍: `{bin_num}`\n"
            f"𝗜𝗻𝗳𝗼: {bin_info['brand']} - {bin_info['type']} - {bin_info['level']}\n"
            f"𝐈𝐬𝐬𝐮𝐞𝐫: {bin_info['issuer']}\n"
            f"𝐂𝐨𝐮𝐧𝐭𝐫𝐲: {bin_info['country']}{flag_suffix}\n\n"
            f"⏱ Time: {elapsed}\n\n"
            f"Bot by {CREDIT}"
        )
        await sent_msg.edit_text(output, parse_mode="Markdown")
    except Exception as e:
        err_msg = str(e)
        err_msg = re.sub(r'https?://[^\s\'"\]]+', 'API_SERVER', err_msg)
        await sent_msg.edit_text(f"Error connecting to checker: {err_msg}\n\nBot by {CREDIT}")

async def mchk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if is_banned(user_id):
        return
    is_joined = await check_membership(context.application, user_id)
    if not is_joined:
        await update.message.reply_text("Please join our Channel and Group first to use the bot!", reply_to_message_id=update.message.message_id)
        return

    log_user_activity(user_id)
    is_premium = is_user_premium(user_id)
    chat_type = update.effective_chat.type
    
    is_file_input = False
    if update.message.reply_to_message and update.message.reply_to_message.document:
        is_file_input = True
        
    if chat_type == "private" and not is_premium:
        keyboard = [[InlineKeyboardButton("Support Group 👥", url=GROUP_LINK)]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "❌ Mass check is only enabled for free users inside the support Group!\n"
            "Buy Premium to run mass checks in private DM.",
            reply_markup=reply_markup,
            reply_to_message_id=update.message.message_id
        )
        return

    if is_file_input and not is_premium:
        await update.message.reply_text("❌ Mass check via File is only allowed for Premium Users!", reply_to_message_id=update.message.message_id)
        return

    cards = []
    
    if context.args:
        text = " ".join(context.args)
        cards = parse_cards_from_text(text)
    elif update.message.reply_to_message and update.message.reply_to_message.document:
        doc = update.message.reply_to_message.document
        file_obj = await context.bot.get_file(doc.file_id)
        file_bytes = await file_obj.download_as_bytearray()
        text = file_bytes.decode('utf-8', errors='ignore')
        cards = parse_cards_from_text(text)
    elif update.message.reply_to_message and update.message.reply_to_message.text:
        text = update.message.reply_to_message.text
        cards = parse_cards_from_text(text)
        
    if not cards:
        await update.message.reply_text(
            "Please provide cards or reply to a text file for mass check!\nExample: `/mchk cc|mm|yy|cvv\\nsecond_card|...`",
            reply_to_message_id=update.message.message_id
        )
        return

    if user_id != OWNER_ID:
        if is_file_input or is_premium:
            if len(cards) > 2000:
                await update.message.reply_text("❌ Maximum 2000 cards limit per file check!", reply_to_message_id=update.message.message_id)
                return
        else:
            if update.effective_chat.id != GROUP_ID:
                keyboard = [[InlineKeyboardButton("Support Group 👥", url=GROUP_LINK)]]
                reply_markup = InlineKeyboardMarkup(keyboard)
                await update.message.reply_text(
                    "❌ Mass check is only enabled for free users inside the support Group!",
                    reply_markup=reply_markup,
                    reply_to_message_id=update.message.message_id
                )
                return
            if len(cards) > 10:
                cards = cards[:10]
                await update.message.reply_text("⚠️ Free users are limited to checking 10 cards at a time. Truncating list...", reply_to_message_id=update.message.message_id)

    total = len(cards)
    
    # Custom status message in Bold
    status_msg = await update.message.reply_text(f"**Checking your cards...**", reply_to_message_id=update.message.message_id, parse_mode="Markdown")
    
    start_time = time.time()
    
    loop = asyncio.get_running_loop()
    tasks = []
    for card in cards:
        tasks.append(loop.run_in_executor(thread_pool, request_checker_api, card))
        
    results = await asyncio.gather(*tasks)
    
    approved_cards = []
    declined_cards = []
    
    for res in results:
        card = res.get("card")
        response_msg = res.get("response", "No Response")
        if "error saving your payment method. reason:" in response_msg.lower():
            prefix_match = re.search(r'reason:\s*(.*)', response_msg, re.IGNORECASE)
            if prefix_match:
                response_msg = prefix_match.group(1).strip()
        
        status_line = f"{card} -> {response_msg}"
        if "approved" in response_msg.lower():
            approved_cards.append(status_line)
        else:
            declined_cards.append(status_line)

    approved_count = len(approved_cards)
    declined_count = len(declined_cards)
    elapsed_time = f"{time.time() - start_time:.1f}s"
    
    increment_checks(total)
    
    # Auto-Clean processing status message: delete the status message before printing results
    try:
        await status_msg.delete()
    except Exception:
        pass
    
    if is_file_input or is_premium or user_id == OWNER_ID:
        full_report_str = (
            f"--- MASS CHECK FULL REPORT ---\n"
            f"Total Checked: {total}\n"
            f"Approved: {approved_count}\n"
            f"Declined: {declined_count}\n\n"
            f"--- ALL CARDS STATUS ---\n" + "\n".join(approved_cards + declined_cards) +
            f"\n\nReport generated by {CREDIT}"
        )
        
        bio = io.BytesIO(full_report_str.encode('utf-8'))
        bio.name = "mass_chk_report.txt"
        
        time_left_str = get_premium_time_left(user_id)
        chat_display_lines = [
            f"📊 **Mass Check Completed!**\n",
            f"✅ **Approved**: {approved_count}",
            f"❌ **Declined**: {declined_count}",
            f"⏳ **Time Left**: {time_left_str}\n",
            f"⏱ **Total Time**: {elapsed_time}",
            f"🔥 **Approved Cards List**:"
        ]
        
        if approved_count > 0:
            for ac in approved_cards:
                chat_display_lines.append(f"`{ac}`")
        else:
            chat_display_lines.append("No approved cards found in this batch.")
            
        chat_display_lines.append(f"\nBot by {CREDIT}")
        
        await update.message.reply_document(
            document=bio,
            caption="\n".join(chat_display_lines),
            reply_to_message_id=update.message.message_id
        )
    else:
        # Standard chat list output formatting when cards < 10 or free users
        output_lines = [
            f"📊 **Mass Check Results (Total: {total})**\n",
            f"✅ **Approved**: {approved_count}",
            f"❌ **Declined**: {declined_count}\n"
        ]
        for idx, res in enumerate(results):
            card = res.get("card")
            response_msg = res.get("response", "No Response")
            if "error saving your payment method. reason:" in response_msg.lower():
                prefix_match = re.search(r'reason:\s*(.*)', response_msg, re.IGNORECASE)
                if prefix_match:
                    response_msg = prefix_match.group(1).strip()
            status_icon = "🟢 Approved" if "approved" in response_msg.lower() else "🔴 Declined"
            output_lines.append(
                f"{idx+1}. Card: `{card}`\n"
                f"Response: {response_msg}\n"
                f"--------------------"
            )
            
        output_lines.append(f"\n⏱ **Total Time**: {elapsed_time}")
        output_lines.append(f"Bot by {CREDIT}")
        await update.message.reply_text("\n".join(output_lines), parse_mode="Markdown", reply_to_message_id=update.message.message_id)

# Admin & Owner commands
async def add_premium(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        return
        
    if len(context.args) < 2:
        await update.message.reply_text("Usage: `/add userid days`", reply_to_message_id=update.message.message_id)
        return
        
    try:
        target_id = str(int(context.args[0]))
        days = int(context.args[1])
    except ValueError:
        await update.message.reply_text("Invalid inputs. User ID and Days must be numbers.", reply_to_message_id=update.message.message_id)
        return
        
    expiry = datetime.now() + timedelta(days=days)
    db["premium"][target_id] = expiry.isoformat()
    save_db(db)
    
    await update.message.reply_text(
        f"✅ User `{target_id}` has been granted Premium status for `{days}` days.\nExpiry: `{expiry.strftime('%Y-%m-%d %H:%M:%S')}`\n\nBot by {CREDIT}",
        reply_to_message_id=update.message.message_id,
        parse_mode="Markdown"
    )

async def remove_premium(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        return
        
    if not context.args:
        await update.message.reply_text("Usage: `/remove userid`", reply_to_message_id=update.message.message_id)
        return
        
    target_id = str(context.args[0])
    if target_id in db["premium"]:
        del db["premium"][target_id]
        save_db(db)
        await update.message.reply_text(f"❌ User `{target_id}` Premium status removed.\n\nBot by {CREDIT}", reply_to_message_id=update.message.message_id, parse_mode="Markdown")
    else:
        await update.message.reply_text("User is not a premium member.", reply_to_message_id=update.message.message_id)

async def ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        return
        
    if not context.args:
        await update.message.reply_text("Usage: `/ban userid`", reply_to_message_id=update.message.message_id)
        return
        
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid User ID.", reply_to_message_id=update.message.message_id)
        return
        
    if target_id not in db["banned"]:
        db["banned"].append(target_id)
        save_db(db)
        await update.message.reply_text(f"🚫 User `{target_id}` has been banned.\n\nBot by {CREDIT}", reply_to_message_id=update.message.message_id, parse_mode="Markdown")
    else:
        await update.message.reply_text("User is already banned.", reply_to_message_id=update.message.message_id)

async def unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        return
        
    if not context.args:
        await update.message.reply_text("Usage: `/unban userid`", reply_to_message_id=update.message.message_id)
        return
        
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid User ID.", reply_to_message_id=update.message.message_id)
        return
        
    if target_id in db["banned"]:
        db["banned"].remove(target_id)
        save_db(db)
        await update.message.reply_text(f"✅ User `{target_id}` has been unbanned.\n\nBot by {CREDIT}", reply_to_message_id=update.message.message_id, parse_mode="Markdown")
    else:
        await update.message.reply_text("User is not banned.", reply_to_message_id=update.message.message_id)

async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        return
        
    stats = get_stats_summary()
    
    stats_text = (
        "📊 **Raven Bot Statistics** 📊\n\n"
        f"• **Total Tracked Users**: {stats['total_users']}\n"
        f"• **Active Users (Last 1 Hour)**: {stats['active_1h']}\n"
        f"• **Active Users (Last 24 Hours)**: {stats['active_24h']}\n"
        f"• **Total Cards Checked**: {stats['total_checks']}\n"
        f"• **Premium Users**: {stats['total_premium']}\n"
        f"• **Banned Users**: {stats['total_banned']}\n\n"
        f"Bot by {CREDIT}"
    )
    await update.message.reply_text(stats_text, reply_to_message_id=update.message.message_id, parse_mode="Markdown")

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        return
        
    if not context.args and not (update.message.reply_to_message and update.message.reply_to_message.text):
        await update.message.reply_text("Usage: `/broadcast message` or reply to a message with `/broadcast`", reply_to_message_id=update.message.message_id)
        return
        
    broadcast_msg = ""
    if context.args:
        broadcast_msg = " ".join(context.args)
    else:
        broadcast_msg = update.message.reply_to_message.text
        
    status_msg = await update.message.reply_text("Sending broadcast message to all users... Please wait.", reply_to_message_id=update.message.message_id)
    
    success = 0
    fail = 0
    
    for uid in db["users"]:
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=f"📢 **Raven Bot Broadcast** 📢\n\n{broadcast_msg}\n\nBot by {CREDIT}",
                parse_mode="Markdown"
            )
            success += 1
            await asyncio.sleep(0.05)
        except Exception:
            fail += 1
            
    await status_msg.edit_text(
        f"📢 **Broadcast Completed!**\n\n"
        f"✅ Sent: {success}\n"
        f"❌ Failed: {fail}\n\n"
        f"Bot by {CREDIT}"
    )

def main():
    if not TOKEN:
        logger.error("No TELEGRAM_BOT_TOKEN environment variable provided.")
        sys.exit(1)
        
    app = Application.builder().token(TOKEN).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("chk", chk))
    app.add_handler(CommandHandler("mchk", mchk))
    app.add_handler(CommandHandler("bin", bin_lookup))
    app.add_handler(CommandHandler("help", help_menu))
    app.add_handler(CommandHandler("add", add_premium))
    app.add_handler(CommandHandler("remove", remove_premium))
    app.add_handler(CommandHandler("ban", ban_user))
    app.add_handler(CommandHandler("unban", unban_user))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("broadcast", broadcast_cmd))
    app.add_handler(CallbackQueryHandler(verify_join_callback, pattern="verify_join"))
    
    logger.info("Bot starting...")
    app.run_polling()

if __name__ == "__main__":
    main()
