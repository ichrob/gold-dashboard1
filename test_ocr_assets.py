import ast
from pathlib import Path
import hashlib
import io
import unittest
from unittest.mock import patch
import ocr_assets


class Handler:
    command = "GET"

    def __init__(self):
        self.wfile = io.BytesIO()
        self.headers = {}

    def send_response(self, status):
        self.status = status

    def send_error(self, status):
        self.status = status

    def send_header(self, key, value):
        self.headers[key] = value

    def end_headers(self):
        pass


class AssetsTests(unittest.TestCase):
    def test_served_product_module_matches_tested_source(self):
        module = ast.parse(Path('server.py').read_text())
        assignment = next(n for n in module.body
                        if isinstance(n, ast.Assign) and any(
                            isinstance(t, ast.Name) and t.id == 'DEGIRO_ASSISTANT_JS'
                            for t in n.targets))
        namespace = {'BASE_DIR': Path(__file__).resolve().parent}
        exec(compile(ast.Module(body=[assignment], type_ignores=[]), 'server-assets', 'exec'), namespace)
        self.assertEqual(namespace['DEGIRO_ASSISTANT_JS'], Path('degiro_assistant.js').read_text())

    def test_fixed_paths_only(self):
        with patch("ocr_assets.urlopen") as fetch:
            for path in ("../server.py", "https://example.com", "eng.traineddata.gz/extra"):
                handler = Handler()
                ocr_assets.serve(handler, ocr_assets.PREFIX + path)
                self.assertEqual(handler.status, 404)
            fetch.assert_not_called()

    def test_redirects_are_rejected(self):
        from urllib.request import Request
        from email.message import Message
        headers = Message()
        headers["Location"] = "https://example.invalid/unlisted"
        self.assertIsNone(ocr_assets._NoRedirect().http_error_302(
            Request("https://cdn.jsdelivr.net/fixed"), io.BytesIO(),
            302, "Found", headers))
        self.assertTrue(any(isinstance(h, ocr_assets._NoRedirect)
                            for h in ocr_assets.urlopen.__self__.handlers))

    def test_targets_match_bundled_manifest(self):
        self.assertEqual(set(ocr_assets.TARGETS), set(ocr_assets.ASSETS))
        for name, (source, digest) in ocr_assets.ASSETS.items():
            self.assertEqual(ocr_assets.TARGETS[name],
                             (source, digest, f"{ocr_assets.EDGE}/{digest}/{name}"))

    def test_integrity_and_source_fallback_without_forwarded_headers(self):
        data = b"verified OCR engine"
        digest = hashlib.sha256(data).hexdigest()
        handler = Handler()
        with patch.dict(ocr_assets.TARGETS, ocr_assets._fixed_targets(
                {"worker.min.js": ["https://cdn.jsdelivr.net/fixed", digest]})):
            with patch("ocr_assets.urlopen", side_effect=[io.BytesIO(b"bad edge"), io.BytesIO(data)]) as fetch:
                ocr_assets.serve(handler, ocr_assets.PREFIX + "worker.min.js")
        self.assertEqual([call.args[0].full_url for call in fetch.call_args_list],
                         [f"{ocr_assets.EDGE}/{digest}/worker.min.js", "https://cdn.jsdelivr.net/fixed"])
        for call in fetch.call_args_list:
            self.assertEqual(call.args[0].header_items(), [('User-agent', 'Bob-OCR-Assets/1.0')])
        self.assertEqual(handler.status, 200)
        self.assertEqual(handler.wfile.getvalue(), data)
        self.assertEqual(handler.headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertNotIn("unsafe-eval", handler.headers["Content-Security-Policy"].split())

    def test_invalid_asset_is_not_cached_and_can_retry(self):
        for value in (b"tampered", b"x" * (ocr_assets.MAX_BYTES + 1)):
            handler = Handler()
            with patch("ocr_assets.urlopen", side_effect=lambda *a, **kw: io.BytesIO(value)):
                ocr_assets.serve(handler, ocr_assets.PREFIX + "tesseract.min.js")
            self.assertEqual(handler.status, 503)
            self.assertEqual(handler.wfile.getvalue(), b"")
            self.assertEqual(handler.headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
