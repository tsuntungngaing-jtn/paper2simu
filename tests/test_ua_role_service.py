"""Controlled role transport exercises actual lifecycle restriction; no field OS claim."""
import hashlib
from unittest import TestCase
from unittest.mock import Mock
from server.review_authority import content_digest
from server.ua_role_service import RoleLifecycle,RoleAppServer


class RoleTransport(TestCase):
    def test_fixed_readonly_lifecycle_and_exact_independent_processes(self):
        p=dict(sid="S-1-5-21-100-200-300-1001",pid=10,birth_ns=11)
        s=dict(p,pid=20,birth_ns=21)
        pin=dict(pipe=r"\\.\pipe\Paper2Simu-A04-controlled-role",server_identity=s,
            provider_identity=p,role_config_sha256="a"*64)
        config=dict(workspace="approved",role_transport=pin)
        enrollment=dict(roles=["A05"],provider_instance="original")
        binding={"idempotency_key":"task"}
        roster={"task":{"binding":binding,"prompt":"approved prompt"}}
        info=dict(role="A05",role_config_sha256=pin["role_config_sha256"],
            gateway_configuration_sha256=content_digest({"workspace":"approved"}),
            enrollment_sha256=content_digest(enrollment),roster_sha256=content_digest(roster),
            service_identity=s,provider_identity=p,initialize={"version":"controlled"})
        provider=Mock()
        provider.start_thread.return_value="thread"
        provider.start_turn.return_value="turn"
        provider.read_turn.return_value={"status":"completed"}
        relay=RoleLifecycle(provider,"approved",{"task":"approved prompt"},info)
        def exchange(name,server,request):
            self.assertEqual(name,pin["pipe"])
            self.assertEqual(server,s)
            return dict(ok=True,result=relay.dispatch(request))
        client=RoleAppServer(pin=pin,configuration=config,enrollment=enrollment,roster=roster,
            protocol=object(),exchange=exchange,observe=lambda pid:{10:p,20:s}[pid])
        self.assertEqual(client.observation()["pid"],10)
        with self.assertRaises(PermissionError):
            relay.dispatch(dict(method="start_thread",params={"cwd":"wrong","binding_key":"task",
                "prompt_sha256":hashlib.sha256(b"approved prompt").hexdigest()}))
        with self.assertRaises(PermissionError):
            client.start_thread("approved")
        self.assertEqual(client.start_approved_thread(binding,"approved prompt","approved"),"thread")
        with self.assertRaises(PermissionError):
            relay.dispatch(dict(method="start_thread",params={"cwd":"approved","binding_key":"task",
                "prompt_sha256":hashlib.sha256(b"approved prompt").hexdigest()}))
        provider.start_thread.assert_called_once_with("approved")
        with self.assertRaises(PermissionError):
            relay.dispatch(dict(method="start_turn",params={"thread":"thread","prompt":"changed"}))
        self.assertEqual(client.start_turn("thread","approved prompt"),"turn")
        with self.assertRaises(PermissionError):
            relay.dispatch(dict(method="start_turn",params={"thread":"thread","prompt":"approved prompt"}))
        with self.assertRaises(PermissionError):
            relay.dispatch(dict(method="native_write",params={}))
        self.assertEqual(client.read_turn("thread","turn"),{"status":"completed"})
        provider.start_turn.assert_called_once_with("thread","approved prompt")
        with self.assertRaises(PermissionError):
            client.rpc("arbitrary",{})
        client.close()
        with self.assertRaises(PermissionError):
            client.read_turn("thread","turn")
        provider.close.assert_not_called()
        with self.assertRaises(PermissionError):
            RoleAppServer(pin=pin,configuration=config,enrollment=enrollment,roster=roster,
                protocol=object(),exchange=exchange,observe=lambda pid:dict(p,pid=pid))
