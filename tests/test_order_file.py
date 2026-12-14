import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from relay import antigravity_catalog, desktop_queue
from relay.order_media import NativeGrant
from relay.domain import Invalid


class FileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.file = self.root/'answer.txt'
        self.file.write_bytes(b'initial')

    def test_paths_and_changed_file(self):
        for name in ['../answer.txt',str(self.root.parent/'outside.txt'),r'..\answer.txt','.git/config.txt',
                     'answer.txt:ads.txt','missing.txt', 'a.key','NUL.txt']:
            with self.subTest(name=name), self.assertRaises(Invalid):
                NativeGrant(self.root,name,'inspect')
        grant=NativeGrant(self.root,str(self.file),'inspect')
        self.assertEqual(grant.name,'answer.txt')

    def test_suggestions_are_text_only(self):
        from relay.order_file import file_suggestions, redact_workspace
        task='请修改 "'+str(self.root/'folder/file name.txt')+'" 和 src/main.py，参考 tools\\out\\sample.png'
        self.assertNotIn(str(self.root),redact_workspace(task,str(self.root)))
        self.assertEqual(file_suggestions(task,str(self.root)),
                         dict(files=['folder/file name.txt','src/main.py','tools/out/sample.png'],hasImages=True))

    def test_hardlink(self):
        os.link(self.file,self.root/'other.txt')
        with self.assertRaises(Invalid):
            NativeGrant(self.root,'answer.txt','export')


class CatalogTests(unittest.TestCase):
    def test_exact_account_variants_only(self):
        group = dict(displayName='Gemini 4 Neon', supportedThinkingLevels=[
            dict(thinkingSuffix=k,thinkingDisplayName=k.title()) for k in ('low','medium','high')])
        rows=[dict(modelId='neon-low'),dict(modelId='neon-medium',enabled=False),
              dict(modelId='neon-high',allowedTiers=['TEAMS_TIER_OTHER']),dict(modelId='orchestrator-low')]
        status=dict(userStatus=dict(userTier=dict(id='g1-pro-tier'),cascadeModelConfigData=dict(
            groupedModels={'neon':group,'orchestrator':group},clientModelConfigs=rows)))
        selected=antigravity_catalog.choices_from_status(status)
        self.assertEqual([m['nativeLabel'] for m in selected],['Gemini 4 Neon Low'])
        rows.append(dict(modelId='neon-low'))
        with self.assertRaises(Invalid):
            antigravity_catalog.choices_from_status(status)

    def test_refresh_never_dispatches(self):
        with patch.object(desktop_queue,'enabled',return_value=True), \
             patch.object(desktop_queue,'foreground_enabled',return_value=True), \
             patch.dict(os.environ,STAGE_RELAY_DESKTOP_USE_APP_CATALOG='1'), \
             patch.object(antigravity_catalog,'read_catalog',return_value=[]) as read, \
             patch.object(desktop_queue,'_dispatch_background') as send:
            self.assertEqual(desktop_queue.exact_choices(),[])
            read.assert_called_once()
            send.assert_not_called()
