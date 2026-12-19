import importlib.util
import os
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


def load_plugin():
    # The profile owns the libraries. Exercise only the plugin's side of each call.
    spec = importlib.util.spec_from_file_location('daily_plugin', Path(__file__).with_name('__init__.py'))
    plugin = importlib.util.module_from_spec(spec)
    cards = types.SimpleNamespace(NativeBoard=Mock(), plan=Mock(return_value={}), publish=Mock(return_value={}))
    daily = types.SimpleNamespace(PROFILE=Path('/fixture'), NativeMail=Mock(),
                                  secret_values=Mock(return_value=()), sanitize=Mock(side_effect=lambda data, _: data))
    with patch.dict(sys.modules, hal_daily_cards=cards, hal_daily_check=daily), patch.object(sys, 'path', sys.path.copy()):
        spec.loader.exec_module(plugin)
    return plugin


plugin = load_plugin()


class Tools(unittest.TestCase):
    def test_registration(self):
        registry = Mock()
        plugin.register(registry)
        self.assertEqual({call.kwargs['name'] for call in registry.register_tool.call_args_list},
                         {'kanban_hal_daily_plan', 'kanban_hal_daily_publish', 'hal_reply_rules', 'hal_reply_restart_at'})
        self.assertEqual(dict(call.args for call in registry.register_hook.call_args_list),
                         {'pre_gateway_dispatch': plugin.capture_reply, 'post_tool_call': plugin.log_ha_write})

    def test_plan_uses_owned_card_and_refuses_private_data(self):
        args = {'card_id': 'requested', 'choices': {'release': 'public'}}
        with (
            patch.object(plugin, '_context', return_value='owned'),
            patch.object(plugin, 'plan', return_value={}) as plan,
        ):
            self.assertEqual(json.loads(plugin.handle_plan(args)), {})
            plan.assert_called_once_with(plugin.NativeBoard.return_value, 'owned', args['choices'])
            self.assertIn('error', json.loads(plugin.handle_plan(dict(args, inventory=[]))))
            with patch.object(plugin, 'sanitize', return_value={}):
                self.assertIn('error', json.loads(plugin.handle_plan(args)))
            plan.assert_called_once()

    def test_unbound_worker_cannot_publish(self):
        with (
            patch.object(plugin, '_context', side_effect=ValueError),
            patch.object(plugin, 'NativeBoard') as board,
        ):
            self.assertIn('error', json.loads(plugin.handle_publish({'card_id': 'id', 'note': 'advice'})))
            board.assert_not_called()

    def test_publication_payloads(self):
        with (
            patch.object(plugin, '_context', return_value='owned') as context,
            patch.object(plugin, 'publish', return_value={}) as publish,
        ):
            for fields in ({}, {'note': '  '}, {'assessments': {}, 'note': None}, {'note': 42},
                           {'assessments': []}, {'note': 'ok', 'inventory': []}):
                self.assertIn('error', json.loads(plugin.handle_publish(dict(card_id='id', **fields))))
            context.assert_not_called()
            for drafts, note in ((None, 'note'), ({'pair': 'advice'}, None), ({'pair': 'advice'}, 'note')):
                self.assertEqual(json.loads(plugin.handle_publish(dict(card_id='id', assessments=drafts, note=note))), {})
                context.assert_called_with('id', publishing=True)
                publish.assert_called_with(plugin.NativeBoard.return_value, 'owned', drafts or {}, plugin.PROFILE,
                                           plugin.NativeMail.return_value, secrets=(), note=note)

    def test_sender_and_publication_failures_park_card(self):
        for dependency in ('NativeMail', 'publish'):
            with patch.object(plugin, '_context', return_value='owned'), patch.object(plugin, dependency, side_effect=ValueError), patch.object(plugin, '_park') as park:
                result = json.loads(plugin.handle_publish({'card_id': 'id', 'note': 'advice'}))
                self.assertEqual(result, {'success': False, 'scheduled': True})
                park.assert_called_once_with('owned')

    def test_reply_requires_authorised_sender_and_unused_message(self):
        sender = 'operator@example.org'
        source = types.SimpleNamespace(platform=types.SimpleNamespace(value='email'), user_id=sender, chat_id=sender)
        event = types.SimpleNamespace(source=source, message_id='m', reply_to_message_id='r', text='request')
        replies = Mock()
        with (
            patch.dict(sys.modules, hal_reply_actions=replies),
            patch.object(plugin, '_hal_profile', return_value=True),
            patch.object(plugin, '_operator_addresses', return_value={sender}),
        ):
            source.user_id = 'other@example.org'
            self.assertEqual(plugin.capture_reply(event)['action'], 'skip')
            source.user_id = sender
            replies.store.return_value = {'actions': {'a': {'message_id': 'm'}}}
            self.assertEqual(plugin.capture_reply(event)['action'], 'skip')
            replies.remember_reply.assert_not_called()
            replies.store.return_value = {}
            replies.reply_text.return_value = 'request'
            plugin.capture_reply(event)
            replies.remember_reply.assert_called_once_with(plugin.PROFILE, dict(message_id='m', reply_to='r', sender=sender, instruction='request'))


    def test_disposable_worker_can_plan_but_cannot_publish(self):
        modules = {
            'hermes_cli.profiles': types.SimpleNamespace(current_profile_name=lambda default: 'hal'),
            'tools.kanban_tools': types.SimpleNamespace(_is_dispatcher_owned_worker=lambda: True,
                                                      _worker_guard=lambda *args: 'owned',
                                                      _worker_run_id=lambda task: 7),
            'gateway.session_kanban': types.SimpleNamespace(_bound_claim_is_live=lambda context: True),
        }
        with patch.dict(sys.modules, modules), patch.dict(os.environ, HERMES_KANBAN_BOARD='disposable'):
            self.assertTrue(plugin.available())
            self.assertEqual(plugin._context('owned'), 'owned')
            with self.assertRaises(ValueError):
                plugin._context('owned', publishing=True)

    def test_session_identity_must_match_saved_reply(self):
        replies = Mock()
        sender = 'operator@example.org'
        session = dict(sender=sender, platform='email', message_id='m')
        replies.store.return_value = {'replies': {'m': {'sender': 'other@example.org'}}}
        with (
            patch.dict(sys.modules, hal_reply_actions=replies),
            patch.object(plugin, '_hal_profile', return_value=True),
            patch.object(plugin, '_operator_addresses', return_value={sender}),
            patch.object(plugin, '_session_values', return_value=session),
        ):
            self.assertFalse(plugin.reply_available())
            replies.store.return_value = {'replies': {'m': {'sender': sender}}}
            self.assertTrue(plugin.reply_available())
            session['platform'] = 'worker'
            self.assertFalse(plugin.reply_available())


def mcp_modules(store, predicate):
    return {
        'tools.mcp.models': types.SimpleNamespace(get_runtime_store=lambda: store[0]),
        'tools.mcp.policy': types.SimpleNamespace(_tool_is_read_only=predicate),
    }


class NativeMCPNames(unittest.TestCase):
    def test_reads_never_reach_action_log(self):
        actions = {
            'ha_manage_updates': ['list', 'get', None],
            'ha_manage_backup': ['list', 'view', 'diff'],
            'ha_manage_blueprints': ['list', 'get'],
            'ha_manage_pipeline': ['list', 'get'],
            'ha_manage_theme': ['list', 'get_engine_theme'],
            'ha_manage_radio': ['diagnostics', 'network_status', 'ping'],
            'list_resources': [None],
            'ha_get_state': [None],
        }
        names = {'mcp__HA_MCP__' + name: 'HA-MCP' for name in actions}
        modules = mcp_modules([types.SimpleNamespace(tool_server_names=names)], lambda server, name: name == 'ha_get_state')
        replies = Mock()
        modules['hal_reply_actions'] = replies
        with (
            patch.dict(sys.modules, modules),
            patch.object(plugin, '_hal_profile', return_value=True),
        ):
            for name, verbs in actions.items():
                for action in verbs:
                    with self.subTest(name=name, action=action):
                        args = {} if action is None else {'action': action}
                        plugin.log_ha_write('mcp__HA_MCP__' + name, args, {})
            replies.record_write.assert_not_called()
            self.assertEqual(plugin._mcp_write_name('mcp__HA_MCP__ha_manage_updates', {'action': 'install'}), 'ha_manage_updates')


class TargetMCPRuntime(unittest.TestCase):
    def test_registered_hook_checks_live_store_and_profile(self):
        name = 'mcp__HA_MCP__ha_set_value'
        store = [types.SimpleNamespace(tool_server_names={name: 'HA-MCP'})]
        modules = mcp_modules(store, lambda server, tool: False)
        replies = Mock()
        modules['hal_reply_actions'] = replies
        registry = Mock()
        plugin.register(registry)
        hook = dict(call.args for call in registry.register_hook.call_args_list)['post_tool_call']
        with (
            patch.dict(sys.modules, modules),
            patch.object(plugin, '_hal_profile') as hal,
            patch.object(plugin, '_reply_context', return_value={}),
        ):
            hal.return_value = False
            hook(name, {}, {}, 'other-profile')
            hal.return_value = True
            store[0] = types.SimpleNamespace(tool_server_names={name: 'other'})
            hook(name, {}, {}, 'other-server')
            replies.record_write.assert_not_called()
            store[0] = types.SimpleNamespace(tool_server_names={name: 'HA-MCP'})
            hook(name, {}, {}, 'write')
            replies.record_write.assert_called_once_with(plugin.PROFILE, 'write', 'ha_set_value', {}, {}, {})


if __name__ == '__main__':
    unittest.main()
