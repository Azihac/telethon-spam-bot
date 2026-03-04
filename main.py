import asyncio
import os
import random
import logging
import sqlite3
from telethon import TelegramClient, events, Button
from telethon.errors import (
    SessionPasswordNeededError, 
    PhoneCodeInvalidError, 
    PasswordHashInvalidError,
    FloodWaitError,
    ChatWriteForbiddenError,
    UserBannedInChannelError
)

# Logging
logging.basicConfig(level=logging.INFO)

# Papkalar va Bazani sozlash
if not os.path.exists('sessions'):
    os.makedirs('sessions')

def init_db():
    conn = sqlite3.connect('accounts.db')
    cursor = conn.cursor()
    cursor.execute('''CREATE TABLE IF NOT EXISTS accounts 
                      (chat_id INTEGER, phone TEXT, session_path TEXT, ad_text TEXT)''')
    conn.commit()
    conn.close()

init_db()

# --- SOZLAMALAR ---
API_ID = 38636842
API_HASH = '1a43445210e0af373ced52bcb435ceb1'
BOT_TOKEN = '8649999421:AAE5v6F3Ctqf7Bx-ob7jvArYhgG1qQzlY1A'
# ------------------

bot = TelegramClient('sessions/main_bot_manager', API_ID, API_HASH)
running_tasks = {} # {session_path: task}

def get_keyboard():
    keys = []
    nums = [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"]]
    for row in nums:
        keys.append([Button.inline(n, data=f"num_{n}") for n in row])
    keys.append([
        Button.inline("❌", data="clear"),
        Button.inline("0", data="num_0"),
        Button.inline("✅ Tasdiqlash", data="verify")
    ])
    return keys

temp_auth = {}

@bot.on(events.NewMessage(pattern='/start'))
async def start(event):
    chat_id = event.chat_id
    conn = sqlite3.connect('accounts.db')
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM accounts WHERE chat_id=?", (chat_id,))
    count = cursor.fetchone()[0]
    conn.close()
    
    await event.respond(
        f"🛡 **Anti-Spam Spammer (Smart-Save)**\n\n"
        f"Bazadagi faol akkauntlaringiz: **{count}** ta\n"
        f"Akkauntlar o'chib ketmaydi va bot o'chsa ham o'zi tiklanadi.",
        buttons=[
            [Button.inline("➕ Yangi akkaunt qo'shish", data="add_acc")],
            [Button.inline("🔄 Jarayonlarni yangilash", data="restart_all")]
        ]
    )

@bot.on(events.CallbackQuery)
async def callback_handler(event):
    chat_id = event.chat_id
    data = event.data.decode('utf-8')

    if data == "add_acc":
        temp_auth[chat_id] = {'step': 'phone', 'code': ""}
        await event.edit("📱 Akkaunt raqamini kiriting (Masalan: +998901234567):")

    elif data.startswith("num_") and chat_id in temp_auth:
        temp_auth[chat_id]['code'] += data.split("_")[1]
        await event.edit(f"Kodni tering: `{temp_auth[chat_id]['code']}`", buttons=get_keyboard())

    elif data == "clear" and chat_id in temp_auth:
        temp_auth[chat_id]['code'] = ""
        await event.edit("Kod tozalandi. Qayta tering:", buttons=get_keyboard())

    elif data == "verify" and chat_id in temp_auth:
        info = temp_auth[chat_id]
        try:
            await info['client'].sign_in(info['phone'], info['code'], phone_code_hash=info['phone_code_hash'])
            await ask_for_ad_text(chat_id)
        except SessionPasswordNeededError:
            temp_auth[chat_id]['step'] = '2fa'
            await event.edit("🔐 2FA parol o'rnatilgan. Parolni chatga yuboring:")
        except PhoneCodeInvalidError:
            await event.answer("❌ Kod noto'g'ri!", alert=True)

    elif data == "restart_all":
        await event.answer("Barcha akkauntlar qayta yuklanmoqda...", alert=False)
        await restart_user_accounts(chat_id)

async def ask_for_ad_text(chat_id):
    temp_auth[chat_id]['step'] = 'get_ad_text'
    await bot.send_message(chat_id, "✅ Akkaunt ulandi! Reklama matnini yuboring:")

@bot.on(events.NewMessage)
async def handle_text(event):
    chat_id = event.chat_id
    if chat_id not in temp_auth: return
    text = event.text
    step = temp_auth[chat_id]['step']

    if step == 'phone':
        session_name = f'sessions/u{chat_id}_{random.randint(10000, 99999)}'
        client = TelegramClient(session_name, API_ID, API_HASH)
        await client.connect()
        try:
            sent_code = await client.send_code_request(text)
            temp_auth[chat_id].update({
                'client': client, 'phone': text, 
                'phone_code_hash': sent_code.phone_code_hash, 
                'step': 'code', 'session': session_name
            })
            await event.respond("Telegram kodini tering:", buttons=get_keyboard())
        except Exception as e:
            await event.respond(f"Xato: {e}")

    elif step == '2fa':
        try:
            await temp_auth[chat_id]['client'].sign_in(password=text)
            await ask_for_ad_text(chat_id)
        except Exception:
            await event.respond("❌ Xato parol.")

    elif step == 'get_ad_text':
        info = temp_auth[chat_id]
        # Bazaga saqlash
        conn = sqlite3.connect('accounts.db')
        cursor = conn.cursor()
        cursor.execute("INSERT INTO accounts VALUES (?, ?, ?, ?)", 
                       (chat_id, info['phone'], info['session'], text))
        conn.commit()
        conn.close()
        
        await event.respond(f"🚀 Akkaunt bazaga qo'shildi va reklama boshlandi!")
        task = asyncio.create_task(auto_spammer(info['client'], text, info['session']))
        running_tasks[info['session']] = task
        del temp_auth[chat_id]

async def auto_spammer(client, text, session_path):
    """Muzlamaydigan asosiy sikl"""
    while True:
        try:
            if not client.is_connected():
                await client.connect()
            
            if not await client.is_user_authorized():
                logging.error(f"Sessiya o'lgan: {session_path}")
                # Bazadan o'chirish
                conn = sqlite3.connect('accounts.db')
                conn.execute("DELETE FROM accounts WHERE session_path=?", (session_path,))
                conn.commit()
                conn.close()
                break

            dialogs = await client.get_dialogs()
            groups = [d for d in dialogs if d.is_group or d.is_channel]
            random.shuffle(groups)

            for group in groups:
                try:
                    await asyncio.sleep(random.uniform(5, 15)) # Har bir guruh orasida pauza
                    await client.send_message(group.id, text)
                except FloodWaitError as e:
                    await asyncio.sleep(e.seconds + 10)
                except Exception:
                    continue
            
            logging.info(f"Sikl tugadi: {session_path}. 10 min kutish.")
            await asyncio.sleep(600) 
            
        except Exception as e:
            logging.error(f"Sikl xatosi: {e}")
            await asyncio.sleep(60)

async def restart_user_accounts(chat_id=None):
    """Bot yoqilganda bazadagi hamma akkauntni ishga tushiradi"""
    conn = sqlite3.connect('accounts.db')
    cursor = conn.cursor()
    if chat_id:
        cursor.execute("SELECT phone, session_path, ad_text FROM accounts WHERE chat_id=?", (chat_id,))
    else:
        cursor.execute("SELECT phone, session_path, ad_text FROM accounts")
    
    rows = cursor.fetchall()
    conn.close()

    for phone, session_path, ad_text in rows:
        if session_path not in running_tasks:
            client = TelegramClient(session_path, API_ID, API_HASH)
            await client.connect()
            if await client.is_user_authorized():
                task = asyncio.create_task(auto_spammer(client, ad_text, session_path))
                running_tasks[session_path] = task
                logging.info(f"Qayta yuklandi: {phone}")

async def main():
    await bot.start(bot_token=BOT_TOKEN)
    print("--- BOT ISHGA TUSHDI ---")
    await restart_user_accounts() # Hamma akkauntlarni bazadan yuklash
    await bot.run_until_disconnected()

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass