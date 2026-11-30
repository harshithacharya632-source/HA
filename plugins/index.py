

import logging, re, asyncio, os, time
from utils import temp
from info import ADMINS
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.errors.exceptions.bad_request_400 import ChannelInvalid, ChatAdminRequired, UsernameInvalid, UsernameNotModified
from info import INDEX_REQ_CHANNEL as LOG_CHANNEL
from database.ia_filterdb import save_file, clean_file_name
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
lock = asyncio.Lock()

# How many files are saved at the SAME time while indexing. Higher = faster but more load on the
# MongoDB clusters (searches share them). 8 is a good start; change it with the INDEX_CONCURRENCY
# variable in Koyeb (1 = one after another like before, maximum 16).
INDEX_CONCURRENCY = max(1, min(16, int(os.environ.get("INDEX_CONCURRENCY", "8"))))
# The progress message is edited at most once per this many seconds. Telegram punishes frequent
# edits with a FLOOD_WAIT of HOURS on every edit the bot makes, so this is kept low on purpose
# (30 s = 2 edits per minute). Saving speed does NOT depend on it. Minimum 10 seconds.
PROGRESS_EVERY_S = max(10, int(os.environ.get("INDEX_PROGRESS_SECONDS", "30")))
# A flood wait longer than this while fetching messages stops the indexing with a "continue with
# /setskip" message instead of leaving the bot waiting for hours.
MAX_AUTO_WAIT_S = 300

@Client.on_callback_query(filters.regex(r'^index'))
async def index_files(bot, query):
    if query.data.startswith('index_cancel'):
        temp.CANCEL = True
        return await query.answer("Cancelling Indexing")
    _, raju, chat, lst_msg_id, from_user = query.data.split("#")
    if raju == 'reject':
        await query.message.delete()
        await bot.send_message(
            int(from_user),
            f'Your Submission for indexing {chat} has been decliened by our moderators.',
            reply_to_message_id=int(lst_msg_id)
        )
        return

    if lock.locked():
        return await query.answer('Wait until previous process complete.', show_alert=True)
    msg = query.message

    await query.answer('Processing...⏳', show_alert=True)
    if int(from_user) not in ADMINS:
        await bot.send_message(
            int(from_user),
            f'Your Submission for indexing {chat} has been accepted by our moderators and will be added soon.',
            reply_to_message_id=int(lst_msg_id)
        )
    try:
        await msg.edit(
            "Starting Indexing",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton('Cancel', callback_data='index_cancel')]]
            )
        )
    except Exception as e:
        # e.g. Telegram's edit limit (FloodWait): only the status text is lost, indexing must still start
        logger.warning(f"index: could not edit the 'Starting Indexing' message: {e}")
    try:
        chat = int(chat)
    except:
        chat = chat
    await index_files_to_db(int(lst_msg_id), chat, msg, bot)


@Client.on_message(filters.private & filters.command('index'))
async def send_for_index(bot, message):
    vj = await bot.ask(message.chat.id, "**Now Send Me Your Channel Last Post Link Or Forward A Last Message From Your Index Channel.\n\nAnd You Can Set Skip Number By - /setskip yourskipnumber**")
    if vj.forward_from_chat and vj.forward_from_chat.type == enums.ChatType.CHANNEL:
        last_msg_id = vj.forward_from_message_id
        chat_id = vj.forward_from_chat.username or vj.forward_from_chat.id
    elif vj.text:
        regex = re.compile("(https://)?(t\.me/|telegram\.me/|telegram\.dog/)(c/)?(\d+|[a-zA-Z_0-9]+)/(\d+)$")
        match = regex.match(vj.text)
        if not match:
            return await vj.reply('Invalid link\n\nTry again by /index')
        chat_id = match.group(4)
        last_msg_id = int(match.group(5))
        if chat_id.isnumeric():
            chat_id  = int(("-100" + chat_id))
    else:
        return
    try:
        await bot.get_chat(chat_id)
    except ChannelInvalid:
        return await vj.reply('This may be a private channel / group. Make me an admin over there to index the files.')
    except (UsernameInvalid, UsernameNotModified):
        return await vj.reply('Invalid Link specified.')
    except Exception as e:
        logger.exception(e)
        return await vj.reply(f'Errors - {e}')
    try:
        k = await bot.get_messages(chat_id, last_msg_id)
    except:
        return await message.reply('Make Sure That Iam An Admin In The Channel, if channel is private')
    if k.empty:
        return await message.reply('This may be group and iam not a admin of the group.')

    if message.from_user.id in ADMINS:
        buttons = [[
            InlineKeyboardButton('Yes', callback_data=f'index#accept#{chat_id}#{last_msg_id}#{message.from_user.id}')
        ],[
            InlineKeyboardButton('close', callback_data='close_data')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        return await message.reply(
            f'Do you Want To Index This Channel/ Group ?\n\nChat ID/ Username: <code>{chat_id}</code>\nLast Message ID: <code>{last_msg_id}</code>',
            reply_markup=reply_markup
        )

    if type(chat_id) is int:
        try:
            link = (await bot.create_chat_invite_link(chat_id)).invite_link
        except ChatAdminRequired:
            return await message.reply('Make sure iam an admin in the chat and have permission to invite users.')
    else:
        link = f"@{message.forward_from_chat.username}"
    buttons = [[
        InlineKeyboardButton('Accept Index', callback_data=f'index#accept#{chat_id}#{last_msg_id}#{message.from_user.id}')
    ],[
        InlineKeyboardButton('Reject Index', callback_data=f'index#reject#{chat_id}#{message.id}#{message.from_user.id}'),
    ]]
    reply_markup = InlineKeyboardMarkup(buttons)
    await bot.send_message(
        LOG_CHANNEL,
        f'#IndexRequest\n\nBy : {message.from_user.mention} (<code>{message.from_user.id}</code>)\nChat ID/ Username - <code> {chat_id}</code>\nLast Message ID - <code>{last_msg_id}</code>\nInviteLink - {link}',
        reply_markup=reply_markup
    )
    await message.reply('ThankYou For the Contribution, Wait For My Moderators to verify the files.')


@Client.on_message(filters.command('setskip') & filters.user(ADMINS))
async def set_skip_number(bot, message):
    if ' ' in message.text:
        _, skip = message.text.split(" ")
        try:
            skip = int(skip)
        except:
            return await message.reply("Skip number should be an integer.")
        await message.reply(f"Successfully set SKIP number as {skip}")
        temp.CURRENT = int(skip)
    else:
        await message.reply("Give me a skip number")


async def index_files_to_db(lst_msg_id, chat, msg, bot):
    total_files = 0
    duplicate = 0
    errors = 0
    deleted = 0
    no_media = 0
    unsupported = 0
    cancelled = False
    flood_stop = None
    current = temp.CURRENT
    started = time.monotonic()
    sem = asyncio.Semaphore(INDEX_CONCURRENCY)
    running = set()      # saving tasks that are still busy
    inflight = {}        # "same file" key -> the task that is saving it right now

    async def _save_one(media):
        nonlocal total_files, duplicate, errors
        try:
            try:
                aynav, vnay = await save_file(media)
            except Exception as e:
                logger.exception(e)
                errors += 1
                return
            if aynav:
                total_files += 1
            elif vnay == 0:
                duplicate += 1
            elif vnay == 2:
                errors += 1
        finally:
            sem.release()

    async def _start(media):
        """Save one file in the background; at most INDEX_CONCURRENCY at the same time."""
        # The same file twice at the same moment would pass the duplicate check twice and be saved
        # twice - so a file waits until an identical one that is still being saved is finished.
        keys = [("id", getattr(media, "file_unique_id", None)),
                ("name", clean_file_name(getattr(media, "file_name", None)), getattr(media, "file_size", None))]
        keys = [k for k in keys if k[1] is not None]
        for k in keys:
            t = inflight.get(k)
            if t is not None and not t.done():
                await asyncio.gather(t, return_exceptions=True)
        await sem.acquire()
        task = asyncio.create_task(_save_one(media))
        running.add(task)
        for k in keys:
            inflight[k] = task

        def _done(t, keys=keys):
            running.discard(t)
            for k in keys:
                if inflight.get(k) is t:
                    del inflight[k]
        task.add_done_callback(_done)

    async def _drain():
        if running:
            await asyncio.gather(*list(running), return_exceptions=True)

    async def _say(text):
        """The final report. If Telegram refuses edits (flood wait or anything else) it is sent as a
        NEW message instead, so the numbers always arrive and nothing waits for hours."""
        try:
            return await msg.edit(text)
        except MessageNotModified:
            return
        except Exception as e:
            logger.warning(f"index: could not edit the report ({e}); sending it as a new message")
        try:
            await msg.reply_text(text)
        except Exception as e:
            logger.warning(f"index: could not send the report: {e}")

    async with lock:
        try:
            temp.CANCEL = False
            last_edit = 0.0
            while True:
                try:
                    async for message in bot.iter_messages(chat, lst_msg_id, current):
                        if temp.CANCEL:
                            cancelled = True
                            break
                        current += 1
                        if time.monotonic() - last_edit >= PROGRESS_EVERY_S:
                            last_edit = time.monotonic()
                            can = [[InlineKeyboardButton('Cancel', callback_data='index_cancel')]]
                            reply = InlineKeyboardMarkup(can)
                            rate = int((total_files + duplicate + errors) / max(last_edit - started, 1) * 60)
                            try:
                                await msg.edit_text(
                                    text=f"Total messages fetched: <code>{current}</code>\nTotal messages saved: <code>{total_files}</code>\nDuplicate Files Skipped: <code>{duplicate}</code>\nDeleted Messages Skipped: <code>{deleted}</code>\nNon-Media messages skipped: <code>{no_media + unsupported}</code>(Unsupported Media - `{unsupported}` )\nErrors Occurred: <code>{errors}</code>\nSpeed: <code>{rate}</code> files/min",
                                    reply_markup=reply
                                )
                            except MessageNotModified:
                                pass
                            except FloodWait as e:
                                # Telegram says "not now": just skip progress updates until it allows again
                                last_edit = time.monotonic() + e.value + 1
                            except Exception as e:
                                logger.warning(f"index progress message could not be updated: {e}")
                                last_edit = time.monotonic() + 30
                        if message.empty:
                            deleted += 1
                            continue
                        elif not message.media:
                            no_media += 1
                            continue
                        elif message.media not in [enums.MessageMediaType.VIDEO, enums.MessageMediaType.AUDIO, enums.MessageMediaType.DOCUMENT]:
                            unsupported += 1
                            continue
                        media = getattr(message, message.media.value, None)
                        if not media:
                            unsupported += 1
                            continue
                        media.caption = message.caption
                        await _start(media)
                    break          # finished (or cancelled)
                except FloodWait as e:
                    if e.value > MAX_AUTO_WAIT_S:
                        flood_stop = e.value      # too long to wait here: stop cleanly, report where to continue
                        break
                    # Telegram asked to slow down while fetching messages: wait, then carry on at the
                    # very same message - nothing is skipped and nothing is saved twice.
                    logger.warning(f"index: Telegram flood wait {e.value}s at message {current}, waiting")
                    await asyncio.sleep(e.value + 1)
            await _drain()
        except Exception as e:
            logger.exception(e)
            await _drain()
            await _say(f'Error: {e}')
            await msg.reply_text(f'Succesfully saved <code>{total_files}</code> to dataBase!\nDuplicate Files Skipped: <code>{duplicate}</code>\nDeleted Messages Skipped: <code>{deleted}</code>\nNon-Media messages skipped: <code>{no_media + unsupported}</code>(Unsupported Media - `{unsupported}` )\nErrors Occurred: <code>{errors}</code>\n\nLast message reached: <code>{current}</code> - to continue send <code>/setskip {current}</code> and then /index (files already saved are skipped).')
        else:
            if flood_stop:
                await _say(f"Paused: Telegram asks the bot to wait {flood_stop} seconds ({flood_stop // 3600}h {flood_stop % 3600 // 60}m).\n\nLast message reached: <code>{current}</code> - to continue later send <code>/setskip {current}</code> and then /index (files already saved are skipped).\n\nSaved <code>{total_files}</code> files to dataBase!\nDuplicate Files Skipped: <code>{duplicate}</code>\nDeleted Messages Skipped: <code>{deleted}</code>\nNon-Media messages skipped: <code>{no_media + unsupported}</code>(Unsupported Media - `{unsupported}` )\nErrors Occurred: <code>{errors}</code>")
            elif cancelled:
                await _say(f"Successfully Cancelled!!\n\nSaved <code>{total_files}</code> files to dataBase!\nDuplicate Files Skipped: <code>{duplicate}</code>\nDeleted Messages Skipped: <code>{deleted}</code>\nNon-Media messages skipped: <code>{no_media + unsupported}</code>(Unsupported Media - `{unsupported}` )\nErrors Occurred: <code>{errors}</code>")
            else:
                await _say(f'Succesfully saved <code>{total_files}</code> to dataBase!\nDuplicate Files Skipped: <code>{duplicate}</code>\nDeleted Messages Skipped: <code>{deleted}</code>\nNon-Media messages skipped: <code>{no_media + unsupported}</code>(Unsupported Media - `{unsupported}` )\nErrors Occurred: <code>{errors}</code>')
