"""Standalone tests of the Qudi Spin Circuit Studio session/job ledger (no hardware)."""
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1] / 'src' / 'qudi' / 'logic' / 'spin_circuit_studio'
sys.path.insert(0,str(ROOT))
from identity_jobs import IdentityJobStore


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'jobs.json'
        self.store = IdentityJobStore(self.path)
        self.alice, self.bob = str(uuid4()), str(uuid4())

    def test_isolates_two_clients(self):
        self.store.save_export(self.alice,'alice',{'qubits':2},'A')
        self.store.save_export(self.bob,'bob',{'qubits':3},'B')
        restored=IdentityJobStore(self.path)
        self.assertEqual(restored.get_session(self.alice)['qasm'],'A')
        self.assertEqual(restored.get_session(self.bob)['qasm'],'B')

    def test_compiled_jobs_have_unique_ids_and_never_report_queued(self):
        a=self.store.record_compiled(self.alice,'alice',{'qubits':2},'qiskit','one.py')
        b=self.store.record_compiled(self.alice,'alice',{'qubits':2},'qiskit','two.py')
        self.assertNotEqual(a['job_id'],b['job_id'])
        self.assertEqual(a['status'],'compiled_not_queued')
        self.assertEqual(len(IdentityJobStore(self.path).jobs_for_client(self.alice)),2)
        self.assertFalse(IdentityJobStore(self.path).jobs_for_client(self.bob))

if __name__ == '__main__':unittest.main()
