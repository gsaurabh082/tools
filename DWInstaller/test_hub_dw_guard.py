"""Test the actual launcher functions without loading DevHub's process scanner."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock
import urllib.error
from fastapi import HTTPException


class RestartGuardTests(unittest.TestCase):
    def setUp(self):
        source=Path(__file__).parent.parent/'hub'/'hub.py'
        tree=ast.parse(source.read_text(encoding='utf-8'))
        names={'_protect_dw_operation','launch_service','stop_service'}
        functions=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
        for node in functions:node.decorator_list=[]
        self.reply=MagicMock();self.reply.__enter__.return_value.read.return_value=b'{"jobs":[]}'
        self.urlopen=MagicMock(return_value=self.reply)
        self.stop=MagicMock(return_value=1)
        self.payload=MagicMock(return_value={'running':True,'port':51477})
        self.ns={'HTTPException':HTTPException,'json':json,'time':MagicMock(),
            'urllib':SimpleNamespace(request=SimpleNamespace(urlopen=self.urlopen),error=urllib.error),
            '_svc_payload':self.payload,'_stop_service':self.stop,'_launch_silent':MagicMock(return_value=Path('dw.log')),
            '_scan_cache':{'procs':[1]},'DEFAULT_LAUNCH_TIMEOUT':30,
            '_SERVICES':[{'id':'dw-installer','name':'DoseWatch','launch':{'type':'python'}}]}
        exec(compile(ast.Module(body=functions,type_ignores=[]),str(source),'exec'),self.ns)

    def test_restart_and_stop_cannot_interrupt_active_vm_work(self):
        self.reply.__enter__.return_value.read.return_value=json.dumps({'jobs':[{'host':'10.12.132.24','status':'running','operation':'install'}]}).encode()
        for name in ('launch_service','stop_service'):
            with self.assertRaises(HTTPException) as context:self.ns[name]('dw-installer')
            self.assertEqual(context.exception.status_code,409)
            self.assertIn('10.12.132.24',context.exception.detail)
        self.stop.assert_not_called()

    def test_idle_restart_and_explicit_force_are_allowed(self):
        self.assertEqual(self.ns['launch_service']('dw-installer')['launched'],'dw-installer')
        self.reply.__enter__.return_value.read.return_value=b'{"jobs":[{"status":"running"}]}'
        self.assertEqual(self.ns['launch_service']('dw-installer',force=True)['stopped'],1)
        self.assertEqual(self.stop.call_count,2)

    def test_unresponsive_or_invalid_status_does_not_kill_live_work(self):
        for error in (TimeoutError('timeout'),ValueError('invalid status')):
            self.urlopen.side_effect=error
            with self.assertRaises(HTTPException) as context:self.ns['launch_service']('dw-installer')
            self.assertEqual(context.exception.status_code,409)
        self.stop.assert_not_called()

    def test_guard_does_not_probe_other_services(self):
        self.ns['_protect_dw_operation']({'id':'db'})
        self.payload.assert_not_called();self.urlopen.assert_not_called()


if __name__=='__main__':unittest.main()
