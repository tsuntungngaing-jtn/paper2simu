"""Actual Ed25519 decisions; controlled local transport, no real site issuer."""
import base64
import socket
import time
from unittest import TestCase
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from server.historical_evidence import canonical
from server.review_authority import content_digest
from server.ua_live_authority import SignedLiveVerifier,PROTOCOL


class LiveAuthority(TestCase):
    def test_exact_signed_challenge_deny_replay_and_revocation(self):
        key=Ed25519PrivateKey.generate()
        trust=dict(host_id=socket.gethostname().casefold(),resource_id="r",principals={
            "independent":dict(role="independent_reviewer",public_key=base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode())})
        enrollment=dict(pipe=r"\\.\pipe\Paper2Simu-A04-live-review",
            server_identity=dict(sid="S-1-5-21-100-200-300-1001",pid=99,birth_ns=1),
            principal="independent",allowed_kinds=["native_clock_event"],timeout_seconds=.2)
        calls=[]; prior=[]; mode=["allow"]; enrolled=[True]
        def exchange(pipe,identity,request):
            self.assertEqual(pipe,enrollment["pipe"])
            self.assertEqual(identity,enrollment["server_identity"])
            calls.append(request)
            if mode[0]=="replay":
                return prior[0]
            at=time.time_ns()
            statement=dict(protocol=PROTOCOL,request_sha256=content_digest(request),
                principal="independent",decision="DENY" if mode[0]=="deny" else "ALLOW",
                issued_ns=at,expires_ns=at+1_000_000_000)
            if mode[0]=="expired":
                statement["expires_ns"]=at
            signature=base64.b64encode(key.sign(canonical(statement))).decode()
            if mode[0]=="changed":
                statement["request_sha256"]="0"*64
            response=dict(statement=statement,signature=signature)
            prior.append(response)
            return response
        verifier=SignedLiveVerifier(enrollment=enrollment,trust=trust,administrator_sid="S-1-5-21-100-200-300-1002",
            project_sha256="a"*64,plan_sha256="b"*64,index_sha256="c"*64,resource_id="r",
            source_sha256="d"*64,recheck=lambda:enrolled[0],exchange=exchange)
        verify=verifier.authority.verify
        self.assertTrue(verify("native_clock_event",{"operation":"original"}))
        for state in ("deny","replay","expired","changed"):
            mode[0]=state
            self.assertFalse(verify("native_clock_event",{"operation":"original"}))
        self.assertEqual(len({c["nonce"] for c in calls}),len(calls))
        count=len(calls)
        self.assertFalse(verify("native_a04_write_grant",{}))
        enrolled[0]=False
        self.assertFalse(verify("native_clock_event",{}))
        self.assertEqual(len(calls),count)
        enrolled[0]=True
        def failure(*args):
            raise OSError("lost response")
        verifier.exchange=failure
        self.assertFalse(verify("native_clock_event",{}))
        self.assertTrue(verifier.fenced)
        verifier.exchange=exchange
        self.assertFalse(verify("native_clock_event",{}))
        self.assertEqual(len(calls),count)
