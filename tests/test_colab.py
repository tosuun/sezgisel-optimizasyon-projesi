"""Colab taşıma politikası ve kalıcı ZIP yedeklerinin güvenlik kontrolleri."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import run_colab


class ColabTests(unittest.TestCase):
    def test_environment_preserves_compatibility_not_vm_name(self):
        actual = {'python_version': '3.12.14', 'python_implementation': 'CPython',
                  'machine': 'x86_64', 'arithmetic_backend': {'binary_sha256': 'one'},
                  'hostname': 'vm1', 'platform': 'kernel1', 'cpu_count': 2}
        other = {**actual, 'hostname': 'vm2', 'platform': 'kernel2', 'cpu_count': 4}
        self.assertEqual(run_colab.compatible_environment(actual), run_colab.compatible_environment(other))
        other['python_version'] = '3.13.0'
        self.assertNotEqual(run_colab.compatible_environment(actual), run_colab.compatible_environment(other))

    def test_snapshot_round_trip_keeps_checkpoint_and_ignores_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, backup, restored = root/'source', root/'backup', root/'restored'
            (source/'runs'/'test').mkdir(parents=True)
            identity = {'code': 'abc'}
            (source/'metadata.json').write_text(json.dumps({'identity': identity}))
            state = {'population': [[[1,2],[3]]], 'rng': [1,2,3], 'next_target': 7}
            (source/'runs/test/checkpoint.json').write_text(json.dumps(state))
            (source/'lock.json').write_text('{"hostname":"old_vm"}')
            (source/'events.jsonl').write_text('incomplete log')
            for _ in range(4):
                run_colab.snapshot(source, backup)
            self.assertEqual(len(list(backup.glob('backup_*.zip'))), 3)
            self.assertTrue(run_colab.restore(restored, backup, identity))
            self.assertEqual(json.loads((restored/'runs/test/checkpoint.json').read_text()), state)
            self.assertFalse((restored/'lock.json').exists())
            self.assertFalse((restored/'events.jsonl').exists())

    def test_all_corrupt_backups_fail_instead_of_restarting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'backup_0.zip').write_bytes(b'broken')
            with self.assertRaisesRegex(RuntimeError, 'sıfırdan'):
                run_colab.restore(root/'new', root, {})

    def test_wrong_identity_and_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            archive=root/'backup_0.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.comment=b'1'
                z.writestr('metadata.json',json.dumps({'identity': {'code':'one'}}))
                z.writestr('../escape.json','{}')
            with self.assertRaises(run_colab.batch.ValidationFailure):
                run_colab.restore(root/'new',root,{'code':'two'})
            with self.assertRaisesRegex(ValueError, 'geçersiz yol'):
                run_colab.restore(root/'new',root,{'code':'one'})
            self.assertFalse((root.parent/'escape.json').exists())


if __name__ == '__main__':
    unittest.main()
