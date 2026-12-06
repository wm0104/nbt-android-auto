"""Decode the verified legacy AudioMaster status without guessing its scale."""
import re

FRAME = re.compile(
    r'^(?P<time>\d+\.\d{3}) (?P<src>[0-9A-F]{4})->[0-9A-F]{4} '
    r'(?P<block>[0-9A-F]{2})/(?P<instance>[0-9A-F]{2}) '
    r'fkt=(?P<function>[0-9A-F]{3}) op=(?P<op>[0-9A-F]) '
    r'tx=\d+ var=\d+/\d+ tag=\d+ len=(?P<size>\d+):'
    r'(?P<data>(?: [0-9a-f]{2})*)$'
)


class LegacyVolume:
    def __init__(self):
        self.master = None
        self.generic = None
        self.sequence = 0
        self.mute_key_down = None
        self.mute_key_presses = 0

    def snapshot(self):
        return {
            'sequence': self.sequence,
            'master_raw': self.master,
            'generic_raw': None if self.generic is None else list(self.generic),
            'mute_key_presses': self.mute_key_presses,
            # C07 is ChildEarProtection. A key edge is not a mute status.
            'muted': None,
            'maximum': None,
        }

    def feed(self, line):
        frame = FRAME.fullmatch(line.rstrip('\r\n'))
        if frame is None or frame['op'] != 'C':
            return None
        data = bytes.fromhex(frame['data'])
        if len(data) != int(frame['size']):
            return None
        route = (frame['src'], frame['block'], frame['instance'], frame['function'])
        changed = False
        if route == ('100F', '20', '00', '200') and len(data) == 1:
            changed = self.master != data[0]
            self.master = data[0]
            event = {'kind': 'master', 'raw': data[0]}
        elif route == ('100F', '20', '00', 'C30') and len(data) >= 3:
            # HmiMain3D 0x81cda7e reads an index and a reserved byte;
            # 0x8206d0a then reads the values. Both bytes precede data.
            if data[1] != 0:
                return None
            index = data[0]
            if index == 0:
                values = list(data[2:])
                changed = self.generic != values
                self.generic = values
                event = {'kind': 'generic_full', 'raw': list(values)}
            elif len(data) == 3:
                # A one-based update cannot establish an unknown full array.
                if self.generic is None:
                    return {'kind': 'generic_unbased', 'index': index,
                            'raw': data[2], 'changed': False, 'time': frame['time']}
                if index > len(self.generic):
                    return None
                changed = self.generic[index - 1] != data[2]
                self.generic[index - 1] = data[2]
                event = {'kind': 'generic_index', 'index': index, 'raw': data[2]}
            else:
                return None
        elif route == ('3002', '15', '0C', 'C04') and data in (b'\x00', b'\x01'):
            down = bool(data[0])
            changed = self.mute_key_down != down
            if down and self.mute_key_down is not True:
                self.mute_key_presses += 1
            self.mute_key_down = down
            event = {'kind': 'mute_key', 'down': down}
        else:
            return None
        if changed:
            self.sequence += 1
        return dict(event, time=frame['time'], changed=changed, state=self.snapshot())


def decode_lines(lines):
    state = LegacyVolume()
    events = []
    for line in lines:
        event = state.feed(line)
        if event is not None:
            events.append(event)
    return {'events': events, 'latest': state.snapshot()}
