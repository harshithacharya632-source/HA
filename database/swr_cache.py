# Goflix - "answer now, refresh behind the scenes" helper.
#
# Several small caches (group settings, premium status, filters, force-subscribe checks) used to
# EXPIRE after 20-300 seconds. The first message after that had to wait for a database / Telegram
# round trip BEFORE the bot could even write "Searching...". That wait is not part of the "0.26 sec"
# shown under the result, because that timer starts later.
#
# Now an expired entry is still used at once and refreshed quietly in the background, so a user
# never waits for it. Only the very first lookup after a restart still waits.

import asyncio
import logging

logger = logging.getLogger(__name__)

_RUNNING = set()
_TASKS = set()


def refresh_in_background(key, make_awaitable, on_result):
    """Run make_awaitable() once in the background (a second call with the same key while the
    first is still running does nothing), then call on_result(value). Never raises and never
    blocks the caller."""
    if key in _RUNNING:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _RUNNING.add(key)

    async def _run():
        try:
            on_result(await make_awaitable())
        except Exception as e:
            logger.warning(f"[swr] background refresh of {key} failed: {e}")
        finally:
            _RUNNING.discard(key)

    task = loop.create_task(_run())
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
