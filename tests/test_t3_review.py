import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'task-from-game'))
import review_rubric as rr
import t3_review as t3


class Maintenance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.task = Path(temp.name)
        self.root = self.task / 'package'
        self.plan = self.task / t3.PLAN
        self.design = self.task / 'rubric-review.json'
        self.start = self.root / 'environment/inputs/assets/starter/UEGame.uproject'
        for p in (self.start, self.root / 'solution/project/UEGame.uproject', self.root / 'instruction.md'):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('example')
        (self.root / 'tests').mkdir()
        (self.root / 'tests/rubric.json').write_text(json.dumps([
            dict(id='R01', weight=10, description='change', type='binary'),
            dict(id='R02', weight=-3, description='regression', type='binary')]))
        self.config = self.root / 'task.toml'
        self.config.write_bytes((Path(rr.__file__).parent / 'template/task.toml').read_bytes())

    def test_matched_revision(self):
        self.assertTrue(rr.review(self.task, True))
        plan = json.loads(self.plan.read_text())
        plan.update({k:'verified ' + k for k in t3.FIELDS}, kind='feature', decision='verified')
        self.plan.write_text(json.dumps(plan))
        rr.review(self.task, True)
        rows = json.loads(self.design.read_text())
        self.assertEqual(rows['R02']['role'], 'regression')
        for k,v in rows.items():
            v.update({f:k+f for f in rr.FIELDS+t3.ROW_FIELDS}, observations=['event'], decision='verified')
        self.design.write_text(json.dumps(rows))
        self.assertEqual(rr.review(self.task), [])
        rows['R01']['reference_observation'] = rows['R01']['starter_observation']
        self.design.write_text(json.dumps(rows))
        self.assertIn('distinct evidence',str(rr.review(self.task)))
        self.start.write_text('changed')
        self.assertIn(t3.PLAN,str(rr.review(self.task,True)))
        self.assertEqual(json.loads(self.design.read_text())['R02']['decision'],'open')
        self.assertEqual(self.start.read_text(),'changed')

    def test_missing_endpoint_or_wrong_metadata(self):
        self.start.unlink()
        self.config.write_text(self.config.read_text(encoding='utf8').replace('not_applicable','detailed'), encoding='utf8')
        errors = str(rr.review(self.task,True))
        self.assertIn('requirement_form', errors)
        self.assertIn('UEGame.uproject',errors)

    def test_whole_games_unchanged(self):
        for kind in ['T1','T2']:
            self.config.write_text('[metadata]\ndevelopment_type="'+kind+'"')
            rr.review(self.task,True)
            self.assertFalse(self.plan.exists())
            self.assertNotIn('role',json.loads(self.design.read_text())['R01'])
