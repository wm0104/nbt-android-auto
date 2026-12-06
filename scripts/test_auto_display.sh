#!/bin/sh
set -eu
OWNER=$1; AUDIO=$2; ROOT=$3
count=0; clock=100
fail() { echo "FAIL: $*" >&2; exit 1; }
ok() { echo "PASS: $*"; }
fixture() {
  count=$((count+1)); P="$ROOT/case-$count/package"; R="$ROOT/case-$count/runtime"; S="$ROOT/case-$count/state"
  mkdir -p "$P" "$R" "$S"
  cp "$AUDIO" "$P/audio-owner.sh"
  echo connect >"$P/display-profile"
  echo '{"PDCStatus":2}' >"$S/nbt-aa-pdc"
  touch "$S/nbt-aa-fav-done" "$S/nbt-aa-hidden" "$S/nbt-aa-plugin.log"
  export NBT_DISPLAY_PACKAGE="$P" NBT_DISPLAY_RUNTIME="$R" NBT_DISPLAY_STATE_DIR="$S"
  . "$OWNER" --test-library
  display_alive() { return 0; }
  display_fresh() { return 0; }
  legacy_command() { fail 'display controller attempted an audio command'; }
  display_init
}
ready() {
  clock=$((clock+10)); session=$1
  { echo pid=999999; echo state=running; echo phone=1; echo "session=$session"; } >"$R/status.txt"
  { echo state=running; echo phone=1; echo "session=$session"; echo kind=carplay; } >"$S/nbt-aa-state"
  echo " $clock.000 airplay: RECORD" >"$R/carplay-$session.log"
}
unplug() {
  { echo pid=999999; echo state=waiting_for_phone; echo phone=0; echo session=0; } >"$R/status.txt"
  echo state=waiting_for_phone >"$S/nbt-aa-state"
}
event() { clock=$((clock+1)); echo "$clock.000 $*" >>"$S/nbt-aa-plugin.log"; }
shown() {
  rm -f "$S/nbt-aa-show" "$S/nbt-aa-hidden"
  event 'hold focus 1, level 0'
  display_tick; display_tick
  test "$display_phase" = shown || fail 'foreground acknowledgement not retained'
}
left() {
  touch "$S/nbt-aa-hidden"
  event 'hold focus 0, level 0'; event 'check: leave key 0'
  display_tick
  test "$display_phase" = left || fail 'manual leave not retained'
}

fixture; ready 1; rm -f "$R/carplay-1.log"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'child spawn mistaken for a ready phone'
echo " $clock.000 airplay: RECORD" >"$R/carplay-1.log"
rm -f "$S/nbt-aa-fav-done"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'native cold-boot decoder guard bypassed'
touch "$S/nbt-aa-fav-done"
echo '3' >"$S/nbt-aa-media"
display_tick; test "$(cat "$S/nbt-aa-show")" = auto-display || fail 'no automatic foreground request after real connection'
ok 'paused phone connects from an original page; requests current picture after readiness and cold-boot guard'
shown; left
i=0; while test "$i" -lt 10; do display_tick; i=$((i+1)); done
test ! -e "$S/nbt-aa-show" || fail 'manual leave caused repeated foreground requests'
unplug; display_tick; ready 2; display_tick
test -e "$S/nbt-aa-show" || fail 'physical replug did not re-arm display'
test ! -e "$S/nbt-aa-listen" || fail 'phone play state was changed'
ok 'manual exit respected; physical replug automatically re-arms without PLAY'

fixture; ready 1; display_tick; shown
unplug; display_tick
test -e "$S/nbt-aa-hidden" && test -e "$S/nbt-aa-tuikey" || fail 'disconnect did not release fullscreen'
test ! -e "$S/nbt-aa-hmi-key" || fail 'MENU sent before fullscreen was released'
display_tick
test "$(cat "$S/nbt-aa-hmi-key")" = 01 || fail 'disconnect did not request the stock menu'
ok 'unplug returns to the stock menu in two ordered stages'

fixture; ready 1; echo '{"PDCStatus":1}' >"$S/nbt-aa-pdc"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'parking assistance was interrupted'
echo '{"PDCStatus":3}' >"$S/nbt-aa-pdc"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'unknown parking state was treated as off'
echo '{"PDCStatus":2}' >"$S/nbt-aa-pdc"
display_tick; test -e "$S/nbt-aa-show" || fail 'pending entry was lost during parking'
echo '{"PDCStatus":1}' >"$S/nbt-aa-pdc"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'unconsumed auto request survived parking activation'
unplug; display_tick
echo '{"PDCStatus":2}' >"$S/nbt-aa-pdc"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'disconnected phone was shown after parking ended'
ok 'parking/unknown states defer entry; unplug cancels deferred entry'

fixture; ready 1; display_tick
event 'hold focus 0, level 0'; event 'check: leave key 0'; touch "$S/nbt-aa-hidden"
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'exit during an outstanding request was ignored'
ok 'manual exit cancels an unconfirmed automatic request'

fixture; ready 1; display_tick; shown; left
ready 2; display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'protocol session change stole focus'
{ echo pid=888888; echo state=waiting_for_hmi; echo phone=0; echo session=0; } >"$R/status.txt"
i=0; while test "$i" -lt 6; do display_tick; i=$((i+1)); done
ready 3; display_tick
test "$display_phase" = left || fail 'brief service initialization was mistaken for a physical replug'
display_init; display_tick
test "$display_phase" = left || fail 'controller restart forgot the driver choice'
ok 'session, brief service and controller restarts preserve the current connection choice'

fixture; ready 1; display_tick
i=0; while test "$i" -lt 30; do rm -f "$S/nbt-aa-show"; display_tick; i=$((i+1)); done
test "$display_phase" = failed && test "$display_tries" = 3 || fail 'foreground retries were not bounded'
ok 'unacknowledged foreground requests stop after three tries'

fixture; ready 1; display_tick; shown; unplug; display_tick
ready 2; display_tick
test ! -e "$S/nbt-aa-hmi-key" || fail 'old disconnect MENU interrupted a new connection'
ok 'rapid reconnect cancels an outstanding stock-menu action'

fixture; ready 1; display_tick; shown; left
event 'hold focus 1, level 0'
display_tick
echo '9999.000 hold focus 0, level 0' >"$S/nbt-aa-plugin.log"
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'log rotation caused an unsolicited entry'
ok 'lost log cursor does not re-open a connection the driver left'

fixture; ready 1; display_tick; shown
echo '{"PDCStatus":1}' >"$S/nbt-aa-pdc"
touch "$S/nbt-aa-hidden"; event 'hold focus 0, level 0'; display_tick
unplug; display_tick; display_tick
test "$display_stock" = 2 && test ! -e "$S/nbt-aa-hmi-key" || fail 'parking lost or executed deferred MENU'
echo '{"PDCStatus":2}' >"$S/nbt-aa-pdc"
display_tick; test "$display_stock" = 1 || fail 'parking exit did not start fullscreen release'
test ! -e "$S/nbt-aa-leave" || fail 'automatic return was marked as a driver leave'
echo '{"PDCStatus":1}' >"$S/nbt-aa-pdc"; display_tick
test "$display_stock" = 2 || fail 'parking between exit stages did not re-arm fullscreen release'
echo '{"PDCStatus":2}' >"$S/nbt-aa-pdc"
display_tick; display_tick
test "$(cat "$S/nbt-aa-hmi-key")" = 01 || fail 'deferred return lost after parking'
ok 'disconnect during parking and parking between exit stages retain an ordered stock-menu return'

fixture; ready 1; display_tick; shown; unplug; display_tick
ready 2; rm -f "$R/carplay-2.log"
display_tick
test "$display_stock" = 0 && test ! -e "$S/nbt-aa-hmi-key" || fail 'USB present without RECORD failed to cancel old MENU'
echo " $clock.000 airplay: RECORD" >"$R/carplay-2.log"
event 'check: page left 0'; display_tick
test "$display_phase" = requesting || fail 'automatic stock exit suppressed a new connection'
ok 'USB replug before RECORD cancels old MENU; automatic page-left is not a driver leave'

fixture; ready 1; display_tick
sleep 1
touch "$S/nbt-aa-leave" "$S/nbt-aa-hidden" "$S/nbt-aa-tuikey"
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'immediate driver marker was ignored before its log event'
ok 'driver exit marker cancels an outstanding request before asynchronous leave logging'

fixture; ready 1; touch "$S/nbt-aa-leave"; display_tick
test -e "$S/nbt-aa-show" || fail 'old stock-page leave prevented first entry'
ok 'stale leave from the original page does not prevent the new connection from entering'

fixture; ready 1
event 'hold focus 0, level 0'; display_tick
echo "$clock.000 hold focus 1, level 0" >"$S/nbt-aa-plugin.log"
rm -f "$S/nbt-aa-show" "$S/nbt-aa-hidden"
display_tick; display_tick
test "$display_phase" = shown || fail 'pending connection was abandoned after log truncation'
ok 'pending entry survives log truncation and accepts the fresh focus acknowledgement'

fixture; ready 1; echo '{"PDCStatus":20}' >"$S/nbt-aa-pdc"
display_tick; test ! -e "$S/nbt-aa-show" || fail 'PDC value20 was mistaken for off2'
ok 'PDC off requires the complete JSON integer2'

fixture; clock=99980; ready 1; display_tick; shown; left; unplug; display_tick
ready 2
echo ' 5.000 airplay: RECORD' >"$R/carplay-2.log"
display_tick
test -e "$S/nbt-aa-show" || fail 'wrapped CarPlay log time suppressed a new physical connection'
shown; left
test "$display_phase" = left || fail 'full-uptime leave after wrapped RECORD was ignored'
ok 'CarPlay log-clock wrap does not affect physical replug or driver choice'

fixture; ready 1; rm -f "$R/carplay-1.log"
display_tick
event 'check: leave key 0'; display_tick
echo " $clock.000 airplay: RECORD" >"$R/carplay-1.log"
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'driver exit during connecting was ignored at RECORD'
ok 'driver exit while connecting stays suppressed when RECORD later arrives'

fixture; ready 1; display_tick; shown
touch "$S/nbt-aa-hidden" "$S/nbt-aa-leave"
event 'hold focus 0, level 0'; unplug; display_tick
event 'check: leave key 0'; rm -f "$S/nbt-aa-leave"
ready 2; display_tick
test -e "$S/nbt-aa-show" || fail 'delayed old leave suppressed the new connection'
ok 'old Checker leave arriving after physical unplug is drained before re-arming'

fixture; ready 1; event 'check: leave key 0'
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'new driver exit in first-presence batch was ignored'
ok 'a genuine exit after RECORD in the first presence batch still suppresses entry'

fixture; clock=99980; ready 1; display_tick; shown; unplug; display_tick
clock=99999; event 'check: leave key 0'; rm -f "$S/nbt-aa-leave"
clock=100005; ready 2; echo ' 15.000 airplay: RECORD' >"$R/carplay-2.log"
display_tick
test -e "$S/nbt-aa-show" || fail 'boundary leave ordering failed across log clock wrap'
ok 'fresh boundary ordering works across the CarPlay clock rollover'

fixture; ready 1; rm -f "$R/carplay-1.log"
event 'hold focus 1, level 0'; event 'hold focus 0, level 0'; event 'check: leave key 0'
display_tick
echo " $clock.000 airplay: RECORD" >"$R/carplay-1.log"
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'first-presence connecting-page exit was ignored'
ok 'entering then leaving the connecting page in the first batch preserves that new choice'

fixture; ready 1
event 'hold focus 1, level 0'; event 'hold focus 0, level 0'; event 'check: leave key 0'
clock=$((clock+1)); echo " $clock.000 airplay: RECORD" >"$R/carplay-1.log"
display_tick
test "$display_phase" = left && test ! -e "$S/nbt-aa-show" || fail 'same-poll RECORD overrode an explicit status-page exit'
ok 'explicit status-page exit wins when RECORD becomes visible in that same poll'

fixture
rmdir() { fail 'the car has no rmdir utility'; }
mkdir "$R/display-owner.lock"; echo 999999 >"$R/display-owner.lock/pid"
display_cleanup
test ! -e "$R/display-owner.lock" || fail 'normal exit left a stale lock and blocked restart'
mkdir "$R/display-owner.lock"; echo 999998 >"$R/display-owner.lock/pid"
display_cleanup
ok 'controller can restart after cleanup without the unavailable rmdir utility'
