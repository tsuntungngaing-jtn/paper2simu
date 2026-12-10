"""Installed entry wiring: no real Windows/role/native process in this fixture."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

from server import ua_host_entry as entry
from server.pc10_host_primitives import sha_file


class InstalledHost(TestCase):
    def test_exact_resource_binding_and_existing_composition(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir()
            db=root/"original.db";db.touch()
            config_path=root/"host.json"
            config=dict(project=dict(schema=entry.APPEND_SCHEMA,resource_id="original"),
                        source_sha256="a"*64)
            config_path.write_text(json.dumps(config),encoding="utf-8")
            manifest=root/"manifest.json"
            cfg=dict(schema=entry.SCHEMA,administrator_sid="admin",
                host_id=socket.gethostname().casefold(),source_sha256="a"*64,
                host_config=dict(path=str(config_path),sha256=sha_file(config_path)),
                commissioning={"path":"original-signed","sha256":"b"*64},
                index_sha256="c"*64,coordination_db=str(db),output_root=str(out),roles={})
            manifest.write_text(json.dumps(cfg),encoding="utf-8")
            pin=sha_file(manifest)
            runtime=SimpleNamespace(require_a04_gate=True,tool_role="operator",resource_id="original",
                coordination_path=str(db),executor=Mock())
            authority=object()
            with patch.object(entry,"_windows_host",return_value=True), patch.object(entry,"local_process_identity",return_value={"sid":"writer"}), \
                 patch.object(entry,"protected",side_effect=lambda p,sid:Path(p)), \
                 patch.object(entry,"canonical",side_effect=lambda p:Path(p)), \
                 patch.object(entry,"source_digest",return_value="a"*64), \
                 patch.object(entry,"validate_host_configuration"), \
                 patch.object(entry,"Runtime",return_value=runtime) as make, \
                 patch.object(entry,"read_local_resource_receipt",return_value={"roots":[str(out)]}), \
                 patch.object(entry,"open_live_authority",return_value=authority) as verify, \
                 patch.object(entry,"run_enrolled_ua_project",return_value={"status":"original"}) as run:
                with self.assertRaisesRegex(PermissionError,"resource execution host"):
                    entry.run_installed_host(manifest,pin,"admin","wrong-host")
                make.assert_not_called()
                with self.assertRaisesRegex(PermissionError,"manifest"):
                    entry.run_installed_host(manifest,"0"*64,"admin",socket.gethostname())
                make.assert_not_called()
                runtime.resource_id="other"
                with self.assertRaisesRegex(PermissionError,"strict runtime"):
                    entry.run_installed_host(manifest,pin,"admin",socket.gethostname())
                verify.assert_not_called()
                run.assert_not_called()
                runtime.resource_id="original"
                self.assertEqual(entry.run_installed_host(manifest,pin,"admin",socket.gethostname()),
                    {"status":"original"})
                run.assert_called_once_with(config_path,runtime=runtime,authority=authority,
                    administrator_sid="admin",role_launches=None,commissioning_ref=cfg["commissioning"])
                self.assertEqual(runtime.executor.shutdown.call_count,2)
