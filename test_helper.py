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
from panel import estimate, parse, size
from runner import Action, decide, decide_ranked, opponent, progress, run


def frame(*labels):
    return Frame(None, [Text(value, x, y) for value, x, y in labels])


class HelperTest(unittest.TestCase):
    def test_observed_raid_flow_and_animation(self):
        self.assertEqual(decide(frame(('PICK YOUR TEAM POWERUP', .5, .4), ('Health', .25, .7), ('Damage', .75, .7), ('SWIPE to decide', .5, .92))).kind, 'right')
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

    def test_map_numbers_read_as_cyrillic_letters(self):
        screen = frame(('МАP 4', .58, .08), ('Map Loot', .46, .16), ('МАР З', .58, .42), ('CURRENT', .32, .43), ('Map Loot', .46, .5),
                       ('0/30', .58, .6), ('PUP RAID', .5, .93), ('PRESTIGE', .85, .95))
        self.assertEqual(progress(screen), (3, 0, 30))
        self.assertEqual(decide(screen).kind, 'raid')
        self.assertEqual(progress(frame(('CURRENT', .3, .4), ('MAP 1O', .6, .4), ('5/30', .5, .6))), (10, 5, 30))

    def test_invite_survives_merged_words(self):
        invite = frame(('PUP RAID', .5, .16), ('A rival player stole theircastle!?', .51, .24), ('Run', .24, .71), ('PUP RAID', .71, .71),
                       ('SWIPE to decide', .5, .92))
        self.assertEqual(decide(invite).kind, 'invite')
        self.assertEqual(decide(frame(('PICK YOURTEAM POWERUP', .5, .43), ('SWIPEto decide', .5, .92))).kind, 'left')

    def test_completed_map_14_prestiges(self):
        done = [('PRESTIGE', .5, .12), ('TAP TO SEE MORE', .5, .16), ('МАP 14', .58, .39), ('CURRENT', .31, .4), ('Map Loot', .46, .47),
                ('0/100', .58, .57), ('COMPLETE!', .58, .73), ('PUP RAID', .5, .93), ('PRESTIGE', .85, .95), ('Available', .84, .97)]
        self.assertEqual(decide(frame(*done)), Action('prestige', (.85, .95)))
        self.assertEqual(decide(frame(*done[:-1], ('Complete Map 14', .84, .97))).kind, 'raid')
        self.assertEqual(decide(frame(('PRESTIGE', .5, .12), ('PRESTIGE', .5, .85))), Action('prestige', (.5, .85)))

    def test_paid_offers_are_cancelled(self):
        nav = [('SHOP', .28, .98), ('TAVERN', .1, .98), ('PUP RAID', .5, .98), ('BOSSES', .72, .98), ('RANK', .91, .98)]
        contracts = frame(('CLAN CONTRACTS', .5, .16), ('750', .28, .71), ('2K', .72, .71), ('Lel 1356$4.993', .23, .75),
                          ('LO$9.99', .7, .75), ('CANCEL', .5, .92), *nav)
        self.assertEqual(decide(contracts), Action('tap', (.5, .92)))
        self.assertEqual(decide_ranked(contracts), Action('tap', (.5, .92)))

    def test_powerup_swipes_toward_the_better_stat(self):
        def powerup(left, right):
            return decide(frame(('PICK YOUR TEAM POWERUP', .5, .43), (left, .26, .73), (right, .73, .73), ('SWIPE to decide', .5, .92))).kind
        self.assertEqual(powerup('Toughness', 'Armor'), 'right')
        self.assertEqual(powerup('Lifesteal', 'Dodge'), 'right')
        self.assertEqual(powerup('Crit', 'Toughness'), 'left')
        self.assertEqual(powerup('Health', 'Damage'), 'right')
        self.assertEqual(powerup('Damage', 'Health'), 'left')
        self.assertEqual(powerup('Combo', 'Dodge'), 'left')
        self.assertEqual(powerup('Dama', 'Armor'), 'right')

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
        self.assertEqual(decide(frame(('CANCEL', .5, .926), ('$4.99', .3, .75))).kind, 'tap')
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
        invite = frame(('A rival player stole their castle.', .5, .2), ('Run', .25, .7), ('SWIPE to decide', .5, .92))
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

    def test_special_encounter_runs_even_when_run_misreads(self):
        title = ('SPECIAL ENCOUNTER!', .5, .16)
        nav = [('SHOP', .28, .98), ('TAVERN', .1, .98), ('PUP RAID', .5, .98), ('BOSSES', .72, .98)]
        self.assertEqual(decide(frame(title, *nav)).kind, 'wait')
        prompt = [title, ('Fight', .75, .71), ('Run 3)', .31, .71), ('МУТНІС', .75, .81), ('SWIPE to decide', .5, .92)]
        self.assertEqual(decide(frame(*prompt)).kind, 'left')
        self.assertEqual(decide_ranked(frame(*prompt)).kind, 'left')


class RankedTest(unittest.TestCase):
    def test_recorded_climb_screens(self):
        nav = [('SHOP', .28, .98), ('TAVERN', .1, .98), ('PUP RAID', .5, .98), ('BOSSES', .72, .98), ('RANK', .91, .98)]
        self.assertEqual(decide_ranked(frame(*nav)), Action('tap', (.91, .98)))
        raid_map = [('CURRENT', .32, .39), ('MAP 14', .58, .39), ('Map Loot', .46, .47), ('45/100', .58, .57), ('PUP RAID', .5, .93), ('PRESTIGE', .85, .95)]
        self.assertEqual(decide_ranked(frame(*raid_map)), Action('tap', (.11, .925)))
        ladder = [('100/100', .81, .07), ('CLIMB THE RANKS', .5, .71), ('30', .45, .81), *nav]
        self.assertEqual(decide_ranked(frame(*ladder)), Action('climb', (.45, .81)))
        self.assertEqual(decide_ranked(frame(('20/100', .81, .07), *ladder[1:])).kind, 'reset')
        self.assertEqual(decide_ranked(frame(('RANKED CLIMB', .5, .27), *ladder)).kind, 'wait')
        self.assertEqual(decide_ranked(frame(('PICK FROM YOUR COLLECTION', .51, .24), ('0/3', .5, .8))).kind, 'pick')
        self.assertEqual(decide_ranked(frame(('PICK FROM YOUR COLLECTION', .51, .24), ('HERO PLACED', .5, .39))).kind, 'wait')
        self.assertEqual(decide_ranked(frame(('VICTORY', .5, .19), ('CONTINUE', .5, .87))).kind, 'continue')
        self.assertEqual(decide_ranked(frame(('NEW GEAR FOUND!', .5, .07), ('Discard', .13, .67), ('Equip', .86, .65))).kind, 'discard')

    def test_ladder_misread_as_a_price_does_not_stop(self):
        self.assertEqual(decide_ranked(frame(('CONTINUING CLIMB', .5, .19), ('$7.80', .44, .62))).kind, 'wait')
        self.assertEqual(decide_ranked(frame(('Confirm Purchase', .5, .5), ('CONTINUING CLIMB', .5, .19))).kind, 'stop')

    def test_opponent_rank_is_read_from_the_team_screen_only(self):
        self.assertEqual(opponent(frame(('·93', .5, .13), ('Your Team', .5, .71))), 93)
        self.assertEqual(opponent(frame(('#1', .5, .13), ('Your Team', .5, .71))), 1)
        self.assertIsNone(opponent(frame(('#91', .56, .12), ('CLIMB THE RANKS', .5, .71))))

    def test_panel_follows_helper_output(self):
        state = {'log': [], 'sizes': {}}
        for line in ['01:00:00 opponent #88 | 6 wins', '01:00:01 pick | 6 wins', 'Picking 210.97M of 210.97M, 8.79M, 7.94M',
                     '01:00:09 beat #88 | 7 wins', 'Verified map 14: 35/100', 'Stopping: Cannot navigate to the Settings root']:
            parse(state, line)
        self.assertEqual((state['rival'], state['wins'], state['step'], state['pick']), (88, 7, 'pick', '210.97M'))
        self.assertEqual((state['map'], state['error'], len(state['log'])), ([14, '35/100'], 'Cannot navigate to the Settings root', 6))
        self.assertEqual(state['sizes'], {'14': 100})

    def test_prestige_estimate_counts_the_rest_of_every_map(self):
        state = {'map': [13, '20/40'], 'rewards': 4, 'sizes': {'13': 40}}
        # 4 chests in an hour is 20 points an hour, 20 left on map 13 plus 100 on map 14
        self.assertEqual(estimate(state, 3600), 6 * 3600)
        self.assertEqual(size(9, {5: 40, 14: 100}), 40 + 60 * 4 / 9)
        self.assertIsNone(estimate({'map': None, 'rewards': 0, 'sizes': {}}, 60))


if __name__ == '__main__':
    unittest.main()
