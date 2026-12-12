import sys, glob, importlib, logging, logging.config, pytz, asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Get logging configurations
logging.config.fileConfig('logging.conf')
logging.getLogger().setLevel(logging.INFO)
logging.getLogger("pyrogram").setLevel(logging.ERROR)
# Show FloodWait sleeps ("Waiting for N seconds before continuing ...") and
# retries in the logs. They are logged at WARNING by this one module, and the
# line above was hiding them, so flood waits were invisible.
logging.getLogger("pyrogram.session.session").setLevel(logging.WARNING)
logging.getLogger("cinemagoer").setLevel(logging.ERROR)

from pyrogram import Client, idle
from database.users_chats_db import db
from info import *
from utils import temp
from typing import Union, Optional, AsyncGenerator
from Script import script 
from datetime import date, datetime 
from aiohttp import web
from plugins import web_server
from plugins.clone import restart_bots

from TechVJ.bot import TechVJBot
from TechVJ.bot.ask_patch import attach_listener
from TechVJ.util.keepalive import ping_server
from TechVJ.bot.clients import initialize_clients

# ── Second bot: @Goflix_AdminBot ────────────────────────────────────────
# Handles payment screenshots + admin approve/reject buttons (see
# admin_plugins/payment_approval.py). Uses Pyrogram's own built-in plugin
# loader (plugins=dict(root=...)), which — unlike the manual glob loader
# below for TechVJBot — walks subfolders too, and only loads what's in
# admin_plugins/, so nothing here gets double-registered on the main bot.
# If ADMIN_BOT_TOKEN isn't set, this bot just doesn't start; everything
# else keeps working as before.
AdminBot = Client(
    name="GoflixAdminBot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=ADMIN_BOT_TOKEN,
    plugins=dict(root="admin_plugins"),
) if ADMIN_BOT_TOKEN else None
if AdminBot:
    # Registers the group=-1 resolver handler that completes the future
    # created by AdminBot.ask(...) (see payment_approval.py's screenshot
    # flow). Without this, AdminBot.ask()/.listen() exist as methods
    # (patched onto the Client class globally) but nothing ever captures
    # the user's incoming photo, so the "Waiting for your screenshot…"
    # ask() call just times out after 10 minutes and the screenshot is
    # never processed.
    attach_listener(AdminBot)

ppath = "plugins/*.py"
files = glob.glob(ppath)
TechVJBot.start()
# Set the bot's username right after login - BEFORE the plugin loading in start() below is finished.
# A button pressed in the first seconds after a restart used to build
# "https://telegram.me/None?start=..." and Telegram answered 400 URL_INVALID.
try:
    temp.U_NAME = TechVJBot.me.username
    temp.B_NAME = TechVJBot.me.first_name
    temp.B_LINK = f"https://t.me/{TechVJBot.me.username}"
    temp.ME = TechVJBot.me.id
except Exception:
    pass            # start() below still sets all of these
if AdminBot:
    AdminBot.start()
loop = asyncio.get_event_loop()
# Bigger default executor for every asyncio.to_thread() call (settings, users...).
loop.set_default_executor(ThreadPoolExecutor(max_workers=64))


async def start():
    print('\n')
    print('Initalizing Your Bot')
    bot_info = await TechVJBot.get_me()
    await initialize_clients()
    if AdminBot:
        admin_bot_info = await AdminBot.get_me()
        print(f"Goflix_AdminBot started as @{admin_bot_info.username}")
    for name in files:
        with open(name) as a:
            patt = Path(a.name)
            plugin_name = patt.stem.replace(".py", "")
            plugins_dir = Path(f"plugins/{plugin_name}.py")
            import_path = "plugins.{}".format(plugin_name)
            spec = importlib.util.spec_from_file_location(import_path, plugins_dir)
            load = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(load)
            sys.modules["plugins." + plugin_name] = load
            print("Tech VJ Imported => " + plugin_name)
    #if ON_HEROKU:
        #asyncio.create_task(ping_server())
    # SPEED FIX: make sure user / premium lookups use an index (background, never blocks startup)
    asyncio.create_task(db.ensure_speed_indexes())
    # SPEED FIX: connect every cluster, load active premium users and old-cluster key lists in the background
    asyncio.create_task(db.warm_up())
    # DELIVERY-SPEED FIX: load everyone who is verified today into memory (no per-click database read)
    from utils import warm_verified_cache
    asyncio.create_task(warm_verified_cache())
    b_users, b_chats = await db.get_banned()
    temp.BANNED_USERS = b_users
    temp.BANNED_CHATS = b_chats
    me = await TechVJBot.get_me()
    temp.BOT = TechVJBot
    temp.ME = me.id
    temp.U_NAME = me.username
    temp.B_NAME = me.first_name
    temp.B_LINK = f"https://t.me/{me.username}"
    logging.info(script.LOGO)
    tz = pytz.timezone('Asia/Kolkata')
    today = date.today()
    now = datetime.now(tz)
    time = now.strftime("%H:%M:%S %p")
    try:
        await TechVJBot.send_message(chat_id=LOG_CHANNEL, text=script.RESTART_TXT.format(today, time))
    except:
        print("Make Your Bot Admin In Log Channel With Full Rights")
    for ch in CHANNELS:
        try:
            k = await TechVJBot.send_message(chat_id=ch, text="**Bot Restarted**")
            await k.delete()
        except:
            print("Make Your Bot Admin In File Channels With Full Rights")
    try:
        k = await TechVJBot.send_message(chat_id=AUTH_CHANNEL, text="**Bot Restarted**")
        await k.delete()
    except:
        print("Make Your Bot Admin In Force Subscribe Channel With Full Rights")
    if CLONE_MODE == True:
        print("Restarting All Clone Bots.......")
        await restart_bots()
        print("Restarted All Clone Bots.")

    # Background task: hourly check for premium users expiring within 24h
    # (sends a one-time reminder) and users whose premium expired within
    # the last 24h (sends a one-time thank-you + "buy again" message).
    from plugins.commands import premium_expiry_notifier
    asyncio.create_task(premium_expiry_notifier(TechVJBot))
    print("Started premium expiry notifier background task.")

    app = web.AppRunner(await web_server())
    await app.setup()
    bind_address = "0.0.0.0"
    await web.TCPSite(app, bind_address, PORT).start()
    await idle()


if __name__ == '__main__':
    try:
        loop.run_until_complete(start())
    except KeyboardInterrupt:
        logging.info('Service Stopped Bye 👋')
