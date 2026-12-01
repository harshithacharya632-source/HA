# plugins/private_req_handler.py
# Instant reaction when Telegram does deliver a "message deleted" update.
# (The polling watcher in private_req.py covers the case where it does not.)
from pyrogram import Client

import private_req


@Client.on_deleted_messages()
async def _search_message_deleted(client, messages):
    await private_req.on_deleted(client, messages)
