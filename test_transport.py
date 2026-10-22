import io
import json
import socket
import tempfile
import unittest
from datetime import date
from http.client import RemoteDisconnected
from pathlib import Path
from unittest.mock import Mock, call, patch

import clock
import launch
from phone import Phone
from helper import Frame, Text
from runner import run


class TransportTest(unittest.TestCase):
    def test_settings_home_scrolls_back_to_airplane_mode(self):
        phone = Mock()
        phone.nodes.side_effect = [
            [{'type': 'XCUIElementTypeNavigationBar', 'name': 'Settings'}, {'name': 'General'}],
            [{'name': 'com.apple.settings.airplaneMode'}],
        ]
        clock.root(phone)
        phone.touch.assert_called_once_with((.5, .3), (.5, .8))
        phone.click.assert_not_called()

    def test_settings_home_at_top_does_not_scroll_or_toggle(self):
        phone = Mock()
        phone.nodes.return_value = [{'name': 'com.apple.settings.airplaneMode'}]
        clock.root(phone)
        phone.touch.assert_not_called()
        phone.switch.assert_not_called()

    def test_settings_restarts_instead_of_resuming_the_last_page(self):
        phone = Mock()
        phone.nodes.return_value = [{'name': 'com.apple.settings.airplaneMode'}]
        clock.root(phone)
        self.assertEqual(phone.method_calls[:2], [call.request('POST', '/wda/apps/terminate', {'bundleId': 'com.apple.Preferences'}),
                                                  call.activate('com.apple.Preferences')])

    def test_recently_closed_port_is_not_a_running_bridge(self):
        with socket.socket() as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(('127.0.0.1', 0))
            port = server.getsockname()[1]
            server.listen()
            with socket.create_connection(('127.0.0.1', port)) as client:
                peer, _ = server.accept()
                peer.close()
                self.assertEqual(client.recv(1), b'')
        launch.check_port(port)

    def test_real_listener_is_still_rejected(self):
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen()
            with self.assertRaisesRegex(RuntimeError, 'already in use'):
                launch.check_port(server.getsockname()[1])

    def test_lost_tap_response_waits_without_replaying_input(self):
        phone = Phone.__new__(Phone)
        phone.session = 'test-session'
        responses = [io.BytesIO(json.dumps({'value': {'width': 430, 'height': 932}}).encode()),
                     RemoteDisconnected('USB response lost'), io.BytesIO(b'{"value":{"ready":true}}')]
        with patch('phone.urlopen', side_effect=responses) as request, patch('builtins.print'):
            self.assertFalse(phone.touch((.5, .7)))
        self.assertEqual([call.args[0].method for call in request.call_args_list], ['GET', 'POST', 'GET'])
        self.assertTrue(request.call_args_list[-1].args[0].full_url.endswith('/status'))

    def test_lost_switch_response_verifies_instead_of_failing(self):
        phone = Phone.__new__(Phone)
        phone.session = 'test-session'
        reply = lambda value: io.BytesIO(json.dumps({'value': value}).encode())
        size = {'width': 430, 'height': 932}
        responses = [reply({'ELEMENT': 'airplane'}), reply('0'), reply({'x': 0, 'y': 200, 'width': 430, 'height': 50}),
                     reply(size), RemoteDisconnected('USB response lost'), reply({'ready': True}), reply('1')]
        with patch('phone.urlopen', side_effect=responses) as request, patch('builtins.print'), patch('phone.time.sleep'):
            phone.switch('com.apple.settings.airplaneMode', True)
        self.assertEqual([call.args[0].method for call in request.call_args_list].count('POST'), 2)

    def test_failed_date_operations_are_marked_as_needing_recovery(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(clock, 'STATE', Path(folder) / 'clock.json'):
            for operation in (clock.restore, clock.set_date):
                clock.write_state({'dirty': False})
                with patch('clock.offline', side_effect=RemoteDisconnected('USB unavailable')):
                    with self.assertRaises(RemoteDisconnected):
                        operation(None)
                self.assertTrue(clock.read_state()['dirty'])

    def test_lost_discard_response_skips_followup_touch(self):
        def frame(*labels):
            return Frame(None, [Text(*label) for label in labels])
        gear = frame(('NEW GEAR FOUND!', .5, .1), ('Discard', .2, .65))
        before = frame(('CURRENT', .3, .4), ('MAP 5', .6, .4), ('Map Loot', .4, .5), ('10/40', .5, .6), ('PUP RAID', .5, .94))
        after = frame(('CURRENT', .3, .4), ('MAP 5', .6, .4), ('Map Loot', .4, .5), ('15/40', .5, .6), ('PUP RAID', .5, .94))
        phone = Mock()
        phone.frame.side_effect = [gear, before, frame(('CONTINUE', .25, .9)), after]
        phone.touch.side_effect = [False, True, True]
        with patch('runner.clock.offline'), patch('runner.time.sleep'), patch.object(Frame, 'save'), patch('builtins.print'):
            run(phone, 1)
        self.assertEqual(phone.touch.call_count, 3)
        self.assertNotIn(((.5, .975),), [call.args for call in phone.touch.call_args_list])

    def test_safe_requests_reconnect_but_input_requests_do_not_replay(self):
        for method, path in [('GET', '/screenshot'), ('POST', '/wda/apps/activate')]:
            phone = Phone.__new__(Phone)
            phone.session = 'test-session'
            with patch('phone.urlopen', side_effect=[RemoteDisconnected(), io.BytesIO(b'{"value":"reconnected"}')]) as request, patch('phone.time.sleep'), patch('builtins.print'):
                self.assertEqual(phone.request(method, path)['value'], 'reconnected')
                self.assertEqual(request.call_count, 2)
        with patch('phone.urlopen', side_effect=RemoteDisconnected()) as request:
            with self.assertRaises(RemoteDisconnected):
                phone.request('POST', '/wda/tap', {'x': 100, 'y': 100})
            self.assertEqual(request.call_count, 1)

    def test_dead_runner_fails_without_waiting_for_socket_retries(self):
        phone = Phone.__new__(Phone)
        phone.session = 'test-session'
        phone.check_connection = Mock(side_effect=RuntimeError('automation runner exited'))
        with patch('phone.urlopen') as request, patch('phone.time.sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'automation runner exited'):
                phone.request('GET', '/screenshot')
            request.assert_not_called()
            sleep.assert_not_called()

    def test_day_advance_reads_the_phone_instead_of_the_saved_date(self):
        phone = Mock()
        phone.frame.side_effect = [Frame(None, [Text('Oct 24, 2026', .5, .5)]), Frame(None, [Text('Oct 25, 2026', .5, .5)])]
        phone.value.return_value = 'October 2026'
        phone.nodes.return_value = []
        with tempfile.TemporaryDirectory() as folder, patch.object(clock, 'STATE', Path(folder) / 'clock.json'), patch('clock.offline'), patch('clock.date_page'), patch('builtins.print'):
            clock.write_state({'dirty': True, 'current_date': '2026-10-21'})
            self.assertEqual(clock.set_date(phone), date(2026, 10, 25))
        phone.click.assert_any_call('Sunday, October 25')

    def test_restore_does_not_toggle_a_clock_already_on_the_real_date(self):
        phone = Mock()
        phone.frame.return_value = Frame(None, [Text(date.today().strftime('%b %d, %Y'), .5, .5)])
        with tempfile.TemporaryDirectory() as folder, patch.object(clock, 'STATE', Path(folder) / 'clock.json'), patch('clock.offline'), patch('clock.date_page'), patch('clock.root'):
            clock.restore(phone)
            self.assertFalse(clock.read_state()['dirty'])
        phone.switch.assert_called_once_with('com.apple.settings.airplaneMode', False)

    def test_stop_reports_unfinished_clock_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '.usb').mkdir()
            with patch.object(launch, 'ROOT', root), patch.object(clock, 'STATE', root / '.usb/clock.json'), patch('launch.os.chdir'), patch('sys.argv', ['kings-helper', 'stop']):
                clock.write_state({'dirty': True})
                with self.assertRaisesRegex(RuntimeError, 'clock still needs recovery'):
                    launch.main()


if __name__ == '__main__':
    unittest.main()
