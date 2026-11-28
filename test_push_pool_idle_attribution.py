"""Regression for the bounded push pools without starting the HTTP service."""
import ast
import pathlib
import threading
import unittest
from unittest.mock import Mock

class PushPoolIdleAttributionTests(unittest.TestCase):
    def test_pools_keep_capacity_and_auth_reserve_and_release_idle_connections(self):
        source = pathlib.Path(__file__).with_name('push_server.py').read_text()
        tree = ast.parse(source)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'db')
        pool_factory = Mock()
        general, auth = Mock(), Mock()
        pool_factory.side_effect = [general, auth]
        ns = dict(DATABASE_URL='test', _db_pool=None, _auth_db_pool=None,
                  _db_pool_lock=threading.Lock(), ConnectionPool=pool_factory,
                  atexit=Mock())
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'push_server.py', 'exec'), ns)
        self.assertIs(ns['db'](), general.connection.return_value)
        self.assertIs(ns['db'](auth=True), auth.connection.return_value)
        self.assertIs(ns['db'](), general.connection.return_value)
        self.assertEqual(pool_factory.call_count, 2)
        for call, minimum, maximum, name in zip(pool_factory.call_args_list,
                (1, 0), (6, 2), ('bob_push_general', 'bob_push_auth')):
            kw = call.kwargs
            self.assertEqual((kw['min_size'], kw['max_size']), (minimum, maximum))
            self.assertEqual(kw['max_idle'], 30)
            self.assertEqual(kw['max_waiting'], 16)
            self.assertEqual(kw['timeout'], 5)
            self.assertEqual(kw['kwargs']['application_name'], name)
            self.assertEqual(kw['kwargs']['options'],
                             '-c lock_timeout=3000 -c statement_timeout=10000')
        self.assertEqual(ns['atexit'].register.call_count, 2)
