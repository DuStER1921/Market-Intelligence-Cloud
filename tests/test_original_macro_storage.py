import unittest
from datetime import timedelta
from unittest.mock import Mock
import requests
from scripts import original_macro_storage as s
from scripts.drive_storage import StorageError
from test_production_collectors import MemoryStore

class OriginalStorageTests(unittest.TestCase):
    def setUp(self):
        self.store=MemoryStore()
        self.folder=s.registry(self.store)
        self.day=s.FIRST

    def collect(self,day=None,fetch=s.fake):
        return s.collect(self.store,self.folder,day or self.day,fetch)

    def test_synthetic_full_and_replay(self):
        result=s.synthetic(self.store)
        before=self.store.writes
        self.assertEqual(result,s.synthetic(self.store))
        self.assertEqual(self.store.writes,before)
        self.assertEqual((result["observations"],result["revisions"],result["unique_periods"]),(52,1,26))

    def test_same_day_no_fetch(self):
        self.collect()
        before=self.store.writes
        fetch=Mock(side_effect=AssertionError)
        self.assertEqual(self.collect(fetch=fetch)["outcome"],"unchanged")
        fetch.assert_not_called()
        self.assertEqual(before,self.store.writes)

    def test_distinct_vintages_preserve_original(self):
        self.collect()
        original=s.read(self.store,self.folder,self.day)
        self.collect(self.day+timedelta(days=1))
        self.assertEqual(s.read(self.store,self.folder,self.day),original)
        self.assertEqual(s.audit(self.store,self.folder)["revisions"],1)

    def test_numeric_format_not_revision(self):
        self.collect()
        def fetch(day):
            rows=s.fake(day)
            for row in rows:
                row["value"]="100.000"
            return rows
        self.collect(self.day+timedelta(days=1),fetch)
        self.assertEqual(s.audit(self.store,self.folder)["revisions"],0)

    def test_missing_series_no_write(self):
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"P7B_COVERAGE"):
            self.collect(fetch=lambda day:s.fake(day)[:-1])
        self.assertEqual(self.store.writes,before)

    def test_duplicate_no_write(self):
        def fetch(day):
            rows=s.fake(day)
            return [rows[0],*rows]
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"P7B_DUPLICATE"):
            self.collect(fetch=fetch)
        self.assertEqual(self.store.writes,before)

    def test_invalid_vintage_no_write(self):
        def fetch(day):
            rows=s.fake(day);rows[0]["vintage"]="HISTORICAL_PIT"
            return rows
        with self.assertRaisesRegex(StorageError,"P7B_VINTAGE"):
            self.collect(fetch=fetch)

    def test_wrong_capture_day(self):
        with self.assertRaisesRegex(StorageError,"P7B_CAPTURE_DAY"):
            self.collect(fetch=lambda day:s.fake(day+timedelta(days=1)))

    def test_bad_value(self):
        def fetch(day):
            rows=s.fake(day);rows[0]["value"]="NaN"
            return rows
        with self.assertRaisesRegex(StorageError,"P7B_VALUE"):
            self.collect(fetch=fetch)

    def test_corruption_blocks_replay(self):
        self.collect()
        key=(self.folder,self.day.isoformat()+".json.gz")
        meta,data=self.store.files[key]
        self.store.files[key]=(meta,data+b"corrupt")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            self.collect()

    def test_ambiguous_write_recovery(self):
        self.store.crash=True
        with self.assertRaises(requests.Timeout):
            self.collect()
        before=self.store.writes
        fetch=Mock(side_effect=AssertionError)
        self.assertEqual(self.collect(fetch=fetch)["outcome"],"unchanged")
        self.assertEqual(self.store.writes,before)
        fetch.assert_not_called()

    def test_clock_regression(self):
        self.collect(self.day+timedelta(days=1))
        with self.assertRaisesRegex(StorageError,"P7B_CLOCK_REGRESSION"):
            self.collect()

    def test_registry_drift(self):
        key=(self.folder,s.REGISTRY)
        meta,data=self.store.files[key]
        self.store.files[key]=(meta,data+b"corrupt")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            s.registry(self.store)
