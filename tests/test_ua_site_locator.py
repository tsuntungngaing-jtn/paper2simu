"""Actual locator writer/reader and CLI; only OS registry/ACL/token controlled."""
from contextlib import nullcontext, redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import socket
import sys
from unittest.mock import patch, Mock

import pytest
from server import ua_host_entry as entry, ua_site_locator as site

ADMIN = 'S-1-5-21-500'
MISSING = dict(status='NOT_FOUND_IN_QUERIED_SCOPE',stage='folder',
               outer_hresult='0x80020009',inner_hresult='0x80070002',
               effective_hresult='0x80070002',task_origin='UNKNOWN',native_execution='NOT_RUN')


class Registry:
    """Controlled registry boundary; no precreated locator or mocked producer."""
    KEY_READ=1; KEY_SET_VALUE=2; KEY_WOW64_64KEY=4; REG_SZ=1
    def __init__(self): self.keys={}; self.writes=0; self.denied=False
    def OpenKey(self,hive,name,*args):
        if self.denied: raise PermissionError(13,'registry access denied')
        if (hive,name) not in self.keys: raise FileNotFoundError(name)
        return nullcontext((hive,name))
    def CreateKeyEx(self,hive,name,*args):
        self.keys.setdefault((hive,name),{})
        return nullcontext((hive,name))
    def QueryValueEx(self,key,name):
        try: return self.keys[key][name]
        except KeyError: raise FileNotFoundError(name)
    def SetValueEx(self,key,name,reserved,kind,value):
        self.writes+=1; self.keys[key][name]=(value,kind)
    def FlushKey(self,key): pass


def controlled_registry(stack,admin=ADMIN):
    registry=Registry()
    stack.enter_context(patch.object(site,'_registry',return_value=(registry,'HKLM')))
    stack.enter_context(patch.object(site,'windows_admin',return_value={'sid':admin}))
    stack.enter_context(patch.object(site,'_write_lock',side_effect=nullcontext))
    return registry


UNAVAILABLE = dict(status='BACKEND_UNAVAILABLE',stage='import',
                   task_origin='UNKNOWN',native_execution='NOT_RUN')


@pytest.mark.parametrize("scheduler_report", [MISSING, UNAVAILABLE])
def test_site_registered_once_and_discovered_without_environment(tmp_path, scheduler_report):
    from contextlib import ExitStack
    root=tmp_path/'manifests'; root.mkdir()
    other=tmp_path/'other'; other.mkdir()
    with ExitStack() as stack:
        reg=controlled_registry(stack)
        stack.enter_context(patch.dict(os.environ,{},clear=True))
        stack.enter_context(patch('server.local_execution_entry.discover_local_strict_task',return_value=scheduler_report))
        stack.enter_context(patch.object(entry,'_windows_host',return_value=True))
        stack.enter_context(patch.object(entry,'protected',side_effect=lambda p,s:Path(p)))
        assert site.read_site_locator() is None
        result=site.register_site_locator(root,protect=lambda p,s:Path(p))
        assert result['status']=='SITE_LOCATOR_REGISTERED'
        assert not result['native_execution_authorized']
        assert site.register_site_locator(root,protect=lambda p,s:Path(p))==result
        assert reg.writes==1
        with pytest.raises(PermissionError,match='conflicting original'):
            site.register_site_locator(other,protect=lambda p,s:Path(p))
        assert site.read_site_locator()==result['locator']
        # No registered project: a locator is never authority or FIRST.
        report=entry.resolve_local_strict_entry('case','op')
        assert report['status']=='NOT_FOUND_IN_QUERIED_SCOPE'
        assert report['locator_source']=='MACHINE_SITE_REGISTRY'
        assert report['scheduler_discovery']==scheduler_report
        assert report['task_origin']=='UNKNOWN'
        assert not report['native_execution_authorized']
        match=dict(status='FOUND_UNVERIFIED',case_id='case',operation_id='op',
                   manifest=dict(path='original',sha256='a'*64),administrator_sid=ADMIN)
        with patch.object(entry,'discover_published_strict_entry',return_value=dict(status='FOUND_UNVERIFIED',match=match)) as find, \
             patch.object(entry,'run_installed_host',return_value={'status':'original'}) as run:
            assert entry.run_discovered_host('case','op')=={'status':'original'}
            find.assert_called_once_with(str(root),ADMIN,'case','op')
            run.assert_called_once_with('original','a'*64,ADMIN,None,case_id='case',operation_id='op')
            reg.denied=True
            find.reset_mock();run.reset_mock()
            with pytest.raises(PermissionError) as e:
                entry.run_discovered_host('case','op')
            assert e.value.entry_discovery['status']=='ACCESS_DENIED'
            find.assert_not_called();run.assert_not_called()
            reg.denied=False
            # A malformed registry record must not trigger legacy fallback.
            reg.keys['HKLM',site.KEY][site.VALUE]=('not-json',reg.REG_SZ)
            with patch.dict(os.environ,dict(zip(entry.LOCAL_LOCATOR_ENV,('old','b'*64,ADMIN)))):
                with pytest.raises(PermissionError): entry.run_discovered_host('case','op')
            find.assert_not_called();run.assert_not_called()


def test_cli_retains_original_scheduler_error(tmp_path):
    with patch.dict(os.environ,{},clear=True), \
         patch.object(site,'read_site_locator',return_value=None), \
         patch('server.local_execution_entry.discover_local_strict_task',return_value=MISSING), \
         patch.object(sys,'argv',['paper2simu-ua-host','--case','case','--operation','op']), \
         redirect_stderr(StringIO()) as stderr:
        with pytest.raises(SystemExit) as exc: entry.main()
    assert exc.value.code==1
    report=json.loads(stderr.getvalue())
    discovery=report['entry_discovery']
    assert discovery['status']==MISSING['status']
    assert discovery['scheduler_discovery']==MISSING
    assert discovery['locator_configuration']=='MISSING_MACHINE_AND_PROCESS_LOCATORS'
    assert discovery['task_origin']=='UNKNOWN'


def test_unavailable_scheduler_requires_durable_locator_and_never_uses_env():
    with patch.dict(os.environ,dict(zip(entry.LOCAL_LOCATOR_ENV,('old','b'*64,ADMIN))),clear=True), \
         patch.object(site,'read_site_locator',return_value=None), \
         patch('server.local_execution_entry.discover_local_strict_task',return_value=UNAVAILABLE), \
         patch.object(entry,'discover_installed_host') as locate, \
         patch.object(entry,'run_installed_host') as run:
        with pytest.raises(PermissionError) as exc:
            entry.run_discovered_host('case','op')
        report=exc.value.entry_discovery
        assert report['status']=='BACKEND_UNAVAILABLE'
        assert report['locator_configuration']=='MISSING_MACHINE_SITE_LOCATOR'
        assert report['scheduler_discovery']==UNAVAILABLE
        assert report['task_origin']=='UNKNOWN'
        locate.assert_not_called()
        run.assert_not_called()


@pytest.mark.parametrize("status", ["ACCESS_DENIED", "UNKNOWN", "DEPLOYMENT_INCOMPATIBLE", "UNREACHABLE"])
def test_uncertain_scheduler_never_reads_durable_locator(status):
    report=dict(MISSING,status=status)
    with patch('server.local_execution_entry.discover_local_strict_task',return_value=report), \
         patch.object(site,'read_site_locator') as read, \
         patch.object(entry,'run_installed_host') as run:
        with pytest.raises(PermissionError) as exc:
            entry.run_discovered_host('case','op')
        assert exc.value.entry_discovery==report
        read.assert_not_called()
        run.assert_not_called()


def test_nonadministrator_cannot_register(tmp_path):
    with patch.object(site,'windows_admin',side_effect=PermissionError('elevation required')), \
         patch.object(site,'_registry') as reg:
        with pytest.raises(PermissionError): site.register_site_locator(tmp_path,protect=lambda p,s:Path(p))
        reg.assert_not_called()


@pytest.mark.skipif(os.name!='nt',reason='real Windows registry API required')
def test_windows_registry_roundtrip(tmp_path):
    # Use disposable HKCU key, not the machine's production registration.
    # Actual Windows registry and mutex; controlled administrator/ACL boundary.
    import winreg
    from uuid import uuid4
    key=r'SOFTWARE\Paper2Simu-Test-'+uuid4().hex
    try:
        with patch.object(site,'KEY',key), patch.object(site,'_registry',return_value=(winreg,winreg.HKEY_CURRENT_USER)), \
             patch.object(site,'windows_admin',return_value={'sid':ADMIN}):
            assert site.read_site_locator() is None
            receipt=site.register_site_locator(tmp_path,protect=lambda p,s:Path(p))
            assert site.read_site_locator()==receipt['locator']
            assert site.register_site_locator(tmp_path,protect=lambda p,s:Path(p))==receipt
    finally:
        try: winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER,key,winreg.KEY_WOW64_64KEY,0)
        except FileNotFoundError: pass
