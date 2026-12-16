"""Run a test module in UTC, so epoch timestamps convert to fixed local times.

The exporters convert epoch seconds with datetime.fromtimestamp(), which uses
the local time zone. Use from a test module:

    from utc import setUpModule, tearDownModule  # noqa: F401
"""
import os
import time

_saved = {}


def setUpModule():
    _saved['TZ'] = os.environ.get('TZ')
    os.environ['TZ'] = 'UTC'
    time.tzset()


def tearDownModule():
    if _saved.get('TZ') is None:
        os.environ.pop('TZ', None)
    else:
        os.environ['TZ'] = _saved['TZ']
    time.tzset()
