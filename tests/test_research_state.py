from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from strategy_spec import bind_strategy_spec
import research_state as state


def initial():
    return {'format_version':1,'run_id':'a'*32,'paper_sha256':'b'*64,'pipeline_sha256':'c'*64,
        'stage':'parse','status':'ready','attempts':dict.fromkeys(state.STAGES,0),
        'source_identity':None,'selection':None,'interpretation_digest':None,
        'bound_spec':None,'error_code':None,'updated_at':'2026-12-10T15:00:00Z'}


SOURCE={'page_count':3,'library_version':'1.26.7','extraction_policy':'physical-v1','chunk_size':1200,'overlap':200}
SELECT={'chunk_ids':['d'*64],'model':'embeddinggemma:300m','model_digest':'e'*64,
        'source_passage_count':2,'context_sha256':'f'*64}


def review():
    payload=initial()
    spec={'schema_version':1,'title':'Fictional','claims':[
        {'topic':'Unknown','status':'unknown','statement':'Not established.','pages':[]}]}
    payload.update(stage='review',status='awaiting_review',source_identity=SOURCE,selection=SELECT,
        interpretation_digest='1'*64,attempts=dict.fromkeys(state.STAGES,1),
        bound_spec=bind_strategy_spec(spec,source_sha256=payload['paper_sha256'],page_count=3))
    return payload


def envelope(payload):
    return state._canonical({'payload':payload,'sha256':hashlib.sha256(state._canonical(payload)).hexdigest()})


class ResearchStateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'runs'/'record.json'

    def test_initial_and_review_contracts_preserve_descriptive_schema(self):
        self.assertEqual(state.validate_checkpoint(initial()).stage,'parse')
        loaded=state.parse_checkpoint(envelope(review()))
        self.assertEqual(loaded.stage,'review');self.assertEqual(loaded.status,'awaiting_review')
        self.assertEqual(loaded.bound_spec['spec'],review()['bound_spec']['spec'])
        self.assertNotIn('approved',type(loaded).model_fields)

    def test_stage_missing_extra_and_strict_type_violations_stop(self):
        cases=[]
        for changes in ({'stage':'retrieve'},{'stage':'interpret'},{'status':'awaiting_review'},
                        {'status':'stopped'},{'status':'running'}, {'format_version':True},
                        {'attempts':{'parse':True,'retrieve':0,'interpret':0}},
                        {'attempts':{'parse':4,'retrieve':0,'interpret':0}},
                        {'updated_at':'2026-12-10T15:00:00+01:00'}, {'approved':True}):
            cases.append({**initial(),**changes})
        cases.append({**review(),'interpretation_digest':None})
        bad=review();bad['bound_spec']['spec']['claims'][0]['pages']=[True];cases.append(bad)
        bad=review();bad['bound_spec']['spec']['claims'][0]['pages']=[4];cases.append(bad)
        for payload in cases:
            with self.subTest(payload=payload),self.assertRaises(ValueError):state.validate_checkpoint(payload)

    def test_duplicate_nonfinite_malformed_and_changed_payload_are_sanitized(self):
        marker='PRIVATE_TEXT_MARKER'
        changed=json.loads(envelope(initial()));changed['payload']['stage']=marker
        cases=[b'{"payload":1,"payload":2,"sha256":"x"}',b'{"payload":NaN}',
               b'not json',b'\xff',b' '*2_000_001,json.dumps(changed).encode(),
               envelope({**initial(),'private_field':marker}), ('['*2000+']'*2000).encode()]
        for raw in cases:
            with self.subTest(length=len(raw)),self.assertRaises(ValueError) as caught:state.parse_checkpoint(raw)
            self.assertEqual(str(caught.exception),state.INVALID)
            self.assertNotIn(marker,str(caught.exception));self.assertIsNone(caught.exception.__context__)

    def test_atomic_save_load_no_overwrite_and_compare_swap(self):
        first=state.validate_checkpoint(initial())
        digest=state.save_checkpoint(self.path,first,create=True)
        loaded,actual=state.load_checkpoint(self.path)
        self.assertEqual(actual,digest);self.assertEqual(loaded,first)
        with self.assertRaises(ValueError):state.save_checkpoint(self.path,first,create=True)
        running=state.validate_checkpoint({**initial(),'status':'running','attempts':{'parse':1,'retrieve':0,'interpret':0}})
        next_digest=state.save_checkpoint(self.path,running,expected_sha256=digest)
        self.assertNotEqual(next_digest,digest)
        with self.assertRaises(ValueError):state.save_checkpoint(self.path,first,expected_sha256=digest)
        self.assertEqual(state.load_checkpoint(self.path)[0],running)
        unrelated=state.validate_checkpoint({**running.model_dump(),'run_id':'f'*32})
        with self.assertRaises(ValueError):state.save_checkpoint(self.path,unrelated,expected_sha256=next_digest)

    def test_failed_replace_preserves_previous_and_removes_temporary_file(self):
        first=state.validate_checkpoint(initial());digest=state.save_checkpoint(self.path,first,create=True)
        running=state.validate_checkpoint({**initial(),'status':'running','attempts':{'parse':1,'retrieve':0,'interpret':0}})
        with patch('research_state.os.replace',side_effect=OSError('private path')):
            with self.assertRaisesRegex(ValueError,'safely save'):
                state.save_checkpoint(self.path,running,expected_sha256=digest)
        self.assertEqual(state.load_checkpoint(self.path),(first,digest))
        self.assertEqual(list(self.path.parent.glob('.research-*.tmp')),[])

    def test_unrelated_file_and_invalid_selection_cannot_be_saved(self):
        self.path.parent.mkdir();self.path.write_bytes(b'private unrelated data')
        with self.assertRaises(ValueError):state.save_checkpoint(self.path,state.validate_checkpoint(initial()),expected_sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(self.path.read_bytes(),b'private unrelated data')
        for selection in ({**SELECT,'chunk_ids':['d'*64]*2},{**SELECT,'source_passage_count':0}):
            with self.assertRaises(ValueError):state.validate_checkpoint({**review(),'selection':selection})


if __name__=='__main__':unittest.main()
