"""Offline contract tests for the separate one-shot diagnostic."""
import asyncio
from unittest.mock import patch,AsyncMock
from pathlib import Path
import unittest
from scripts import comsol_stdio_check as tool


class Probe(unittest.IsolatedAsyncioTestCase):
    async def test_only_doctor(self):
        root=Path(__file__).resolve().parents[1]
        with patch.object(tool,"stdio_client") as c, patch.object(tool,"ClientSession") as s:
            c.return_value.__aenter__.return_value=(None,None)
            session=s.return_value.__aenter__.return_value
            session.initialize.return_value.protocolVersion="MOCK"
            session.list_tools.return_value.tools=[]
            response=session.call_tool.return_value
            response.isError=False
            response.structuredContent=dict(success=True,runtime_root=str(root),paper2simu_version="0.6.6")
            await tool.verify(root,"0.6.6","6.4")
            session.call_tool.assert_awaited_once_with("comsol_doctor",{})
            params=c.call_args.args[0]
            self.assertEqual(params.env["COMSOL_ALLOW_CODE"],"0")
            self.assertIn("stdio",params.args)
            response.structuredContent["runtime_root"]=str(root.parent)
            with self.assertRaisesRegex(RuntimeError,"path mismatch"):
                await tool.verify(root,"0.6.6","6.4")
            response.structuredContent["runtime_root"]=str(root)
            def warn(*args,errlog):
                errlog.write("JVM preparation failed")
                return c.return_value
            c.side_effect=warn
            with self.assertRaisesRegex(RuntimeError,"JVM preparation failed"):
                await tool.verify(root,"0.6.6","6.4")
