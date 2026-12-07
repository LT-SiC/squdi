"""Client UUID/export isolation and local-only download version tests."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from backend.client_sessions import ClientCircuitStore, normalize_client_id
from server import ClientHTTPServer, Handler

ROOT=Path(__file__).resolve().parents[1]


class ClientStoreTests(unittest.TestCase):
    def test_isolation_and_deep_copy(self):
        a, b = str(uuid4()), str(uuid4())
        s=ClientCircuitStore()
        s.set(a, {'qubits': 1, 'gates': []}, 'code A')
        s.set(b, {'qubits': 2, 'gates': []}, 'code B')
        s.get(a)['circuit']['qubits']=999
        self.assertEqual(s.get(a)['circuit']['qubits'],1)
        self.assertEqual(s.get(a)['qasm'],'code A')
        self.assertEqual(s.get(b)['qasm'],'code B')
        self.assertIsNone(s.get(str(uuid4())))

    def test_cap_and_uuid_validation(self):
        s=ClientCircuitStore(limit=2)
        a,b,c=(str(uuid4()) for _ in range(3))
        for k in (a,b,c):s.set(k,{},'test')
        self.assertIsNone(s.get(a))
        self.assertIsNotNone(s.get(b))
        self.assertIsNotNone(s.get(c))
        for bad in ['a'*36,'../../../file','foo',123, str(uuid4()).upper()[:-1]]:
            with self.assertRaises(ValueError):normalize_client_id(bad)
        self.assertIsNone(normalize_client_id(None))


class ClientHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server=ClientHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addr=f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)

    def post(self, payload):
        req=Request(self.addr+'/api/export',data=json.dumps(payload).encode('utf-8'),headers={'Content-Type':'application/json'},method='POST')
        with urlopen(req, timeout=3) as r:
            return json.load(r)

    def test_two_clients_do_not_overwrite(self):
        a,b=str(uuid4()),str(uuid4())
        ca={'qubits':1,'gates':[{'type':'x','row':0,'col':0}]}
        cb={'qubits':1,'gates':[{'type':'h','row':0,'col':0}]}
        ra=self.post({'client_id':a,'circuit':ca,'format':'qasm'})
        rb=self.post({'client_id':b,'circuit':cb,'format':'qasm'})
        self.assertIn('x q[0];',ra['code'])
        self.assertIn('h q[0];',rb['code'])
        self.assertEqual(ra['client_id'],a)
        self.assertEqual(rb['client_id'],b)
        self.assertEqual(self.server.client_store.get(a)['qasm'],ra['code'])
        self.assertEqual(self.server.client_store.get(b)['qasm'],rb['code'])

    def test_legacy_and_qiskit_are_non_publishing(self):
        a=str(uuid4());c={'qubits':1,'gates':[]}
        self.post({'circuit':c,'format':'qasm'})
        self.post({'client_id':a,'circuit':c,'format':'qiskit'})
        self.assertIsNone(self.server.client_store.get(a))

    def test_bad_client_id_rejected(self):
        with self.assertRaises(HTTPError) as ctx:
            self.post({'client_id':'not-a-uuid','circuit':{'qubits':1,'gates':[]},'format':'qasm'})
        self.assertEqual(ctx.exception.code,400)

    def test_browser_id_and_timestamp_source(self):
        js=(ROOT/'frontend/app.js').read_text(encoding='utf-8')
        self.assertIn('crypto.randomUUID',js)
        self.assertIn('CLIENT_ID = makeClientId()',js)
        self.assertIn('localStorage.getItem(LEGACY_DRAFT_KEY)',js)
        self.assertIn('const DRAFT_KEY =',js)
        self.assertIn('const filename=localQasmFilename()',js)
        self.assertIn('client_id:CLIENT_ID',js)


if __name__=='__main__':unittest.main()
