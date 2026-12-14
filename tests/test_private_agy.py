import json
import threading
import unittest
from unittest.mock import Mock, patch

from relay import agy
from relay.domain import Invalid
from tests import test_private_orders as base


class AgyTransportTests(unittest.TestCase):
    def test_catalog_parses_only_actual_entries(self):
        with patch.object(agy, '_spawn'), patch.object(agy, '_collect', return_value=(
            0, 'Fetching available models...\ngemini-low\tGemini (Low)\n'
               'gemini-pro-orchestrator\tOrchestrator\n--bad\tBad\n', '')):
            self.assertEqual(agy.models(), [{'model': 'agy:gemini-low',
                'label': 'agy 备用 · Gemini (Low)', 'transport': 'agy'}])

    def test_catalog_distinguishes_auth_failure(self):
        with patch.object(agy, '_spawn'), patch.object(agy, '_collect', return_value=(
            1, '', 'Please sign in to view available models.')):
            with self.assertRaisesRegex(Invalid, 'agy login'):
                agy.models()

    def test_strict_result_and_prompt_channel(self):
        ok = '{"event":"result","result":{"status":"SUCCESS","response":"OK"}}'
        self.assertEqual(agy._response(0, ok, ''), 'OK')
        for output in (ok + '\n' + ok, 'bad json', ok + '\n'
                       '{"event":"step_update","step_update":{"step_type":"tool"}}'):
            with self.assertRaises(Invalid):
                agy._response(0, output, '')
        proc = Mock()
        with patch.object(agy, '_spawn', return_value=proc) as spawn, patch.object(
            agy, '_collect', return_value=(0, json.dumps(dict(event='result', result=dict(
                    status='SUCCESS', structured_output=dict(answer='OK', artifacts=[])))), '')) as collect:
            self.assertEqual(agy.run('isolated', 'private draft', 'agy:gemini-low',
                                     threading.Event(), threading.Event()).answer, 'OK')
            args = spawn.call_args.args[0]
            self.assertIn('--sandbox', args)
            self.assertNotIn('private draft', str(args))
            self.assertIn('private draft', collect.call_args.args[-1])
            self.assertFalse(agy.SETTINGS['useG1Credits'])
            self.assertIn('mcp(*)', agy.SETTINGS['permissions']['deny'])


    def test_planning_and_artifact_without_file_access(self):
        result = dict(event='result', result=dict(status='SUCCESS', structured_output=dict(
            answer='Done', artifacts=[dict(name='change.patch', content='+ fixture')])) )
        planning = dict(event='step_update', step_update=dict(step_type='tool', tool_name='task_boundary',
            tool_info=dict(name='task_boundary', output='never relay this')))
        def serialize(*events):
            return '\n'.join(map(json.dumps, events))
        delivery = agy._response(0, serialize(planning, result), '', structured=True)
        self.assertEqual(delivery.artifacts[0]['name'], 'change.patch')
        self.assertIn('+ fixture', delivery.for_supervisor())
        self.assertNotIn('never relay this', delivery.for_supervisor())
        for tool in ('run_command', 'read_file', 'send_message', 'unknown_tool'):
            with self.assertRaises(Invalid):
                agy._response(0, serialize(dict(event='step_update', step_update=dict(
                    step_type='tool', tool_name=tool)), result), '', structured=True)
        for name in ('../lost.py', 'CON.py', 'payload.exe', 'folder/file.py', 'x..py'):
            with self.assertRaises(Invalid):
                agy._delivery(dict(answer='Done', artifacts=[dict(name=name, content='no')]))


class PrivateAgyTests(unittest.TestCase):
    setUp = base.PrivateOrders.setUp
    poll = base.PrivateOrders.poll
    send = base.PrivateOrders.send
    wait_answer = base.PrivateOrders.wait_answer

    def test_disabled_legacy_cli_never_discovers_or_dispatches(self):
        del self.desk._ag_catalog
        del self.desk._antigravity
        desktop = Mock()
        desktop.connect.side_effect = Invalid('desktop unavailable')
        self.desk.panel.antigravity_loop = desktop
        with patch.object(agy, 'models') as models, patch.object(agy, 'run') as run:
            with self.assertRaises(Invalid):
                self.desk.control(dict(operation='ag-catalog', transport='agy'))
            with self.assertRaises(Invalid):
                self.desk._check_ag('agy:gemini-low')
            with self.assertRaises(Invalid):
                self.desk._antigravity('unused', 'test', 'agy:gemini-low', threading.Event())
            models.assert_not_called()
            run.assert_not_called()
            desktop.connect.assert_not_called()
