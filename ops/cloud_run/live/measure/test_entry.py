"""Reject unexpected credentials, packets and secondary HTTP destinations."""
import asyncio
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

import httpx

E = runpy.run_path(str(Path(__file__).with_name("entry.py")))
testpath = "https://example.invalid/inference/v1/chat/completions"
packet = {"model":E["MODEL"],"temperature":0,"stream":False,"max_tokens":2048,
          "chat_template_kwargs":{"enable_thinking":False},"messages":[{"role":"user","content":"架空入力"}]}


class Guard(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(E["valid_endpoint"].__globals__,
                                     HOST=E["hashlib"].sha256(b"example.invalid").hexdigest()))

    def test_reject(self):
        self.assertTrue(E["valid_endpoint"](testpath))
        for url in (testpath+"?extra",testpath+"#hash",testpath.replace("https","http"),
                    testpath.replace("invalid","invalid.other"),testpath.replace("inference","..")):
            self.assertFalse(E["valid_endpoint"](url))

    def test_redirect(self):
        async def task():
            calls=[]
            def fake(request):
                calls.append(str(request.url))
                return httpx.Response(307,headers={"Location":"https://other.invalid/"})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake),follow_redirects=False) as client:
                p=E["Generate"](True,client,(testpath,"f"*28,E["MODEL"]))
                with self.assertRaises(ValueError):
                    await p(packet)
                with self.assertRaises(ValueError):
                    await p(packet)
                self.assertEqual(p.error,"provider")
                self.assertEqual(calls,[testpath])
        asyncio.run(task())

    def test_count_before_network(self):
        p=E["Generate"](True,None,(testpath,"f"*28,E["MODEL"]))
        p.calls=111
        self.assertRaises(ValueError,asyncio.run,p(packet))
        self.assertEqual(p.error,"counts")

    def test_malformed_before_network(self):
        p=E["Generate"](True,None,(testpath,"f"*28,E["MODEL"]))
        self.assertRaises(ValueError,asyncio.run,p(dict(packet,stream=True)))
        self.assertEqual(p.calls,0)
        self.assertRaises(ValueError,E["Generate"],False,None,("","unexpected",""))
