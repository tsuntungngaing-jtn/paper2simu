"""Optional operator-started mTLS endpoint for fixture-only cross-host tests.

The server owns the only private local database. Client certificate SHA-256
is mapped to a preapproved actor; actor IDs are never accepted from callers.
No production resource, native solver or arbitrary command is exposed.
"""
import hashlib
import json
import ssl
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .review_authority import require_verified
from .fenced_resource import FencedResource

def route(resource,actor,action,body):
    if not isinstance(resource,FencedResource) or not resource.domain.startswith("fixture:") or not isinstance(body,dict):
        raise ValueError("fixture-only resource request")
    require_verified(resource.authority,"round13_fixture_service_request",{"actor":actor,"action":action,"body":body})
    if action=="transfer":
        if set(body)!={"binding","previous_owner","previous_epoch","expires","terminal_receipt","request_id"}:
            raise ValueError("invalid transfer request")
        return resource.transfer(**body,target_owner=actor)
    if action=="lookup":
        if set(body)!={"binding","request_id"}:
            raise ValueError("invalid lookup request")
        return resource.lookup_transfer(**body,actor=actor)
    if action=="observe":
        return resource.observe_current(body)
    if action=="write":
        if set(body)!={"token","request_id","value"}:
            raise ValueError("invalid write request")
        return resource.write_fixture(**body,actor=actor)
    raise PermissionError("unsupported fixture action")

def make_server(address,*,resource,tls_context,peer_actors,authority):
    if not isinstance(tls_context,ssl.SSLContext) or tls_context.verify_mode!=ssl.CERT_REQUIRED or tls_context.minimum_version<ssl.TLSVersion.TLSv1_2:
        raise ValueError("mutual TLS 1.2+ required")
    if authority is not resource.authority:
        raise ValueError("resource authority must be identical")
    peers=dict(peer_actors)
    if not peers or any(not isinstance(k,str) or len(k)!=64 or any(c not in "0123456789abcdef" for c in k)
                        or not isinstance(v,str) or not v for k,v in peers.items()):
        raise ValueError("independently approved peer certificates required")
    require_verified(authority,"round13_fixture_service_deployment",{"address":list(address),"domain":resource.domain,"peers":peers})
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_POST(self):
            try:
                cert=self.connection.getpeercert(binary_form=True)
                actor=peers.get(hashlib.sha256(cert).hexdigest()) if cert else None
                if not actor:
                    raise PermissionError("unregistered peer")
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=65536 or self.headers.get("Transfer-Encoding"):
                    raise ValueError("invalid request size")
                self.connection.settimeout(10)
                payload=json.loads(self.rfile.read(n))
                if self.path not in {"/transfer","/lookup","/observe","/write"}:
                    raise PermissionError("invalid resource endpoint")
                response=route(resource,actor,self.path[1:],payload)
                code=200
            except PermissionError:
                response={"status":"DENIED"};code=403
            except Exception:
                response={"status":"BLOCKED_OR_INVALID"};code=400
            data=json.dumps(response,allow_nan=False).encode()
            self.send_response(code)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server=ThreadingHTTPServer(address,Handler)
    try:
        server.socket=tls_context.wrap_socket(server.socket,server_side=True)
    except Exception:
        server.server_close()
        raise
    return server
