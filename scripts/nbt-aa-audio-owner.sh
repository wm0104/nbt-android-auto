#!/bin/sh
# Optional legacy NBT audio profile. Source with --environment before native_service;
# run with --run as its companion. B8 stays owned in the background until unplug.
# Native programs remain the published versions. No stock process is stopped.
P=${NBT_AUDIO_PACKAGE:-/var/opt/hmi/data/rw/NbtAndroidAutoRT}
R=${NBT_AUDIO_RUNTIME:-/fs/ram3/nbt-aa-native}
LEGACY_STATE_DIR=${NBT_AUDIO_STATE_DIR:-/fs/ram3}

legacy_enabled() {
  test "$(cat "$P/audio-profile" 2>/dev/null)" = legacy-b8
}

legacy_environment() {
  legacy_enabled || return 1
  export NBT_AA_MEDIA_OUT=input_stereo_3 NBT_AA_PROMPT_OUT=''
  export NBT_PROMPT_CONN=0 NBT_PLAY_AUX=0 NBT_AUX_SOURCE=b8
  # Steering-wheel changes are a separate task; keep the native defaults.
}

legacy_command() {
  legacy_serial=$((legacy_serial + 1))
  legacy_dummy="$R/audio-owner-unused-$$-$legacy_serial.fifo"
  # --trace still observes controller keys. An absent, separate FIFO prevents
  # a second copy of those keys reaching the phone. Never create this FIFO.
  test ! -e "$legacy_dummy" && test -x "$R/nbt_knob" || return 1
  case "$1" in
    build) legacy_fkt=053; legacy_handle=7B01; legacy_bytes=7b0100b8 ;;
    remove) legacy_fkt=054; legacy_handle=7B02; legacy_bytes=7b0200b8 ;;
    *) return 1 ;;
  esac
  LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib "$R/nbt_knob" \
    --trace --filter 03 --seconds 2 --fifo "$legacy_dummy" \
    --send "100e,03,00,$legacy_fkt,6,0,1,0,ffff,$legacy_bytes" \
    >"$R/audio-owner-command.log" 2>&1
  # This CLI exits zero even on MOST errors. Only the matching CM ACK counts.
  if grep -q "^\[Source\] $1 handle $legacy_handle: done$" "$R/audio-owner-command.log"; then return 0; fi
  # A remove may complete even when its ACK is lost. A fresh C03 table without
  # B8 also proves that cleanup is complete; missing/truncated tables do not.
  test "$1" = remove && legacy_table_absent
}

legacy_table_absent() {
  legacy_table=$(sed -n '/03\/00 fkt=C03 op=C /s/^.*len=[0-9][0-9]*: //p' "$R/audio-owner-command.log" | tail -n 1)
  legacy_saved_ifs=$IFS
  IFS=' '; set -- $legacy_table; IFS=$legacy_saved_ifs
  test "$#" -ge 2 && test "$1" = 00 && test "$2" = 00 || return 1
  shift 2
  while test "$#" -ge 3; do
    case "$1:$2:$3" in
      [0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]) ;;
      *) return 1 ;;
    esac
    test "$1:$2" != 00:b8 || return 1
    shift 3
  done
  test "$#" = 0
}

legacy_read_status() {
  legacy_pid=; legacy_state=; legacy_phone=; legacy_session=
  test -r "$R/status.txt" || return 1
  while IFS='=' read -r legacy_key legacy_value; do
    case "$legacy_key" in
      pid) legacy_pid=$legacy_value ;;
      state) legacy_state=$legacy_value ;;
      phone) legacy_phone=$legacy_value ;;
      session) legacy_session=$legacy_value ;;
    esac
  done <"$R/status.txt"
  case "$legacy_pid" in ''|*[!0-9]*|0|1) return 1 ;; esac
  case "$legacy_session" in ''|*[!0-9]*) return 1 ;; esac
  case "$legacy_phone" in 0|1) ;; *) return 1 ;; esac
}

legacy_service_alive() { kill -0 "$legacy_pid" 2>/dev/null; }
legacy_heartbeat_changed() { test "$R/status.txt" -nt "$R/audio-owner.heartbeat"; }

legacy_ready() {
  test "$legacy_state" = running || return 1
  legacy_kind=; legacy_public_session=
  legacy_public="$LEGACY_STATE_DIR/nbt-aa-state"
  test -r "$legacy_public" || return 1
  while IFS='=' read -r legacy_key legacy_value; do
    case "$legacy_key" in
      kind) legacy_kind=$legacy_value ;;
      session) legacy_public_session=$legacy_value ;;
    esac
  done <"$legacy_public"
  test "$legacy_public_session" = "$legacy_session" || return 1
  case "$legacy_kind" in
    carplay)
      # running means the child was spawned. RECORD proves AirPlay got further;
      # do not mute the car merely because a wireless bridge is waiting.
      grep -q 'airplay: RECORD$' "$R/carplay-$legacy_session.log" 2>/dev/null ;;
    android)
      # native_service clears this before each Android Auto capture.
      test -s "$LEGACY_STATE_DIR/nbt-aa-media" ;;
    *) return 1 ;;
  esac
}

legacy_init() {
  legacy_serial=0; legacy_owned=0; legacy_pending=0; legacy_uncertain=0; legacy_armed=0
  legacy_retry=0; legacy_tracked_pid=; legacy_fresh=0; legacy_age=0; legacy_previous_want=0
  test ! -e "$R/audio-owner.pending" || { legacy_pending=1; legacy_uncertain=1; }
  touch "$R/audio-owner.heartbeat"
}

legacy_release() {
  # A removal with no ACK cannot leave ownership assumed true on replug.
  legacy_owned=0
  if legacy_command remove; then
    legacy_pending=0; legacy_uncertain=0
    rm -f "$R/audio-owner.pending"
    legacy_restore_selection
    echo '[LegacyAudio] B8 released; stock audio restored'
    return 0
  fi
  legacy_uncertain=1
  echo '[LegacyAudio] no remove ACK; cleanup remains pending'
  return 1
}

legacy_source_valid() {
  case "$1" in none|[0-9a-f][0-9a-f][0-9a-f][0-9a-f]) return 0 ;; *) return 1 ;; esac
}

legacy_publish_selection() {
  legacy_current=$(cat "$LEGACY_STATE_DIR/nbt-aa-source" 2>/dev/null) || legacy_current=
  test "$legacy_current" != 00b8 || return 0
  if legacy_source_valid "$legacy_current"; then
    echo "$legacy_current" >"$R/audio-owner.source-before"
  fi
  # This is effective ownership, backed by B8's build ACK, not media play state.
  # The stock plugin reads this file for its Listen checkbox. B8 is not a
  # main-source ID, so the unmodified MOST observer otherwise reports muted EA.
  echo 00b8 >"$LEGACY_STATE_DIR/nbt-aa-source.legacy"
  chmod 644 "$LEGACY_STATE_DIR/nbt-aa-source.legacy"
  mv "$LEGACY_STATE_DIR/nbt-aa-source.legacy" "$LEGACY_STATE_DIR/nbt-aa-source"
}

legacy_restore_selection() {
  legacy_current=$(cat "$LEGACY_STATE_DIR/nbt-aa-source" 2>/dev/null) || legacy_current=
  if test "$legacy_current" = 00b8 || ! legacy_source_valid "$legacy_current"; then
    legacy_original=$(cat "$R/audio-owner.source-before" 2>/dev/null) || legacy_original=none
    legacy_source_valid "$legacy_original" || legacy_original=none
    echo "$legacy_original" >"$LEGACY_STATE_DIR/nbt-aa-source.legacy"
    chmod 644 "$LEGACY_STATE_DIR/nbt-aa-source.legacy"
    mv "$LEGACY_STATE_DIR/nbt-aa-source.legacy" "$LEGACY_STATE_DIR/nbt-aa-source"
  fi
  rm -f "$R/audio-owner.source-before"
}

legacy_step() {
  legacy_want=0
  legacy_ready_now=0
  legacy_reason=disabled
  legacy_active=0
  legacy_enabled && test ! -e "$P/disabled" && legacy_active=1
  test "$legacy_retry" -le 0 || legacy_retry=$((legacy_retry - 1))
  if test "$legacy_active" = 1 && legacy_read_status && legacy_service_alive; then
    if test "$legacy_tracked_pid" != "$legacy_pid"; then
      legacy_tracked_pid=$legacy_pid; legacy_fresh=0; legacy_age=0
      legacy_armed=0
      touch "$R/audio-owner.heartbeat"
    elif legacy_heartbeat_changed; then
      legacy_fresh=1; legacy_age=0
      touch "$R/audio-owner.heartbeat"
    else
      legacy_age=$((legacy_age + 1))
    fi
    if test "$legacy_phone" = 1 && test "$legacy_state" != stopped &&
       test "$legacy_age" -lt 8; then
      if test "$legacy_fresh" = 1 && legacy_ready; then
        legacy_armed=1; legacy_ready_now=1
      fi
      # No hidden/page check: returning to iDrive keeps phone audio.
      test "$legacy_armed" != 1 || legacy_want=1
      legacy_reason=session
    else
      legacy_armed=0
      legacy_reason=phone_or_heartbeat
    fi
  else
    legacy_armed=0; legacy_fresh=0
    legacy_reason=service_or_profile
  fi
  # A new connection or unplug takes priority over the previous retry delay.
  if test "$legacy_want" != "$legacy_previous_want"; then legacy_retry=0; fi
  legacy_previous_want=$legacy_want
  if test "$legacy_retry" = 0; then
    if test "$legacy_want" = 1 && test "$legacy_uncertain" = 1; then
      if ! legacy_release; then legacy_retry=5; fi
    fi
    if test "$legacy_want" = 1 && test "$legacy_owned" = 0 && test "$legacy_retry" = 0; then
      # A timed-out build may still take effect. Keep a cleanup obligation
      # before sending it, including across a companion process restart.
      : >"$R/audio-owner.pending"
      legacy_pending=1
      if legacy_command build; then
        legacy_owned=1; legacy_uncertain=0
        echo '[LegacyAudio] B8 acquired; phone audio held until unplug'
      else
        legacy_retry=5; legacy_uncertain=1
        echo '[LegacyAudio] no build ACK; retry later'
      fi
    elif test "$legacy_want" = 0 && test "$legacy_pending" = 1; then
      echo "[LegacyAudio] release reason=$legacy_reason phone=$legacy_phone state=$legacy_state heartbeat_age=$legacy_age"
      if ! legacy_release; then legacy_retry=5; fi
    fi
  fi
  if test "$legacy_want" = 1 && test "$legacy_owned" = 1; then
    legacy_publish_selection
  fi
  # Disabling the profile must not abandon a connection whose remove failed.
  test "$legacy_active" = 1 || test "$legacy_pending" = 1
}

legacy_lock() {
  # Never race another instance by deleting its lock. Boot's RAM filesystem
  # starts fresh; a manual deploy reclaims stale locks only after a PID check.
  mkdir "$R/audio-owner.lock" 2>/dev/null || return 1
  if echo "$$" >"$R/audio-owner.lock/pid"; then return 0; fi
  rmdir "$R/audio-owner.lock" 2>/dev/null
  return 1
}

legacy_cleanup() {
  trap - 0
  test "$legacy_pending" != 1 || legacy_release
  rm -f "$R/audio-owner.heartbeat" "$R/audio-owner.lock/pid"
  rmdir "$R/audio-owner.lock" 2>/dev/null
}

legacy_main() {
  trap '' HUP
  test -d "$R" || return 1
  legacy_lock || return 0
  legacy_init
  trap legacy_cleanup 0
  trap 'exit 0' INT TERM
  while legacy_step; do sleep 1; done
}

case "${1:-}" in
  --environment) legacy_environment ;;
  --run) legacy_main ;;
  --test-library) : ;; # Load the real state machine into the offline harness.
  *) echo 'Use --environment (sourced) or --run' >&2; return 2 2>/dev/null || exit 2 ;;
esac
