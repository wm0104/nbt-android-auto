#!/bin/sh
set -eu
OWNER=$1
TEST_TEMP=$2
passes=0
fail() { echo "FAIL: $*" >&2; exit 1; }
ok() { passes=$((passes + 1)); echo "PASS: $*"; }
count_build() { grep -c ',053,' "$R/actions" || true; }
count_remove() { grep -c ',054,' "$R/actions" || true; }
expect_builds() { test "$(count_build)" = "$1" || fail "build count expected $1"; }
expect_removes() { test "$(count_remove)" = "$1" || fail "remove count expected $1"; }

fresh_case() {
  CASE=$(mktemp -d "$TEST_TEMP/case.XXXXXX")
  export NBT_AUDIO_PACKAGE="$CASE/package" NBT_AUDIO_RUNTIME="$CASE/runtime"
  export NBT_AUDIO_STATE_DIR="$CASE/state"
  mkdir "$NBT_AUDIO_PACKAGE" "$NBT_AUDIO_RUNTIME" "$NBT_AUDIO_STATE_DIR"
  . "$OWNER" --test-library
  echo legacy-b8 >"$P/audio-profile"
  echo 00ea >"$LEGACY_STATE_DIR/nbt-aa-source"
  echo 00b8 >"$LEGACY_STATE_DIR/nbt-aa-auxsource"
  : >"$R/actions"
  echo success >"$R/reply"
  echo 0 >"$R/connected"
  cat >"$R/nbt_knob" <<'FAKE'
#!/bin/sh
set -eu
message=; dummy=
while test "$#" -gt 0; do
  case "$1" in
    --send) message=$2; shift 2 ;;
    --fifo) dummy=$2; shift 2 ;;
    *) shift ;;
  esac
done
test -n "$dummy" && test ! -e "$dummy" || exit 90
test "$dummy" != "$NBT_AUDIO_RUNTIME/input.fifo" || exit 91
echo "$message" >>"$NBT_AUDIO_RUNTIME/actions"
case "$message" in
  100e,03,00,053,6,0,1,0,ffff,7b0100b8) operation=build; handle=7B01 ;;
  100e,03,00,054,6,0,1,0,ffff,7b0200b8) operation=remove; handle=7B02 ;;
  *) exit 92 ;;
esac
reply=$(cat "$NBT_AUDIO_RUNTIME/reply")
case "$reply:$operation" in
  error:*|remove-error:remove) ;;
  *:build)
    echo 1 >"$NBT_AUDIO_RUNTIME/connected"
    if test ! -e "$NBT_AUDIO_RUNTIME/quiet-tables"; then
      echo '[Source] table: 00 ea 04 00 b8 00' >>"$NBT_AUDIO_RUNTIME/knob.log"
    fi ;;
  *:remove)
    echo 0 >"$NBT_AUDIO_RUNTIME/connected"
    echo '[Source] table: 00 ea 00' >>"$NBT_AUDIO_RUNTIME/knob.log" ;;
esac
case "$reply:$operation" in
  error:*|remove-error:remove) echo "[Source] $operation handle $handle: ERROR 42" ;;
  wrong:*) echo "[Source] $operation handle 1234: done" ;;
  remove-noack:remove) echo '[Source] remove result timed out' ;;
  remove-table:remove) echo '1.000 100E->2001 03/00 fkt=C03 op=C tx=0 var=2/0 tag=14 len=5: 00 00 00 ea 00' ;;
  *) echo "[Source] $operation handle $handle: done" ;;
esac
FAKE
  chmod 700 "$R/nbt_knob"
  LIVE=1; BEAT=1
  legacy_service_alive() { test "$LIVE" = 1; }
  legacy_heartbeat_changed() { test "$BEAT" = 1; }
  legacy_init
  write_status running 1 1234 1
  echo ' 1.000 airplay: RECORD' >"$R/carplay-1.log"
  echo 'kind=carplay
session=1' >"$LEGACY_STATE_DIR/nbt-aa-state"
}

write_status() {
  printf 'pid=%s\nstate=%s\nphone=%s\nsession=%s\n' "$3" "$1" "$2" "$4" >"$R/status.tmp"
  mv "$R/status.tmp" "$R/status.txt"
}

connect_phone() { legacy_step; legacy_step; expect_builds 1; }

fresh_case
unset NBT_AA_MEDIA_OUT NBT_AA_PROMPT_OUT NBT_PROMPT_CONN NBT_PLAY_AUX NBT_AUX_SOURCE NBT_WHEEL_AUX_ONLY || :
. "$OWNER" --environment
test "$NBT_AA_MEDIA_OUT:$NBT_AUX_SOURCE" = input_stereo_3:b8 || fail environment
test -z "${NBT_WHEEL_AUX_ONLY:-}" || fail 'audio profile changed steering-wheel defaults'
test -z "$NBT_AA_PROMPT_OUT" && test "$NBT_PROMPT_CONN:$NBT_PLAY_AUX" = 0:0 || fail prompt
ok 'legacy environment routes one output and keeps steering-wheel defaults'

fresh_case
echo upstream >"$P/audio-profile"
if legacy_environment; then fail 'upstream profile enabled'; fi
if legacy_step; then fail 'disabled companion continued'; fi
expect_builds 0
ok 'upstream profile stays opt-in'

fresh_case
: >"$R/carplay-1.log"
legacy_step; legacy_step
expect_builds 0
echo ' 1.000 airplay: RECORD' >"$R/carplay-1.log"
legacy_step
expect_builds 1
ok 'spawning a CarPlay child alone does not mute stock audio'

fresh_case
echo 'kind=carplay
session=2' >"$LEGACY_STATE_DIR/nbt-aa-state"
legacy_step; legacy_step
expect_builds 0
ok 'mismatched session metadata cannot acquire audio'

fresh_case
connect_phone
touch "$LEGACY_STATE_DIR/nbt-aa-hidden"
legacy_step; legacy_step
expect_builds 1; expect_removes 0
ok 'returning to the OEM page keeps phone audio'

fresh_case
echo 3 >"$LEGACY_STATE_DIR/nbt-aa-media"
connect_phone
echo 0 >"$R/connected"
echo '[Source] table: 00 ea 00' >>"$R/knob.log"
legacy_step
expect_builds 2
test "$(cat "$R/connected")" = 1 || fail 'power wake did not restore the lost connection'
test "$(cat "$LEGACY_STATE_DIR/nbt-aa-media")" = 3 || fail 'power wake forced phone playback'
test ! -e "$LEGACY_STATE_DIR/nbt-aa-listen" || fail 'power wake used the PLAY-capable Listen action'
legacy_step; legacy_step
expect_builds 2
ok 'same phone session recovers a lost B8 after power wake without forcing PLAY'

fresh_case
echo '{"keyPosition":{"running":1,"starting":0,"accessory":1}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
connect_phone
echo '{"keyPosition":{"running":0,"starting":0,"accessory":0}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
echo '[Source] table: 00 ea 01' >>"$R/knob.log"
legacy_step
expect_builds 1
echo '{"keyPosition":{"running":0,"starting":0,"accessory":1}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
legacy_step
expect_builds 2
ok 'key wake restores B8 before the suspended stock source becomes audible'

fresh_case
echo '{"keyPosition":{"accessory":1}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
connect_phone
echo '[Source] table: 00 ea 01' >>"$R/knob.log"
legacy_step
expect_builds 1
echo '{"keyPosition":{"accessory":0}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
legacy_step
echo '{"keyPosition":{"accessory":12}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
legacy_step
expect_builds 1
echo '{"keyPosition":{"accessory":1}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
echo '[Source] table: 00 ea 04 00 90 00' >>"$R/knob.log"
legacy_step
expect_builds 1
ok 'early recovery requires a real key wake and still defers telephone interruptions'

fresh_case
connect_phone
echo '{"keyPosition":{"accessory":0}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
echo '[Source] table: 00 ea 01' >>"$R/knob.log"
legacy_step
echo '{"keyPosition":{"accessory":1}}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
echo error >"$R/reply"
legacy_step
test "$legacy_owned:$legacy_retry" = 0:5 || fail 'fixture did not fail its wake build'
sleep() { echo "$1" >>"$R/sleeps"; }
legacy_wait
unset -f sleep
test "$(grep -c '^0[.]1$' "$R/sleeps")" = 10 || fail 'failed wake shortened the one-second wait'
BEAT=0
legacy_step
test "$legacy_age:$legacy_retry" = 1:4 || fail 'fast wake polling compressed lifecycle timers'
expect_removes 0
ok 'failed wake recovery keeps full retry and heartbeat timing'

fresh_case
connect_phone
echo '[Source] table: 00 ea 04 00 b8 04 00 90 00' >>"$R/knob.log"
legacy_step; legacy_step
expect_builds 1
echo '[Source] table: 00 ea 04 00 90 00' >>"$R/knob.log"
legacy_step
expect_builds 1
echo '[Source] table: 00 ea 00' >>"$R/knob.log"
legacy_step
expect_builds 2
ok 'muted B8 and telephone interruptions defer recovery until stock audio resumes'

fresh_case
connect_phone
printf '[Source] table: 00 ea' >>"$R/knob.log"
legacy_step
expect_builds 1
printf ' 00\n' >>"$R/knob.log"
legacy_step
expect_builds 2
ok 'partial source log lines are retried and never mistaken for complete tables'

fresh_case
connect_phone
for table in ' 00 ea' ' 00 ea 00 00 b8' ' xx ea 00' ' 00 90 00' ' 00 ea 01' ''; do
  echo "[Source] table:$table" >>"$R/knob.log"
  legacy_step
done
expect_builds 1
ok 'malformed, empty, foreign and sleeping tables cannot trigger a rebuild'

fresh_case
connect_phone
: >"$R/quiet-tables"
echo '[Source] table: 00 ea 00' >>"$R/knob.log"
legacy_step
expect_builds 2
legacy_step; legacy_step; legacy_step
expect_builds 2
ok 'a successful rebuild consumes older evidence even without a new table notification'

fresh_case
connect_phone
legacy_step
echo '[Source] table: 00 ea 00' >"$R/knob.log"
legacy_step
expect_builds 2
ok 'a truncated native log resets the cursor and still detects lost audio'

fresh_case
connect_phone
echo 'metadata: 中文曲名' >>"$R/knob.log"
legacy_step
echo '[Source] table: 00 ea 00' >>"$R/knob.log"
legacy_step
expect_builds 2
test "$legacy_log_offset" -gt 0 || fail 'log cursor did not advance'
ok 'UTF-8 metadata does not corrupt the byte cursor'

fresh_case
echo '[Source] table: 00 ea 00' >"$R/knob.log"
connect_phone
legacy_step; legacy_step
expect_builds 1
rm -f "$R/knob.log"
legacy_step
expect_builds 1
ok 'initial acquisition supersedes old tables and missing logs do not invent a loss'

fresh_case
legacy_lock || fail 'fixture could not take its private lock'
legacy_pending=0
rmdir() { fail 'QNX has no rmdir utility'; }
legacy_cleanup
unset -f rmdir
test ! -e "$R/audio-owner.lock" || fail 'cleanup left an empty lock'
ok 'private lock cleanup works without the unavailable rmdir utility'

fresh_case
connect_phone
write_status connecting 1 1234 2
legacy_step
expect_removes 0
write_status waiting_for_phone 0 1234 2
legacy_step
expect_removes 1
test ! -e "$R/audio-owner.pending" || fail pending
legacy_step
expect_removes 1
ok 'unplug releases once while an in-place reconnect keeps ownership'

fresh_case
connect_phone
write_status waiting_for_phone 0 1234 1; legacy_step
write_status running 1 1234 2
echo 'kind=carplay
session=2' >"$LEGACY_STATE_DIR/nbt-aa-state"
echo ' 2.000 airplay: RECORD' >"$R/carplay-2.log"
legacy_step
expect_builds 2
ok 'replug starts a new ownership cycle'

fresh_case
connect_phone
LIVE=0
legacy_step
expect_removes 1
ok 'dead native service releases despite stale running status'

fresh_case
connect_phone
BEAT=0
for n in 1 2 3 4 5 6 7; do legacy_step; done
expect_removes 0
legacy_step
expect_removes 1
ok 'stale heartbeat releases even while the PID remains alive'

fresh_case
connect_phone
write_status stopped 1 1234 1
legacy_step
expect_removes 1
ok 'graceful service stop releases'

fresh_case
echo error >"$R/reply"
legacy_step; legacy_step
test "$legacy_owned:$legacy_pending" = 0:1 || fail 'zero exit code treated as ACK'
legacy_step; expect_builds 1
write_status waiting_for_phone 0 1234 1
echo success >"$R/reply"
legacy_step
expect_removes 1
ok 'build error keeps cleanup responsibility and unplug bypasses retry delay'

fresh_case
echo wrong >"$R/reply"
legacy_step; legacy_step
test "$legacy_owned:$legacy_pending" = 0:1 || fail 'wrong ACK accepted'
ok 'ACK must match the exact connection command handle'

fresh_case
connect_phone
echo remove-error >"$R/reply"
write_status waiting_for_phone 0 1234 1
legacy_step
test -e "$R/audio-owner.pending" || fail 'failed removal was forgotten'
echo success >"$R/reply"
for n in 1 2 3 4 5; do legacy_step; done
expect_removes 2
test ! -e "$R/audio-owner.pending" || fail 'successful retry did not clean up'
ok 'remove failures retry without forgetting ownership'

fresh_case
: >"$R/audio-owner.pending"
legacy_init
write_status waiting_for_phone 0 1234 1
legacy_step
expect_removes 1
ok 'a restarted companion cleans up an uncertain previous build'

fresh_case
connect_phone
echo upstream >"$P/audio-profile"
if legacy_step; then fail 'profile disable ignored'; fi
expect_removes 1
ok 'disabling the profile releases its connection'

fresh_case
echo 3 >"$LEGACY_STATE_DIR/nbt-aa-media"
connect_phone
test "$(cat "$LEGACY_STATE_DIR/nbt-aa-source")" = 00b8 || fail 'Listen checkbox would not be selected'
test "$(cat "$LEGACY_STATE_DIR/nbt-aa-media")" = 3 || fail 'paused phone was changed'
test ! -e "$LEGACY_STATE_DIR/nbt-aa-listen" || fail 'audio selection forced phone playback'
legacy_step; legacy_step
echo 2 >"$LEGACY_STATE_DIR/nbt-aa-media"
legacy_step
test "$(cat "$LEGACY_STATE_DIR/nbt-aa-source")" = 00b8 || fail 'playing phone lost selection'
test ! -e "$LEGACY_STATE_DIR/nbt-aa-listen" || fail 'phone playback was forced'
legacy_init
legacy_step; legacy_step
test ! -e "$LEGACY_STATE_DIR/nbt-aa-listen" || fail 'companion restart forced playback'
ok 'Listen selection stays checked for paused or playing phones without sending PLAY'

fresh_case
connect_phone
echo 0001 >"$LEGACY_STATE_DIR/nbt-aa-source"
legacy_step
test "$(cat "$LEGACY_STATE_DIR/nbt-aa-source")" = 00b8 || fail 'OEM navigation cleared phone selection'
write_status waiting_for_phone 0 1234 1
legacy_step
test "$(cat "$LEGACY_STATE_DIR/nbt-aa-source")" = 0001 || fail 'release did not restore latest stock source'
ok 'effective selection tracks ownership and restores the latest OEM source'

fresh_case
connect_phone
echo remove-noack >"$R/reply"
write_status waiting_for_phone 0 1234 1
legacy_step
test "$(cat "$R/connected"):$legacy_owned:$legacy_pending" = 0:0:1 || fail 'lost remove ACK left ownership assumed true'
echo success >"$R/reply"
write_status running 1 1234 2
echo 'kind=carplay
session=2' >"$LEGACY_STATE_DIR/nbt-aa-state"
echo '2.000 airplay: RECORD' >"$R/carplay-2.log"
legacy_step
test "$(cat "$R/connected"):$legacy_owned" = 1:1 || fail 'fast replug after lost ACK stayed silent'
expect_builds 2; expect_removes 2
ok 'fast replug cleans up an uncertain removal before rebuilding'

fresh_case
connect_phone
echo remove-table >"$R/reply"
write_status waiting_for_phone 0 1234 1
legacy_step
test "$legacy_pending" = 0 || fail 'fresh absent table did not finish cleanup'
ok 'fresh C03 table can prove B8 absent when remove ACK is lost'

fresh_case
echo '1.000 100E->2001 03/00 fkt=C03 op=C tx=0 var=2/0 tag=14 len=8: 00 00 00 ea 04 00 b8 00' >"$R/audio-owner-command.log"
if legacy_table_absent; then fail 'present B8 treated as absent'; fi
echo '1.000 100E->2001 03/00 fkt=C03 op=C tx=0 var=2/0 tag=14 len=4: 00 00 00 b8' >"$R/audio-owner-command.log"
if legacy_table_absent; then fail 'truncated table treated as absent'; fi
ok 'C03 cleanup proof rejects present and truncated connections'

fresh_case
connect_phone
echo remove-error >"$R/reply"
echo upstream >"$P/audio-profile"
legacy_step
test "$legacy_pending" = 1 || fail 'disabled profile forgot cleanup'
echo success >"$R/reply"
for n in 1 2 3 4; do legacy_step; done
if legacy_step; then fail 'disabled companion did not finish after cleanup ACK'; fi
test "$legacy_pending" = 0 || fail 'disabled profile abandoned failed removal'
ok 'disabled profile remains alive until uncertain cleanup succeeds'

fresh_case
mkdir "$R/audio-owner.lock"
echo 99999999 >"$R/audio-owner.lock/pid"
if legacy_lock; then fail 'run loop reclaimed a lock without a launcher PID check'; fi
ok 'run loop refuses stale locks rather than racing a concurrent recovery'

# Exercise the actual process loop, PID liveness, filesystem heartbeat, duplicate
# lock and signal cleanup too. All children and files belong to this fixture.
fresh_case
daemon=; duplicate=; writer=; service=
cleanup_children() {
  for child in "$daemon" "$duplicate" "$writer" "$service"; do
    test -z "$child" || kill -TERM "$child" 2>/dev/null || :
  done
}
trap cleanup_children 0
sleep 30 & service=$!
(
  while :; do write_status running 1 "$service" 1; sleep 0.2; done
) & writer=$!
sh "$OWNER" --run >"$R/daemon.log" 2>&1 & daemon=$!
sh "$OWNER" --run >"$R/duplicate.log" 2>&1 & duplicate=$!
n=0
while test "$(count_build)" = 0; do
  test "$n" -lt 12 || { cat "$R/daemon.log"; fail 'real daemon never acquired'; }
  sleep 1; n=$((n + 1))
done
sh "$OWNER" --run
expect_builds 1
owner_pid=$(cat "$R/audio-owner.lock/pid")
kill -HUP "$owner_pid"
sleep 1
kill -0 "$owner_pid" || fail 'launcher hangup stopped audio owner'
kill -TERM "$daemon" 2>/dev/null || :
kill -TERM "$duplicate" 2>/dev/null || :
wait "$daemon"
wait "$duplicate"
daemon=
duplicate=
expect_removes 1
test ! -e "$R/audio-owner.lock" || fail 'signal left companion lock'
test ! -e "$R/audio-owner.pending" || fail 'signal left an acknowledged connection'
cleanup_children
writer=; service=
trap - 0
ok 'simultaneous starts have one owner, survive HUP, and release on TERM'
fresh_case
connect_phone
echo '{"accessory":0}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
legacy_step
echo '{"accessory":1}' >"$LEGACY_STATE_DIR/nbt-aa-keyposition"
echo '  512.345 [Source] table: 00 ea 01' >>"$R/knob.log"
legacy_step
expect_builds 2
echo '  520.111 [Source] table: 00 ea 00' >>"$R/knob.log"
legacy_step
expect_builds 3
ok 'timestamped .48 knob.log source table lines trigger wake and B8 loss recovery'

fresh_case
export NBT_VOL_SHM="$CASE/nbt-cp-call"
LEGACY_VOL_SHM="$NBT_VOL_SHM"
dd if=/dev/zero of="$LEGACY_VOL_SHM" bs=32832 count=1 2>/dev/null
echo 13 >"$P/vol-pos"
legacy_init
connect_phone
test "$legacy_vol_synced" = 1 || fail 'saved volume was not restored on boot'
test "$(ls -ln "$LEGACY_VOL_SHM" | awk '{print $5}')" = 32832 || fail 'shm file size changed'
test "$(od -An -tu1 -j 24 -N 1 "$LEGACY_VOL_SHM" | tr -d ' \n')" = 196 || fail 'saved volume byte 24 mismatch'
grep -q 'NBT_VOL_OFF=1' "$OWNER" || fail 'legacy_command missing NBT_VOL_OFF=1'
ok 'saved vol-pos restores atten byte 24 on boot and passes NBT_VOL_OFF=1 to trace helper'

echo "$passes legacy audio lifecycle checks passed"
