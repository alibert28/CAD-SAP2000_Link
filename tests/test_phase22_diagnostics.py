"""Opt-in telemetry must not interfere with production COM operations."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from sw_sap_link import diagnostics as d


class DiagnosticsTests(unittest.TestCase):
    def test_disabled_creates_nothing_and_preserves_value(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'CAD_SAP_PROFILE_DIR': ''}):
            @d.profiled('sample')
            @d.measured('part')
            def run():
                return 14
            self.assertEqual(run(), 14)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_success_writes_single_report_and_nested_phases(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'CAD_SAP_PROFILE_DIR': tmp}):
            @d.profiled('compare')
            def run():
                with d.phase('connect'):
                    pass
                with d.operation('nested'):
                    with d.phase('geometry'):
                        return {'ok': True}
            self.assertEqual(run(), {'ok': True})
            reports = list(Path(tmp).glob('cad_sap_*.json'))
            self.assertEqual(len(reports), 1)
            report = json.loads(reports[0].read_text(encoding='utf-8'))
            self.assertEqual(report['operation'], 'compare')
            self.assertEqual(report['status'], 'ok')
            self.assertEqual({p['stage'] for p in report['stages']}, {'connect', 'geometry', 'nested'})
            self.assertGreaterEqual(report['total_ms'], 0)

    def test_errors_unchanged_and_reported_by_type_only(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'CAD_SAP_PROFILE_DIR': tmp}):
            @d.profiled('apply')
            @d.measured('write')
            def run():
                raise ValueError('private path and COM details should not leak')
            with self.assertRaisesRegex(ValueError, 'private path'):
                run()
            report = json.loads(next(Path(tmp).glob('*.json')).read_text(encoding='utf-8'))
            self.assertEqual(report['status'], 'error')
            self.assertEqual(report['error_type'], 'ValueError')
            self.assertNotIn('private path', str(report))
            self.assertEqual(report['stages'][0]['status'], 'error')

    def test_concurrent_contexts_isolated(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'CAD_SAP_PROFILE_DIR': tmp}):
            threads = [threading.Thread(target=lambda index=n: self._run_task(index)) for n in range(4)]
            for t in threads: t.start()
            for t in threads: t.join()
            reports = [json.loads(p.read_text(encoding='utf-8')) for p in Path(tmp).glob('*.json')]
            self.assertEqual(len(reports), 4)
            self.assertEqual({r['operation'] for r in reports}, {'task0','task1','task2','task3'})
            self.assertTrue(all(len(r['stages']) == 1 for r in reports))

    @staticmethod
    def _run_task(index):
        with d.operation('task'+str(index)):
            with d.phase('phase'+str(index)):
                pass

    def test_unwritable_destination_does_not_fail_operation(self):
        with TemporaryDirectory() as tmp:
            not_directory = Path(tmp) / 'file'
            not_directory.write_text('not a directory', encoding='utf-8')
            with patch.dict(os.environ, {'CAD_SAP_PROFILE_DIR': str(not_directory)}):
                @d.profiled('safe')
                def run(): return 123
                self.assertEqual(run(), 123)

    def test_profiling_does_not_modify_function_metadata(self):
        @d.profiled('public')
        def do_work():
            """Expected documentation."""
            return 'ok'
        self.assertEqual(do_work.__name__, 'do_work')
        self.assertEqual(do_work.__doc__, 'Expected documentation.')


if __name__ == '__main__':
    unittest.main()
