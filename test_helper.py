import unittest
import fcntl
import itertools
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

import clock
import launch
from helper import Frame, Text
from phone import Phone
from runner import decide, run


def frame(*labels):
    return Frame(None, [Text(value, x, y) for value, x, y in labels])


class HelperTest(unittest.TestCase):
    def test_observed_raid_flow_and_animation(self):
        self.assertEqual(decide(frame(('PICK YOUR TEAM POWERUP', .5, .4), ('Health', .25, .7), ('Damage', .75, .7), ('SWIPE to decide', .5, .92))).kind, 'left')
        self.assertEqual(decide(frame(('SPARE or KILL?', .5, .2), ('Spare', .25, .7))).kind, 'spare')
        self.assertEqual(decide(frame(('TROPHY', .2, .4), ('CONTINUE', .25, .9))).kind, 'continue')
        self.assertEqual(decide(frame(('Fire League', .25, .1), ('Ends in: 23h 21m', .7, .1))).kind, 'wait')
        ready = [('CURRENT', .3, .4), ('MAP 4', .6, .4), ('Map Loot', .4, .5), ('10/30', .5, .6), ('PUP RAID', .5, .94), ('Complete Map 14', .8, .98)]
        self.assertEqual(decide(frame(*ready)).kind, 'raid')
        self.assertEqual(decide(frame(*ready, ('Refresh in 02h 10m', .5, .8))).kind, 'reset')
        self.assertEqual(decide(frame(('Raiding', .5, .1), ('10/30', .5, .6))).kind, 'wait')

    def test_powerup_does_not_depend_on_stat_name_recognition(self):
        title = ('PICK YOUR TEAM POWERUP', .5, .43)
        self.assertEqual(decide(frame(title)).kind, 'wait')
        ready = frame(title, ('SWIPE to decide', .5, .92))
        self.assertEqual(decide(ready).kind, 'left')
        ready.words.append(Text('$2.99', .75, .8))
        self.assertEqual(decide(ready).kind, 'stop')

    def test_three_option_events_use_layout_instead_of_wording(self):
        for labels in [('Steal', 'Smack', 'Scare'), ('Talk', 'Pay', 'Run')]:
            event = frame(('Tap to select', .5, .94), *[(label, x, .707) for label, x in zip(labels, (.24, .5, .76))])
            self.assertEqual(decide(event).point, (.24, .707))
            event.words.append(Text('$1.99', .24, .76))
            self.assertEqual(decide(event).kind, 'stop')
        self.assertEqual(decide(frame(('Tap to select', .5, .94), ('Steal', .24, .707))).kind, 'wait')
        self.assertEqual(decide(frame(('Steal', .24, .707), ('Smack', .5, .707), ('Scare', .76, .707))).kind, 'wait')

    def test_event_reward_collect_skips_take_all_ad(self):
        for reward in [[('YOUR', .24, .74), ('REWARD', .24, .76)], [('YOUR REWARD', .24, .75)]]:
            event = frame(('LOST EXPLORER', .5, .12), *reward, ('TAKE ALL', .34, .842), ('COLLECT', .728, .842))
            self.assertEqual(decide(event).point, (.728, .842))
            event.words.append(Text('$1.99', .728, .87))
            self.assertEqual(decide(event).kind, 'stop')
        self.assertEqual(decide(frame(('COLLECT', .728, .842))).kind, 'wait')

    def test_paid_choice_never_becomes_a_right_swipe(self):
        paid = [('NEW GEAR FOUND!', .5, .1), ('Discard', .2, .65), ('Equip', .8, .65), ('$1.99', .8, .7)]
        self.assertEqual(decide(frame(*paid)).kind, 'discard')
        self.assertEqual(decide(frame(*paid, ('Apple Pay', .5, .3))).kind, 'stop')
        self.assertEqual(decide(frame(*paid, ('$1.99', .2, .7))).kind, 'stop')
        self.assertEqual(decide(frame(('SWIPE to decide', .5, .9), ('$14.99', .8, .7))).kind, 'stop')
        self.assertEqual(decide(frame(('SWIPE to decide', .5, .9))).kind, 'stop')
        self.assertEqual(decide(frame(('PICK YOUR TEAM POWERUP', .5, .4), ('Health', .25, .7), ('Damage', .75, .7), ('$2.99', .75, .8))).kind, 'stop')

    def test_hero_summon_cancels_without_selecting_a_purchase(self):
        offer = [('HERO SUMMON', .495, .157), ('$4.99', .278, .754), ('$9.99', .7, .752), ('CANCEL', .497, .926)]
        self.assertEqual(decide(frame(*offer)).point, (.497, .926))
        self.assertEqual(decide(frame(*offer, ('Apple Pay', .5, .3))).kind, 'stop')
        self.assertEqual(decide(frame(('CANCEL', .5, .926), ('$4.99', .3, .75))).kind, 'stop')
        self.assertEqual(decide(frame(*offer[:-1])).kind, 'wait')

    def test_gold_blessing_skips_before_background_navigation(self):
        navigation = [('SHOP', .28, .977), ('TAVERN', .096, .979), ('BOSSES', .72, .98)]
        popup = [('GOLD BLESSING', .495, .157), ('SKIP', .281, .776), ('COLLECT', .715, .775), ('SWIPE to decide', .5, .922)]
        self.assertEqual(decide(frame(*navigation, *popup)).kind, 'left')
        self.assertEqual(decide(frame(*navigation, popup[0])).kind, 'wait')
        self.assertEqual(decide(frame(*navigation, popup[-1])).kind, 'stop')

    def test_usb_drag_preserves_horizontal_coordinates(self):
        phone = Phone.__new__(Phone)
        calls = []
        def request(method, path, data=None):
            calls.append((method, path, data))
            return {'value': {'width': 430, 'height': 932}}
        phone.request = request
        phone.touch((.5, .65), (.14, .65))
        data = calls[-1][2]
        self.assertEqual(data['fromY'], data['toY'])
        self.assertLess(data['toX'], data['fromX'])
        self.assertEqual(data['fromX'], 215)
        with self.assertRaises(ValueError):
            phone.touch((1.1, .5))

    def test_progress_is_verified_after_league_animation(self):
        before = frame(('CURRENT', .3, .4), ('MAP 4', .6, .4), ('Map Loot', .4, .5), ('10/30', .5, .6), ('PUP RAID', .5, .94))
        after = frame(('CURRENT', .3, .4), ('MAP 4', .6, .4), ('Map Loot', .4, .5), ('15/30', .5, .6), ('PUP RAID', .5, .94))
        reward = frame(('TROPHY', .2, .4), ('CONTINUE', .25, .9))
        phone = Mock()
        views = iter([before, reward, frame(('Fire League', .5, .1)), after])
        phone.frame.side_effect = lambda: next(views, after)
        with patch('runner.clock.offline') as offline, patch('runner.time.sleep'), patch.object(Frame, 'save') as save, patch('builtins.print'):
            run(phone, 1)
        offline.assert_not_called()
        self.assertEqual(phone.touch.call_count, 2)
        save.assert_any_call('verified-progress')

    def test_reset_waits_for_reward_animation_and_preserves_progress(self):
        def map_frame(points, cooldown=False):
            labels = [('CURRENT', .316, .428), ('MAP 7', .582, .419), ('Map Loot', .458, .501), (f'{points}/50', .582, .601), ('PUP RAID', .5, .93)]
            if cooldown:
                labels.append(('Refresh in 04h 59m', .38, .789))
            return frame(*labels)
        obscured = frame(('MAP 8', .582, .076), ('DAP 1', .577, .416), ('CURRENT', .316, .428), ('Map Loot', .458, .158), ('-/50', .583, .601), ('Refresh in 04h 59m', .38, .789), ('PUP RAID', .5, .93))
        self.assertEqual(decide(obscured).kind, 'wait')
        reward = frame(('CONTINUE', .27, .868))
        phone = Mock()
        views = iter([map_frame(0), reward, obscured, map_frame(5, True), map_frame(5), reward, map_frame(10)])
        phone.frame.side_effect = lambda: next(views, map_frame(10))
        with patch('runner.clock.set_date') as reset, patch('runner.time.sleep'), patch('runner.time.monotonic', side_effect=itertools.count()), patch.object(Frame, 'save'), patch('builtins.print'):
            run(phone, 2)
        reset.assert_called_once_with(phone)
        self.assertEqual(phone.touch.call_count, 4)

    def test_unchanged_map_does_not_count_as_reward(self):
        before = frame(('CURRENT', .3, .4), ('MAP 4', .6, .4), ('Map Loot', .4, .5), ('10/30', .5, .6), ('PUP RAID', .5, .94))
        reward = frame(('TROPHY', .2, .4), ('CONTINUE', .25, .9))
        phone = Mock()
        views = iter([before, reward])
        phone.frame.side_effect = lambda: next(views, before)
        with patch('runner.clock.offline'), patch('runner.time.sleep'), patch('runner.time.monotonic', side_effect=itertools.count()), patch.object(Frame, 'save'), patch('builtins.print'):
            with self.assertRaisesRegex(RuntimeError, 'did not advance'):
                run(phone, 1)
        self.assertEqual(phone.touch.call_count, 2)

    def test_initial_invite_gets_map_baseline_before_raiding(self):
        invite = frame(('A rival player stole their castle.', .5, .2), ('Run', .25, .7))
        before = frame(('CURRENT', .3, .4), ('MAP 5', .6, .4), ('Map Loot', .4, .5), ('0/40', .5, .6), ('PUP RAID', .5, .94))
        after = frame(('CURRENT', .3, .4), ('MAP 5', .6, .4), ('Map Loot', .4, .5), ('5/40', .5, .6), ('PUP RAID', .5, .94))
        phone = Mock()
        views = iter([invite, before, frame(('TROPHY', .2, .4), ('CONTINUE', .25, .9)), after])
        phone.frame.side_effect = lambda: next(views, after)
        with patch('runner.clock.offline'), patch('runner.time.sleep'), patch.object(Frame, 'save'), patch('builtins.print'):
            run(phone, 1)
        self.assertEqual(phone.touch.call_args_list[0].args, ((.5, .65), (.14, .65)))
        self.assertEqual(phone.touch.call_count, 3)

    def test_ignored_actions_are_bounded(self):
        phone = Mock()
        phone.frame.return_value = frame(('CURRENT', .3, .4), ('MAP 4', .6, .4), ('Map Loot', .4, .5), ('10/30', .5, .6), ('PUP RAID', .5, .94))
        with patch('runner.clock.offline'), patch('runner.time.sleep'), patch.object(Frame, 'save'), patch('builtins.print'):
            with self.assertRaisesRegex(RuntimeError, 'did not change'):
                run(phone, None)
        self.assertEqual(phone.touch.call_count, 5)

    def test_interrupted_journal_requires_recovery(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(clock, 'STATE', Path(folder) / 'clock.json'):
            clock.write_state({'dirty': True})
            self.assertTrue(clock.read_state()['dirty'])
            clock.STATE.write_text('{')
            self.assertTrue(clock.read_state()['dirty'])
            clock.write_state({'dirty': False})
            self.assertFalse(clock.read_state()['dirty'])

    def test_second_launch_fails_before_starting_transport(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '.usb').mkdir()
            with (root / '.usb/run.lock').open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch.object(launch, 'ROOT', root), patch('launch.os.chdir'), patch('sys.argv', ['kings-helper', 'inspect']), patch('launch.subprocess.Popen') as spawn, patch('sys.stderr'):
                    with self.assertRaises(SystemExit):
                        launch.main()
                    spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
