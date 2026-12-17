"""No actual login or requests. Exercise the later connection with four fictitious services."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
L = runpy.run_path(str(HERE/"link_login.py"))
F = runpy.run_path(str(HERE/"test_from_render.py"))
B = L["B"]


class Scoped(unittest.TestCase):
    def setUp(self):
        self.source=F["Source"]()
        self.overrides=B["inputs"](F["args"]())
        self.pins={role:sha256((s["ownerId"]+":"+s["id"]).encode()).hexdigest()
                   for role,s in self.source.services.items()}
        self.enterContext(patch.dict(L["PINS"],self.pins))
        self.enterContext(patch("urllib.request.build_opener",side_effect=AssertionError))
        self.enterContext(patch("subprocess.run",side_effect=AssertionError))
        self.reader=L["service_reader"](self.source,self.overrides)

    def test_scoped(self):
        events=[]
        @contextmanager
        def session(restrict):
            events.append("approved")
            try:
                yield restrict(self.source)
            finally:
                events.append("revoked")
        with patch.dict(L["CLI"],owner_session=session):
            settings=B["CONFIG"]["normalize"](L["collect"](self.overrides))
        self.assertEqual(events,["approved","revoked"])
        self.assertEqual({k:len(v) for k,v in settings.items()},dict(api=61,worker=24,daily=2,push=4))
        self.assertTrue(all(not path.endswith(tuple(self.overrides)) for path in self.source.calls))
        self.assertEqual(len(self.source.calls),len(set(self.source.calls)))

    def test_foreign_identity_stops_before_read(self):
        for role in self.pins:
            self.source.calls.clear()
            with patch.dict(L["PINS"],{role:"other"}):
                scoped=L["service_reader"](self.source,self.overrides)
                self.assertRaisesRegex(SystemExit,"source-identity",B["collect"],scoped,self.overrides)
            self.assertTrue(all(path.startswith("?") for path in self.source.calls))

    def test_reject_extra_reads(self):
        before="/srv-worker/env-vars/EMLIS_NATURAL_REPLY_MODEL"
        self.assertRaisesRegex(SystemExit,"source-discovery",self.reader,before)
        B["discover"](self.reader)
        self.reader(before)
        length=len(self.source.calls)
        for path in (before, "/srv-worker/env-vars/UNRELATED", "/srv-worker/secret-files/file.pem",
                     "/srv-worker/env-vars", "/srv-api/env-vars/EMLIS_STRIPE_CHECKOUT_ENABLED",
                     "/srv-api/env-vars/"+B["CORS"], "/srv-api/env-vars/"+B["AUDIENCE"]):
            self.assertRaisesRegex(SystemExit,"source-scope",self.reader,path)
        self.assertEqual(len(self.source.calls),length)

    def test_wrong_file_reference(self):
        B["discover"](self.reader)
        name=B["CONFIG"]["FCM"]
        self.source.settings["worker"][name]="/etc/secrets/../other"
        self.assertRaisesRegex(SystemExit,"source-file",self.reader,"/srv-worker/env-vars/"+name)
        self.assertRaisesRegex(SystemExit,"source-scope",self.reader,"/srv-worker/secret-files/other")
