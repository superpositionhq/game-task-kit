import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'task-from-game'))
import review_rubric as rr


class OutcomeReview(unittest.TestCase):
    def test_authoring(self):
        with tempfile.TemporaryDirectory() as root:
            task = Path(root)
            rubric = task / 'package/tests/rubric.json'
            rubric.parent.mkdir(parents=True)
            design = task / 'rubric-review.json'
            rows = [dict(id='R01', type='binary', description='Smooth roll and jump'),
                    dict(id='R02', type='gradient', description='Landing quality',
                         levels={k: 'anchor ' + k for k in rr.LEVELS})]
            rubric.write_text(json.dumps(rows))
            self.assertTrue(rr.review(task, True))
            saved = json.loads(design.read_text())
            self.assertEqual(len(saved['R01']['flags']), 2)
            for row in saved.values():
                row.update(outcome='landing', independence='separate control', evidence='clip 1',
                           scale_reason='observed levels', decision='verified')
            design.write_text(json.dumps(saved))
            self.assertIn('repeated outcome', str(rr.review(task)))
            saved['R01']['outcome'] = 'evasion'
            design.write_text(json.dumps(saved))
            self.assertFalse(rr.review(task))
            rows[1]['levels']['0'] = 'anchor 1'
            rubric.write_text(json.dumps(rows))
            self.assertIn('distinct anchors', str(rr.review(task, True)))
            refreshed = json.loads(design.read_text())
            self.assertEqual(refreshed['R01']['decision'], 'verified')
            self.assertEqual(refreshed['R02']['decision'], 'open')
            rows[1]['id'] = 'R01'
            rubric.write_text(json.dumps(rows))
            with self.assertRaises(ValueError):
                rr.review(task)
