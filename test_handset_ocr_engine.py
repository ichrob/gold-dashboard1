import sys
import types
import unittest
from unittest.mock import patch
import handset_ocr_engine

class EngineTests(unittest.TestCase):
    def test_small_session_options_and_restoration_on_success_or_failure(self):
        class Session:
            @staticmethod
            def _init_sess_opts(config):
                return types.SimpleNamespace(enable_cpu_mem_arena=False,threads=config['threads'])
        original=Session.__dict__['_init_sess_opts']
        classifier = object()
        main = types.ModuleType('rapidocr_onnxruntime.main')
        main.TextClassifier = classifier
        package = types.ModuleType('rapidocr_onnxruntime')
        package.main = main
        modules = {
            'rapidocr_onnxruntime': package,
            'rapidocr_onnxruntime.main': main,
            'rapidocr_onnxruntime.utils': types.SimpleNamespace(OrtInferSession=Session),
            'onnxruntime': types.SimpleNamespace(
                GraphOptimizationLevel=types.SimpleNamespace(ORT_ENABLE_BASIC='basic')
            ),
        }
        for fail in (False,True):
            def create():
                opt=Session._init_sess_opts({'threads':1})
                self.assertEqual(opt.graph_optimization_level,'basic')
                self.assertFalse(opt.enable_mem_pattern)
                self.assertFalse(opt.enable_cpu_mem_arena)
                self.assertEqual(opt.threads,1)
                self.assertIsNone(main.TextClassifier({}))
                if fail:raise RuntimeError('engine unavailable')
                return types.SimpleNamespace(use_cls=True)
            with patch.dict(sys.modules,modules),patch('video_ocr.offline_engine',side_effect=create):
                if fail:
                    with self.assertRaises(RuntimeError):handset_ocr_engine.offline_engine()
                else:self.assertFalse(handset_ocr_engine.offline_engine().use_cls)
            self.assertIs(main.TextClassifier, classifier)
            self.assertIs(Session.__dict__['_init_sess_opts'],original)

    def test_bundled_detector_and_recognizer_still_read_upright_text(self):
        from importlib.util import find_spec
        if find_spec('rapidocr_onnxruntime') is None:
            self.skipTest('Bundled RapidOCR required')
        import cv2
        import numpy as np
        cv2.setNumThreads(1)
        engine = handset_ocr_engine.offline_engine()
        self.assertIsNone(engine.text_cls)
        image = np.full((88, 480, 3), 255, dtype=np.uint8)
        cv2.putText(image, 'GOLD 12345', (18, 62), cv2.FONT_HERSHEY_SIMPLEX,
                    1.5, (0, 0, 0), 2, cv2.LINE_AA)
        rows, _ = engine(image, use_cls=False)
        self.assertIn('12345', ''.join(row[1] for row in rows or []))
