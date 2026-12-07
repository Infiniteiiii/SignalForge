from contextlib import closing
import sqlite3
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

import monitor_store as m


class MonitorStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'monitor.sqlite';self.account=str(uuid.uuid4());self.sha='a'*64
        self.store=m.open_store(self.path,self.account,self.sha,'10000.00')

    def test_create_append_reopen_and_monotonic_timestamps(self):
        self.assertEqual(self.store.append('2026-01-01T12:00:00Z',{'equity':'10000','orders':[]}),1)
        self.assertEqual(self.store.append('2026-01-01T12:00:00+00:00',{'equity':'9999'}),2)
        reopened=m.open_store(self.path,self.account,self.sha,'10000.0')
        rows=reopened.read_all()
        self.assertEqual([x['id'] for x in rows],[1,2])
        self.assertEqual(rows[0]['observed_at'],'2026-01-01T12:00:00+00:00')
        self.assertEqual(rows[1]['payload']['equity'],'9999')
        with self.assertRaisesRegex(ValueError,'backwards'):
            reopened.append('2026-01-01T11:59:59Z',{})
        self.assertEqual(len(reopened.read_all()),2)

    def test_binding_rejects_changes_without_overwrite(self):
        before=self.path.read_bytes()
        for account,digest,baseline in [(str(uuid.uuid4()),self.sha,'10000'),(self.account,'b'*64,'10000'),(self.account,self.sha,'9999')]:
            with self.subTest(account=account,digest=digest,baseline=baseline),self.assertRaises(ValueError):
                m.open_store(self.path,account,digest,baseline)
        self.assertEqual(self.path.read_bytes(),before)
        with self.assertRaises(ValueError):m.open_store(self.path,'PK_FAKE_KEY',self.sha,'10000')

    def test_invalid_timestamps_payloads_and_credentials_rejected(self):
        for timestamp in ('2026-01-01T12:00:00','2026-01-01T12:00:00-05:00','not-a-date'):
            with self.subTest(timestamp=timestamp),self.assertRaises(ValueError):self.store.append(timestamp,{})
        for payload in ([1],{'a':float('nan')},{'x':object()},{'nested':{'APCA-API-KEY-ID':'not-a-real-key'}}, {'headers':{}}):
            with self.subTest(payload=type(payload)),self.assertRaises(ValueError):self.store.append('2026-01-01T12:00:00Z',payload)
        self.assertEqual(self.store.read_all(),[])

    def test_limits_fail_without_deleting_or_overwriting(self):
        with patch.object(m,'MAX_OBSERVATIONS',2),patch.object(m,'MAX_PAYLOAD_BYTES',35):
            self.store.append('2026-01-01T12:00:00Z',{'x':'a'})
            with self.assertRaisesRegex(ValueError,'size'):self.store.append('2026-01-01T12:00:01Z',{'x':'a'*100})
            self.store.append('2026-01-01T12:00:01Z',{'x':'b'})
            with self.assertRaisesRegex(ValueError,'limit'):self.store.append('2026-01-01T12:00:02Z',{'x':'c'})
            self.assertEqual([x['payload']['x'] for x in self.store.read_all()],['a','b'])

    def test_concurrent_appends_are_atomic_and_sequential(self):
        gate=threading.Barrier(2);results=[];errors=[]
        def worker(value):
            try:
                gate.wait();results.append(self.store.append('2026-01-01T12:00:00Z',{'value':value}))
            except Exception as exc:errors.append(exc)
        threads=[threading.Thread(target=worker,args=(i,)) for i in range(2)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(errors,[]);self.assertEqual(sorted(results),[1,2])
        self.assertEqual([x['id'] for x in self.store.read_all()],[1,2])

    def test_total_payload_bound_stops_append_without_deleting_history(self):
        with patch.object(m,'MAX_TOTAL_BYTES',20):
            self.store.append('2026-01-01T12:00:00Z',{'x':'abc'})
            with self.assertRaisesRegex(ValueError,'total storage'):
                self.store.append('2026-01-01T12:00:01Z',{'x':'abcdefghij'})
            self.assertEqual(self.store.read_all()[0]['payload'],{'x':'abc'})

    def test_corrupt_json_or_sequence_fails_closed(self):
        self.store.append('2026-01-01T12:00:00Z',{'value':1})
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE observations SET payload='{\"x\":1,\"x\":2}' WHERE id=1");db.commit()
        with self.assertRaises(ValueError):self.store.read_all()
        with self.assertRaises(ValueError):self.store.append('2026-01-01T12:00:01Z',{})
        with self.assertRaises(ValueError):m.open_store(self.path,self.account,self.sha,'10000')

    def test_corrupt_existing_file_is_not_replaced_or_migrated(self):
        path=Path(self.temp.name)/'corrupt.sqlite';path.write_bytes(b'not sqlite')
        with self.assertRaises(ValueError):m.open_store(path,self.account,self.sha,'10000')
        self.assertEqual(path.read_bytes(),b'not sqlite')
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('PRAGMA user_version=99');db.commit()
        with self.assertRaisesRegex(ValueError,'version'):m.open_store(self.path,self.account,self.sha,'10000')

    def test_missing_id_and_backwards_stored_time_are_rejected(self):
        self.store.append('2026-01-01T12:00:00Z',{})
        self.store.append('2026-01-01T12:00:01Z',{})
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE observations SET observed_at='2026-01-01T11:59:59+00:00' WHERE id=2");db.commit()
        with self.assertRaisesRegex(ValueError,'backwards'):self.store.read_all()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DELETE FROM observations WHERE id=1');db.commit()
        with self.assertRaisesRegex(ValueError,'sequence'):self.store.read_all()


if __name__=='__main__':unittest.main()
