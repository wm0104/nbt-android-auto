"""Pure decoding tests; no SSH, car connection, or change to audio levels."""
import unittest

from legacy_volume import LegacyVolume, decode_lines
from build_legacy_volume_probe import build_probe


def frame(function, data, source='100F', block='20', instance='00', op='C', size=None):
    payload = bytes.fromhex(data)
    size = len(payload) if size is None else size
    body = ''.join(' %02x' % value for value in payload)
    return f'1023.034 {source}->205B {block}/{instance} fkt={function} op={op} tx=0 var=2/0 tag=15 len={size}:{body}'


class LegacyVolumeTests(unittest.TestCase):
    def test_master_actual_recording(self):
        state = LegacyVolume()
        event = state.feed(frame('200', '0d'))
        self.assertEqual(event['state']['master_raw'], 13)
        self.assertTrue(event['changed'])
        self.assertIsNone(event['state']['maximum'])
        self.assertIsNone(event['state']['muted'])

    def test_full_generic_recording_is_not_c08(self):
        state = LegacyVolume()
        event = state.feed(frame('C30', '00 00 0d 0f 0f'))
        self.assertEqual(event['state']['generic_raw'], [13, 15, 15])
        self.assertIsNone(event['state']['maximum'])

    def test_index_is_one_based(self):
        state = LegacyVolume()
        state.feed(frame('C30', '00 00 0d 0f 0f'))
        state.feed(frame('C30', '02 00 11'))
        self.assertEqual(state.generic, [13, 17, 15])

    def test_partial_before_baseline_is_not_a_full_state(self):
        state = LegacyVolume()
        event = state.feed(frame('C30', '02 00 11'))
        self.assertEqual(event['kind'], 'generic_unbased')
        self.assertIsNone(state.generic)
        self.assertEqual(state.sequence, 0)

    def test_index_beyond_known_array_is_rejected(self):
        state = LegacyVolume()
        state.feed(frame('C30', '00 00 0d 0f 0f'))
        self.assertIsNone(state.feed(frame('C30', '04 00 11')))
        self.assertEqual(state.generic, [13, 15, 15])

    def test_duplicate_packet_is_not_a_volume_change(self):
        state = LegacyVolume()
        state.feed(frame('200', '0d'))
        event = state.feed(frame('200', '0d'))
        self.assertFalse(event['changed'])
        self.assertEqual(state.sequence, 1)

    def test_master_and_generic_changes_are_independent(self):
        state = LegacyVolume()
        state.feed(frame('200', '0d'))
        state.feed(frame('C30', '00 00 0d 0f 0f'))
        state.feed(frame('C30', '01 00 05'))
        self.assertEqual(state.master, 13)
        self.assertEqual(state.generic, [5, 15, 15])

    def test_bad_length_and_malformed_payload_are_rejected(self):
        state = LegacyVolume()
        for line in (frame('200', '0d', size=2), frame('200', ''),
                     frame('200', '00 0d'), frame('C30', '00'),
                     frame('C30', '02 11'), frame('C30', '00 00'),
                     frame('C30', '02 0d 0f'), frame('C30', '01 00 0d 0f'),
                     frame('200', '0d') + ' secret',
                     frame('200', '0d').replace(' 0d', ' zz')):
            with self.subTest(line=line):
                self.assertIsNone(state.feed(line))
        self.assertIsNone(state.master)

    def test_errors_transmits_and_unrelated_sources_are_ignored(self):
        state = LegacyVolume()
        for line in (frame('C08', '03', op='F'), frame('200', '0d', op='1'),
                     frame('200', '0d', source='100E'), frame('200', '0d', instance='01'),
                     '[MOST] TX 205B->100F 20/00 fkt=200 op=1 len=0'):
            self.assertIsNone(state.feed(line))
        self.assertEqual(state.sequence, 0)

    def test_c07_is_not_mute(self):
        state = LegacyVolume()
        self.assertIsNone(state.feed(frame('C07', '01')))
        self.assertIsNone(state.snapshot()['muted'])

    def test_mute_key_edges_do_not_claim_mute_status(self):
        state = LegacyVolume()
        for value in ('01', '01', '00', '01', '00'):
            state.feed(frame('C04', value, source='3002', block='15', instance='0C'))
        self.assertEqual(state.mute_key_presses, 2)
        self.assertIsNone(state.snapshot()['muted'])

    def test_past_snapshots_do_not_change_after_index_update(self):
        report = decode_lines([frame('C30', '00 00 0d 0f 0f'), frame('C30', '02 00 11')])
        self.assertEqual(report['events'][0]['state']['generic_raw'], [13, 15, 15])
        self.assertEqual(report['latest']['generic_raw'], [13, 17, 15])

    def test_recorded_dynamic_update_matches_master(self):
        state = LegacyVolume()
        state.feed(frame('C30', '00 00 0d 0f 0f'))
        event = state.feed(frame('C30', '01 00 0c'))
        self.assertTrue(event['changed'])
        self.assertEqual(event['raw'], 12)
        self.assertEqual(state.generic, [12, 15, 15])

    def test_byte_255_is_raw_data_not_a_calibrated_maximum(self):
        state = LegacyVolume()
        event = state.feed(frame('200', 'ff'))
        self.assertEqual(event['raw'], 255)
        self.assertIsNone(event['state']['maximum'])

    def test_unknown_release_cannot_become_an_observer(self):
        with self.assertRaises(ValueError):
            build_probe(b'unknown release')


if __name__ == '__main__':
    unittest.main()
