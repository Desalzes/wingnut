"""Faults at the boundary between individually well-formed observations."""

from copy import deepcopy
from pathlib import Path
import unittest

import trial
from external import banks


class JoinTests(unittest.TestCase):
    def setUp(self):
        self.owner = dict(markers=[100,500,800], first_offer=299, conversion=300,
                          last_grant=480, last_return=481)
        self.acc = dict(start=550, done=775)
        self.ack = dict(inbound=dict(last_reply=250), outbound=dict(last_reply=850), conversion=300)
        self.ext = dict(start=100, descriptor=125, end=900, elapsed=800)
        self.args = self.owner, self.acc, self.ack, self.ext

    def test_charge(self):
        self.assertEqual(trial.partition(*self.args),
                         dict(ingress=150, conversion_and_sync=250, configuration=50,
                              mover=225, poll_tail=25, egress=100))

    def test_shared_copy_handoff(self):
        ack = dict(transfers=[dict(enqueue=t) for t in (150,170,830)])
        flags = dict(read_mode=[148,152],published=[828,834])
        trial.handoff(flags,ack)
        for key,t in (("read_mode",150),("published",830)):
            with self.assertRaisesRegex(ValueError,"DMA before shared"):
                trial.handoff(flags | {key:[t,t+1]},ack)

    def test_disagree(self):
        for n,k,v in ((0,"last_return",500), (0,"conversion",299), (0,"first_offer",250), (1,"start",500),
                      (1,"done",800), (2,"inbound",{"last_reply":300}),
                      (2,"outbound",{"last_reply":900}), (3,"elapsed",799), (3,"descriptor",250)):
            test = deepcopy(self.args)
            test[n][k] = v
            with self.subTest(key=k), self.assertRaises(ValueError):
                trial.partition(*test)

    def test_grants(self):
        image = bytes(range(256))*(banks.LIMIT//256)
        acc = dict(start=10, done=3000)
        for key, base, offset, count in (("reads",banks.PACKED,11,2112), ("writes",banks.Y,2400,256)):
            acc[key] = [[offset+i,a,255,banks.word(image,a)]
                        for i, a in enumerate(range(base,base+8*count,8))]
        grants = trial.grant_map(acc, image)
        self.assertEqual(len(grants),2368)
        self.assertEqual(grants[banks.PACKED],(11,0,255,0))
        self.assertEqual(grants[banks.Y],(2400,1,255,banks.word(image,banks.Y)))
        for key in ("reads","writes"):
            for field in range(4):
                original = acc[key][-1][field]
                # A gap could be a legitimate stall. Repeating the previous
                # grant edge on this port is unambiguously wrong.
                acc[key][-1][field] = acc[key][-2][0] if field == 0 else original ^ 1
                with self.subTest(key=key, field=field), self.assertRaises(ValueError):
                    trial.grant_map(acc, image)
                acc[key][-1][field] = original
            last = acc[key].pop()
            with self.assertRaises(ValueError):
                trial.grant_map(acc, image)
            acc[key].append(last)

    def test_forbidden_jobs(self):
        for gap,traced,fault in ((1,True,None),(4,False,"first"),(0,True,"last"),
                                 (2,False,None),(0,False,"other"),(False,False,None)):
            with self.assertRaisesRegex(ValueError,"trial settings"):
                trial.check(Path("."),Path("absent"),0,gap,traced,fault)
