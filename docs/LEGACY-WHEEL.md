# Legacy MOST 4.2 steering controls

This car uses the `legacy-b8` audio profile. Its main source remains EA while
B8 owns the audible phone stream. `NBT_WHEEL_AUX_ONLY=0` is therefore enabled
only when `wheel-controls` contains `prev-first`.

The wheel's left/right arrows send a roller turn followed by a short push.
The legacy layout puts previous above the current title and next below it:
left selects previous, right selects next. A skip expires the list in the
existing main loop, so alternating arrows cannot act on the middle pause row.
Turning the physical roller still selects a row; pressing executes it.

`NBT_WHEEL_LAYOUT=prev-first` enables the matching C++ implementation when
building from source. The public package has no licensed QNX build environment
here, so `scripts/patch_legacy_wheel.py` provides an alternative for the exact
published `v2026.12.04.13-fbab094a` nbt_knob only. It checks the entire input
SHA-256, each replaced instruction and the entire output SHA-256. It changes
73 bytes without changing ELF size, segments, addresses, imports or resources.
The other native programs are unchanged. Unknown inputs fail closed.

The patch changes six media-list literals and replaces the 58-byte mediaKey
body using its existing local i386 register calling convention. It preserves
the two FIFO key records, callee-saved registers and call-stack alignment.
Only keys 87/88 reset focus to the middle and set the list deadline to int64 1;
this also handles opposite turns queued in the same event batch. Other keys and phone
commands keep their behavior. The existing main loop performs the actual close.
`fld1; fistp` stores that exact integer while balancing the x87 stack.
The matching fixed-size .eh_frame record is updated for both call sites and
the restored tail stack. It does not describe each intermediate push/pop for
asynchronous signal backtraces; the original FDE also lacked tail transitions.

Machine-code emulation checks both the original and patched FIFO function and
the real media-list row construction. These checks do not substitute for a car
test. Back up the installed binary/configuration; stage in RAM first, then
verify readback and reboot before calling the installation accepted.
