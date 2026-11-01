# coding: utf-8

import asyncio
import os
import threading
from concurrent.futures import CancelledError, ThreadPoolExecutor
from functools import wraps, partial
from logHandler import log



THREADED_EXECUTOR = None
ASYNCIO_EVENT_LOOP = asyncio.new_event_loop()
ASYNCIO_LOOP_THREAD = None


def initialize():
    global THREADED_EXECUTOR, ASYNCIO_EVENT_LOOP, ASYNCIO_LOOP_THREAD

    if ASYNCIO_LOOP_THREAD:
        log.warning(
            "Attempted to start the asyncio eventloop while it is already running"
        )
        return

    THREADED_EXECUTOR = ThreadPoolExecutor(
        max_workers=max(1, (os.cpu_count() or 1) // 2),
        thread_name_prefix="piper4nvda_executor",
    )

    def _thread_target():
        log.info("Starting asyncio event loop")
        asyncio.set_event_loop(ASYNCIO_EVENT_LOOP)
        ASYNCIO_EVENT_LOOP.run_forever()

    ASYNCIO_LOOP_THREAD = threading.Thread(
        target=_thread_target, daemon=True, name="piper4nvda_asyncio"
    )
    ASYNCIO_LOOP_THREAD.start()


def terminate():
    global THREADED_EXECUTOR, ASYNCIO_LOOP_THREAD, ASYNCIO_EVENT_LOOP
    log.info("Shutting down the thread pool executor")
    if THREADED_EXECUTOR is not None:
        THREADED_EXECUTOR.shutdown()
        THREADED_EXECUTOR = None
    if ASYNCIO_LOOP_THREAD:
        log.info("Shutting down asyncio event loop")
        ASYNCIO_EVENT_LOOP.call_soon_threadsafe(ASYNCIO_EVENT_LOOP.stop)
        ASYNCIO_LOOP_THREAD = None


def asyncio_cancel_task(task):
    # The driver retains its last task after successful completion. Ordinary
    # speech must not keep waking Windows' proactor just to cancel a done task.
    if task.done():
        return
    ASYNCIO_EVENT_LOOP.call_soon_threadsafe(task.cancel)


def asyncio_coroutine_to_concurrent_future(async_func):
    """Returns a concurrent.futures.Future that wrapps the decorated async function."""

    @wraps(async_func)
    def wrapper(*args, **kwargs):
        return asyncio.run_coroutine_threadsafe(
            async_func(*args, **kwargs), loop=ASYNCIO_EVENT_LOOP
        )

    return wrapper


def run_in_executor(func, *args, **kwargs):
    callable = partial(func, *args, **kwargs)
    return ASYNCIO_EVENT_LOOP.run_in_executor(THREADED_EXECUTOR, callable)
