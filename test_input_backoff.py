"""Test the real market_input code without sharing process-wide FX state."""
import builtins
import threading
import unittest
from types import FunctionType, SimpleNamespace
from unittest.mock import Mock

import fx_data
import sg_quotes as s


def isolated_input(request):
    # Background recovery threads can fill the shared cache during patch.dict.
    # Keep imports, clock, lock and both dictionaries local to this function.
    fx = SimpleNamespace(fetch_rates=request, peek_backup=Mock(return_value=None), age=fx_data.age)

    def local_import(name, *args, **kwargs):
        if name == 'fx_data':
            return fx
        return builtins.__import__(name, *args, **kwargs)

    errors = {}
    source = s.market_input
    scope = dict(source.__globals__,
                 __builtins__=dict(vars(builtins), __import__=local_import),
                 _INPUT_CACHE={}, _INPUT_ERRORS=errors, _INPUT_LOCKS={'fx': threading.Lock()},
                 time=SimpleNamespace(monotonic=lambda: 31))
    return FunctionType(source.__code__, scope, source.__name__, source.__defaults__, source.__closure__), errors


class InputBackoffTests(unittest.TestCase):
    def test_outage_is_not_retried_for_every_product(self):
        request = Mock(side_effect=OSError('offline'))
        market_input, errors = isolated_input(request)
        with self.assertRaises(OSError):
            market_input('fx')
        self.assertIn('fx', errors)
        with self.assertRaises(ValueError):
            market_input('fx')
        request.assert_called_once_with(s.q.issuer_json, None)

    def test_recovers_after_backoff(self):
        value = {'data_updated_at': 'original'}
        request = Mock(return_value=value)
        market_input, errors = isolated_input(request)
        errors['fx'] = (0, 'offline')
        self.assertEqual(market_input('fx'), value)
        request.assert_called_once_with(s.q.issuer_json, None)
        self.assertNotIn('fx', errors)
