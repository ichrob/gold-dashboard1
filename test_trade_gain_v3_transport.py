"""Verify the exact static asset route without starting production workers."""
import ast
import gzip
import io
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASELINE_RAW_BYTES = 50788


class GainV3TransportTest(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8'))
        fn = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == '_packed_trade_journal')
        module = ast.Module(body=[fn], type_ignores=[])
        scope = {'BASE_DIR': ROOT}
        exec(compile(module, '<static-packing-helper>', 'exec'), scope)
        self.raw = (ROOT / 'real_trade_journal.js').read_bytes()
        self.packed = scope['_packed_trade_journal']()
        # Extract the actual route from the server, not a duplicate handler.
        route = next(x for x in ast.walk(tree) if isinstance(x, ast.If) and
                     ast.unparse(x.test) == "path == '/real_trade_journal.js'")
        method = ast.parse("def route(self, path):\n    pass").body[0]
        method.body = [route]
        scope = {'BASE_DIR': ROOT, 'REAL_TRADE_JOURNAL_GZIP': self.packed}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), '<static-route>', 'exec'), scope)
        self.route = scope['route']

    def test_prepacked_exact_smaller_than_v2_uncompressed(self):
        self.assertEqual(gzip.decompress(self.packed), self.raw)
        self.assertLess(len(self.packed), BASELINE_RAW_BYTES)

    def test_real_route_negotiates_and_serves_exact_file_no_store(self):
        class Response:
            def __init__(self, accept):
                self.headers = {'Accept-Encoding': accept}
                self.response_headers = {}
                self.wfile = io.BytesIO()
            def send_response(self, code):
                self.status = code
            def send_header(self, key, val):
                self.response_headers[key] = val
            def end_headers(self):
                pass

        for accept, packed in [('gzip, br', True), ('gzip;q=0, *;q=1', False), ('identity', False), ('', False)]:
            with self.subTest(accept=accept):
                r = Response(accept)
                self.route(r, '/real_trade_journal.js')
                data = r.wfile.getvalue()
                self.assertEqual(r.status, 200)
                self.assertEqual(r.response_headers.get('Content-Encoding'), 'gzip' if packed else None)
                self.assertEqual(r.response_headers['Cache-Control'], 'no-store')
                self.assertEqual(r.response_headers['Vary'], 'Accept-Encoding')
                self.assertEqual(int(r.response_headers['Content-Length']), len(data))
                self.assertEqual(gzip.decompress(data) if packed else data, self.raw)


if __name__ == '__main__':
    unittest.main()
