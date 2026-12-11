"""Site installation producer and existing enrolled-service consumer.

The Scheduler/ACL/account backend is controlled. The real installer parses
approved definitions, creates the original task, publishes the layout, and
passes that layout to the real service consumer. No production grant is made.
"""
import hashlib
import json
from pathlib import Path
import socket
import sys
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from server import local_execution_entry as local, ua_site_provision as provision, ua_site_locator as site
from server.pc10_host_primitives import sha_file, source_digest
from test_ua_site_locator import controlled_registry, ADMIN

SID='S-1-5-21-501'
XML='<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"><Settings><Enabled>true</Enabled></Settings></Task>'


class COMError(OSError):
    def __init__(self,code):
        self.hresult=0x80020009;self.excepinfo=(0,None,None,None,0,code)


class Scheduler:
    def __init__(self,exe):
        self.exe=exe;self.exists=False;self.tasks={};self.creates=0;self.registrations=0;self.lost=False
    def Connect(self): pass
    def GetFolder(self,path):
        if path=='\\' or self.exists: return self
        raise COMError(0x80070002)
    def CreateFolder(self,name,acl):
        assert name=='Paper2Simu' and not self.exists
        self.exists=True;self.creates+=1
    def NewTask(self,flags):
        action=SimpleNamespace(Type=0,Path=r'C:\site\paper2simu-ua-node-delegate.exe',Arguments='literal')
        class Definition:
            def __init__(self):
                self._xml=None
                self.Actions=SimpleNamespace(Count=1,Item=lambda i:action,Create=lambda kind:action)
                self.Principal=SimpleNamespace(UserId=SID,LogonType=2,RunLevel=0)
                self.Settings=SimpleNamespace(Enabled=True,MultipleInstances=2,ExecutionTimeLimit='PT0S')
                self.Triggers=SimpleNamespace(Count=0)
                self.RegistrationInfo=SimpleNamespace()
            @property
            def XmlText(self):
                if self._xml is not None:return self._xml
                from xml.etree.ElementTree import Element,SubElement,tostring
                root=Element('Task');act=SubElement(root,'Actions');exe=SubElement(act,'Exec')
                SubElement(exe,'Command').text=action.Path
                SubElement(exe,'Arguments').text=action.Arguments
                SubElement(root,'UserId').text=self.Principal.UserId
                return tostring(root,encoding='unicode')
            @XmlText.setter
            def XmlText(self,value):self._xml=value
        return Definition()
    def GetTask(self,name):
        if name not in self.tasks: raise COMError(0x80070002)
        return self.tasks[name]
    def RegisterTaskDefinition(self,name,definition,flags,sid,password,logon,acl):
        assert name not in self.tasks and flags==34 and sid==SID and password is None and logon==2
        assert 'WD' not in acl and SID in acl
        task=Mock(Xml=definition.XmlText,Definition=definition,State=3)
        task.GetInstances.return_value.Count=0;task.Run.return_value.InstanceGuid='original-instance'
        self.tasks[name]=task;self.registrations+=1
        if self.lost: raise COMError(0x800706BA)
        return task


def setup(tmp_path,stack,*,fresh=False):
    for name in ('manifests','layouts'): (tmp_path/name).mkdir()
    exe=tmp_path/'delegate.exe';exe.write_bytes(b'controlled executable')
    definition=tmp_path/'delegate.xml';definition.write_text(XML,encoding='utf-8')
    spec=dict(kind='delegate',task_name='original-delegate',service_sid=SID,executable_sha256=sha_file(exe),
              definition=dict(path=str(definition),sha256=sha_file(definition)),dynamic_role=False)
    if fresh:
        spec.pop('definition')
        spec['action']=dict(executable=r'C:\site\paper2simu-ua-node-delegate.exe',
            arguments=['--service',r'C:\site\service.json','--service-sha256','a'*64,
                       '--administrator-sid',ADMIN,'--watch-inbox'],logon='S4U',boot=False)
        definition.unlink()
    request=dict(schema=provision.SCHEMA,administrator_sid=ADMIN,host_id=socket.gethostname().casefold(),
                 source_sha256=source_digest(),manifest_root=str(tmp_path/'manifests'),layout_root=str(tmp_path/'layouts'),services=[spec])
    p=tmp_path/'request.json';p.write_text(json.dumps(request),encoding='utf-8')
    scheduler=Scheduler(exe)
    client=SimpleNamespace(Dispatch=lambda name:scheduler)
    security=SimpleNamespace(ConvertSidToStringSid=lambda sid:sid,ConvertStringSidToSid=lambda sid:sid)
    stack.enter_context(patch.dict(sys.modules,{'win32com':SimpleNamespace(client=client),'win32com.client':client,
        'win32security':security,'pywintypes':SimpleNamespace(com_error=COMError)}))
    stack.enter_context(patch.object(local,'_windows_argv',return_value=['--service',r'C:\site\service.json',
        '--service-sha256','a'*64,'--administrator-sid',ADMIN,'--watch-inbox']))
    stack.enter_context(patch('server.pc10_host_primitives.canonical',return_value=exe))
    stack.enter_context(patch.object(provision,'windows_admin',return_value={'sid':ADMIN}))
    from contextlib import nullcontext
    stack.enter_context(patch.object(provision,'_write_lock',side_effect=nullcontext))
    controlled_registry(stack)
    return scheduler,dict(path=str(p),sha256=sha_file(p))


def test_empty_scheduler_install_then_existing_service_consumer(tmp_path):
    with ExitStack() as stack:
        scheduler,ref=setup(tmp_path,stack)
        protect=lambda p,s:Path(p)
        assert not scheduler.exists and not scheduler.tasks and site.read_site_locator() is None
        receipt=provision.provision_site(ref,protect=protect)
        assert receipt['status']=='SITE_SERVICES_REGISTERED'
        assert receipt['service_readiness']=='UNVERIFIED' and not receipt['native_execution_authorized']
        assert scheduler.creates==scheduler.registrations==1
        assert provision.provision_site(ref,protect=protect)==receipt
        assert scheduler.creates==scheduler.registrations==1
        assert site.read_site_locator()==receipt['locator']
        layout=json.loads(Path(receipt['layout']['path']).read_bytes())
        assert layout['services'][0]['definition_sha256']==hashlib.sha256(XML.encode()).hexdigest()
        result=local.ensure_enrolled_services(receipt['layout'],ADMIN,protect=protect)
        assert result['services'][0]['status']=='ORIGINAL_SERVICE_START_REQUESTED'
        scheduler.tasks['original-delegate'].Run.assert_called_once_with(None)
        # Changed original XML never gets overwritten on reinstall.
        scheduler.tasks['original-delegate'].Xml=XML.replace('true','false')
        with pytest.raises(PermissionError,match='conflicting original scheduler definition'):
            provision.provision_site(ref,protect=protect)
        assert scheduler.registrations==1


def test_lost_registration_response_reconciles_without_repeating(tmp_path):
    with ExitStack() as stack:
        scheduler,ref=setup(tmp_path,stack);scheduler.lost=True
        protect=lambda p,s:Path(p)
        with pytest.raises(COMError):provision.provision_site(ref,protect=protect)
        assert scheduler.registrations==1 and not list((tmp_path/'layouts').iterdir())
        assert site.read_site_locator() is None
        receipt=provision.provision_site(ref,protect=protect)
        assert receipt['status']=='SITE_SERVICES_REGISTERED' and scheduler.registrations==1


def test_changed_definition_fails_before_create(tmp_path):
    with ExitStack() as stack:
        scheduler,ref=setup(tmp_path,stack)
        (tmp_path/'delegate.xml').write_text('<Task/>',encoding='utf-8')
        with pytest.raises(PermissionError,match='definition changed'):
            provision.provision_site(ref,protect=lambda p,s:Path(p))
        assert not scheduler.exists and not scheduler.tasks


def test_fresh_install_builds_task_definition_without_xml(tmp_path):
    with ExitStack() as stack:
        scheduler,ref=setup(tmp_path,stack,fresh=True)
        assert not list(tmp_path.glob('*.xml')) and not scheduler.tasks
        receipt=provision.provision_site(ref,protect=lambda p,s:Path(p))
        task=scheduler.tasks['original-delegate']
        assert '--watch-inbox' in task.Definition.Actions.Item(1).Arguments
        assert task.Definition.Principal.UserId==SID
        assert task.Definition.Settings.ExecutionTimeLimit=='PT0S'
        assert receipt['status']=='SITE_SERVICES_REGISTERED'
        assert provision.provision_site(ref,protect=lambda p,s:Path(p))==receipt
        assert scheduler.registrations==1
