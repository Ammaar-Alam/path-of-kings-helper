import io
import json
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import clock
import launch


class LaunchTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / '.usb/build/Build/Products/Debug-iphoneos/WebDriverAgentRunner-Runner.app').mkdir(parents=True)
        (root / '.usb/config.json').write_text(json.dumps({'udid': 'test-device', 'team': 'test-team'}))
        self.children = [Mock(pid=101), Mock(pid=102)]
        for child in self.children:
            child.poll.return_value = None
        replacements = [
            patch.object(launch, 'ROOT', root), patch.object(clock, 'STATE', root / '.usb/clock.json'),
            patch('launch.os.chdir'), patch('sys.argv', ['kings-helper']), patch('launch.check_port'),
            patch('launch.subprocess.Popen', side_effect=self.children),
            patch('launch.urlopen', return_value=io.BytesIO(b'{"value":{"ready":true}}')),
            patch('launch.Phone'), patch('builtins.print'),
        ]
        for replacement in replacements:
            replacement.start()
            self.addCleanup(replacement.stop)
        for name, target in [('run', 'launch.run'), ('restore', 'clock.restore'), ('signals', 'launch.signal.signal'), ('kill', 'launch.os.killpg')]:
            replacement = patch(target)
            setattr(self, name, replacement.start())
            self.addCleanup(replacement.stop)
        clock.write_state({'dirty': True})

    def test_manual_start_trusts_the_phone_clock(self):
        launch.main()
        self.run.assert_called_once()
        self.restore.assert_not_called()

    def test_date_changed_during_the_run_is_restored(self):
        events = []
        def advance(*args):
            events.append('run')
            clock.write_state({'dirty': True})
        self.run.side_effect = advance
        self.restore.side_effect = lambda *args: events.append('restore')
        launch.main()
        self.assertEqual(events, ['run', 'restore'])

    def test_runner_failure_does_not_attempt_another_clock_operation(self):
        def exit_runner(*args):
            self.children[0].poll.return_value = 65
            raise RuntimeError('runner exited')
        self.run.side_effect = exit_runner
        with self.assertRaisesRegex(RuntimeError, 'runner exited'):
            launch.main()
        self.restore.assert_not_called()
        self.assertEqual(self.kill.call_count, 1)

    def test_game_failure_restores_the_date_while_the_runner_is_alive(self):
        def fail_after_date_change(*args):
            clock.write_state({'dirty': True})
            raise RuntimeError('Cannot navigate to the Settings root')
        self.run.side_effect = fail_after_date_change
        with self.assertRaisesRegex(RuntimeError, 'Settings root'):
            launch.main()
        self.restore.assert_called_once()

    def test_interrupting_inspection_never_changes_the_clock(self):
        launch.Phone.return_value.frame.side_effect = KeyboardInterrupt
        with patch('sys.argv', ['kings-helper', 'inspect']):
            launch.main()
        self.restore.assert_not_called()

    def test_runtime_runner_exit_reports_the_latest_failure(self):
        def lose_runner(*args):
            self.children[0].poll.return_value = 65
            (launch.ROOT / '.usb/runner.log').write_text('Developer App Certificate is not trusted\nTesting failed:\nThe connection was invalidated.')
            launch.Phone.call_args.args[0]()
        self.run.side_effect = lose_runner
        with self.assertRaisesRegex(RuntimeError, 'Xcode lost its connection'):
            launch.main()
        self.restore.assert_not_called()

    def test_second_ctrl_c_interrupts_cleanup_and_stops_transport(self):
        def interrupt_after_date_change(*args):
            clock.write_state({'dirty': True})
            raise KeyboardInterrupt
        self.run.side_effect = interrupt_after_date_change
        def interrupt_cleanup(*args):
            self.assertNotIn((signal.SIGINT, signal.SIG_IGN), [call.args for call in self.signals.call_args_list])
            raise KeyboardInterrupt
        self.restore.side_effect = interrupt_cleanup
        with self.assertRaises(SystemExit) as stopped:
            launch.main()
        self.assertEqual(stopped.exception.code, 130)
        self.assertEqual(self.kill.call_count, 2)
        self.assertTrue(clock.read_state()['dirty'])


if __name__ == '__main__':
    unittest.main()
