#!/bin/sh
# Optional legacy NBT audio profile. Source with --environment before native_service;
# run with --run as its companion. B8 stays owned in the background until unplug.
# Native programs remain the published versions. No stock process is stopped.
P=${NBT_AUDIO_PACKAGE:-/var/opt/hmi/data/rw/NbtAndroidAutoRT}
R=${NBT_AUDIO_RUNTIME:-/fs/ram3/nbt-aa-native}
LEGACY_STATE_DIR=${NBT_AUDIO_STATE_DIR:-/fs/ram3}
LEGACY_VOL_SHM=${NBT_VOL_SHM:-/dev/shmem/nbt-cp-call}
LEGACY_VOL_CURVE='255 254 253 251 249 246 242 238 233 227 220 213 205 196 187 177 167 156 145 134 122 110 98 86 74 62 50 38 26 13 0'

legacy_enabled() {
  legacy_prof=
  test -r "$P/audio-profile" && IFS= read -r legacy_prof <"$P/audio-profile"
  test "$legacy_prof" = legacy-b8
}

legacy_environment() {
  legacy_enabled || return 1
  export NBT_AA_MEDIA_OUT=input_stereo_3 NBT_AA_PROMPT_OUT=''
  export NBT_PROMPT_CONN=0 NBT_PLAY_AUX=0 NBT_AUX_SOURCE=b8
  # Only the matching opt-in input patch uses the legacy wheel layout.
  legacy_wc=
  test -r "$P/wheel-controls" && IFS= read -r legacy_wc <"$P/wheel-controls"
  if test "$legacy_wc" = prev-first; then
    export NBT_WHEEL_AUX_ONLY=0 NBT_WHEEL_LAYOUT=prev-first
  fi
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
  NBT_VOL_OFF=1 LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib "$R/nbt_knob" \
    --trace --filter 03 --seconds 2 --fifo "$legacy_dummy" \
    --send "100e,03,00,$legacy_fkt,6,0,1,0,ffff,$legacy_bytes" \
    >"$R/audio-owner-command.log" 2>&1
  # This CLI exits zero even on MOST errors. Only the matching CM ACK counts.
  if grep -q "\[Source\] $1 handle $legacy_handle: done$" "$R/audio-owner-command.log"; then return 0; fi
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
  # The byte cursor below must count UTF-8 log messages as bytes, too.
  LC_ALL=C; export LC_ALL
  legacy_serial=0; legacy_owned=0; legacy_pending=0; legacy_uncertain=0; legacy_armed=0
  legacy_retry=0; legacy_tracked_pid=; legacy_fresh=0; legacy_age=0; legacy_previous_want=0
  legacy_log_pid=; legacy_log_offset=0; legacy_table=; legacy_table_seq=0; legacy_table_used=0
  legacy_power_previous=; legacy_waking=0; legacy_vol_synced=0
  if test "$(print -n '\0124' 2>/dev/null)" = T; then legacy_has_print=1; else legacy_has_print=0; fi
  test ! -e "$R/audio-owner.pending" || { legacy_pending=1; legacy_uncertain=1; }
  touch "$R/audio-owner.heartbeat"
}

# Restore the driver's persisted CarPlay volume (pos 0..30 -> atten byte 24) once per boot
# as soon as nbt_carplay creates /dev/shmem/nbt-cp-call, before audio starts playing.
legacy_sync_volume() {
  test "$legacy_vol_synced" = 0 || return 0
  test -r "$P/vol-pos" || return 0
  test -r "$LEGACY_VOL_SHM" && test -w "$LEGACY_VOL_SHM" || return 0
  set -- $(ls -ln "$LEGACY_VOL_SHM" 2>/dev/null)
  test "$#" -ge 5 || return 0
  case "$5" in ''|*[!0-9]*) return 0 ;; esac
  test "$5" -ge 32832 || return 0
  legacy_vpos=
  IFS= read -r legacy_vpos <"$P/vol-pos" 2>/dev/null || return 0
  case "$legacy_vpos" in ''|*[!0-9]*) return 0 ;; esac
  test "$legacy_vpos" -ge 0 && test "$legacy_vpos" -le 30 || return 0
  legacy_vidx=0; legacy_vatten=0
  for legacy_vv in $LEGACY_VOL_CURVE; do
    if test "$legacy_vidx" = "$legacy_vpos"; then
      legacy_vatten=$legacy_vv
      break
    fi
    legacy_vidx=$((legacy_vidx + 1))
  done
  legacy_o1=$((legacy_vatten / 64))
  legacy_o2=$(((legacy_vatten / 8) % 8))
  legacy_o3=$((legacy_vatten % 8))
  if test "$legacy_has_print" = 1; then
    print -n "\\0${legacy_o1}${legacy_o2}${legacy_o3}" | dd of="$LEGACY_VOL_SHM" bs=1 seek=24 count=1 conv=notrunc 2>/dev/null || return 0
  else
    printf "\\${legacy_o1}${legacy_o2}${legacy_o3}" | dd of="$LEGACY_VOL_SHM" bs=1 seek=24 count=1 conv=notrunc 2>/dev/null || return 0
  fi
  legacy_vol_synced=1
  echo "[LegacyAudio] restored saved volume pos=$legacy_vpos atten=$legacy_vatten"
}

legacy_read_power() {
  legacy_kp=
  test -r "$LEGACY_STATE_DIR/nbt-aa-keyposition" && IFS= read -r legacy_kp <"$LEGACY_STATE_DIR/nbt-aa-keyposition"
  case "$legacy_kp" in
    *'"accessory":0,'*|*'"accessory":0}'*|*'"accessory": 0,'*|*'"accessory": 0}'*|*'"accessory":0 '*|*'"accessory": 0 '*)
      legacy_power=0 ;;
    *'"accessory":1,'*|*'"accessory":1}'*|*'"accessory": 1,'*|*'"accessory": 1}'*|*'"accessory":1 '*|*'"accessory": 1 '*)
      legacy_power=1 ;;
    *)
      legacy_power=
      return 0 ;;
  esac
  case "$legacy_power" in
    0) legacy_waking=0 ;;
    1) test "$legacy_power_previous" != 0 || legacy_waking=8 ;;
  esac
  legacy_power_previous=$legacy_power
}

# Observe the existing MOST listener; starting another --trace instance would
# delete shared source/voice files. Read only new complete lines, not the whole
# growing log each second. An incomplete line is read again on the next tick.
legacy_observe_source() {
  test -r "$R/knob.log" || return 0
  set -- $(ls -ln "$R/knob.log" 2>/dev/null)
  test "$#" -ge 5 || return 0
  legacy_log_size=$5
  case "$legacy_log_size" in ''|*[!0-9]*) return 0 ;; esac
  if test "$legacy_log_pid" != "$legacy_pid" || test "$legacy_log_size" -lt "$legacy_log_offset"; then
    legacy_log_pid=$legacy_pid; legacy_log_offset=0; legacy_table=
  fi
  test "$legacy_log_size" -gt "$legacy_log_offset" || return 0
  tail -c +$((legacy_log_offset + 1)) "$R/knob.log" >"$R/audio-owner-events" 2>/dev/null || return 0
  while IFS= read -r legacy_line; do
    legacy_log_offset=$((legacy_log_offset + ${#legacy_line} + 1))
    case "$legacy_line" in
      *'[Source] table:'*)
        legacy_table=${legacy_line#*'[Source] table:'}
        legacy_table_seq=$((legacy_table_seq + 1)) ;;
    esac
  done <"$R/audio-owner-events"
}

legacy_source_lost() {
  # Only a complete, sole, unmuted stock source proves the car is awake and
  # B8 has gone. Empty/partial tables and phone/navigation interruptions defer.
  set -- $legacy_table
  test "$#" = 3 || return 1
  case "$3" in
    00) ;;
    # The key has just turned on, but the stock player is still suspended.
    # Restore B8 now, before the stock player becomes audible (state 00).
    01) test "$legacy_waking" -gt 0 && test "$legacy_power_previous" = 1 || return 1 ;;
    *) return 1 ;;
  esac
  case "$1:$2" in [0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]) ;; *) return 1 ;; esac
  legacy_stock=
  test -r "$R/audio-owner.source-before" && IFS= read -r legacy_stock <"$R/audio-owner.source-before" || return 1
  test "$legacy_stock" != 00b8 && test "$1$2" = "$legacy_stock"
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
  legacy_current=
  test -r "$LEGACY_STATE_DIR/nbt-aa-source" && IFS= read -r legacy_current <"$LEGACY_STATE_DIR/nbt-aa-source"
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
  legacy_current=
  test -r "$LEGACY_STATE_DIR/nbt-aa-source" && IFS= read -r legacy_current <"$LEGACY_STATE_DIR/nbt-aa-source"
  if test "$legacy_current" = 00b8 || ! legacy_source_valid "$legacy_current"; then
    legacy_original=none
    test -r "$R/audio-owner.source-before" && IFS= read -r legacy_original <"$R/audio-owner.source-before"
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
  if test "${legacy_cache_profile:-0}" = 1; then
    legacy_active=$legacy_cached_active
  else
    legacy_active=0
    legacy_enabled && test ! -e "$P/disabled" && legacy_active=1
  fi
  test "$legacy_retry" -le 0 || legacy_retry=$((legacy_retry - 1))
  test "$legacy_active" != 1 || legacy_sync_volume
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
      if test "$legacy_armed" = 0 && test "$legacy_fresh" = 1 && legacy_ready; then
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
  legacy_read_power
  if test "$legacy_want" = 1; then
    legacy_observe_source
    if test "$legacy_owned" = 1 && test "$legacy_table_seq" != "$legacy_table_used" && legacy_source_lost; then
      legacy_owned=0; legacy_retry=0
      echo '[LegacyAudio] B8 lost while phone remained connected; rebuilding'
    fi
  fi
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
        # A successful ACK supersedes older table evidence. Never rebuild
        # repeatedly from the same pre-build stock-source notification.
        legacy_table_used=$legacy_table_seq
        legacy_waking=0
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
  test "$legacy_waking" -le 0 || legacy_waking=$((legacy_waking - 1))
  # Disabling the profile must not abandon a connection whose remove failed.
  test "$legacy_active" = 1 || test "$legacy_pending" = 1
}

legacy_wait() {
  # Only around an actual key-off/wake cycle, watch at 100 ms intervals. Keep
  # the normal one-second heartbeat/retry cadence for ordinary playback.
  if test "$legacy_want" = 1 && { test "$legacy_power_previous" = 0 || test "$legacy_waking" -gt 0; }; then
    legacy_wait_ticks=0
    while test "$legacy_wait_ticks" -lt 10; do
      sleep 0.1
      legacy_wait_ticks=$((legacy_wait_ticks + 1))
      legacy_read_power
      if test "$legacy_waking" -gt 0; then
        legacy_observe_source
        if test "$legacy_owned" = 1 && test "$legacy_retry" = 0 &&
           test "$legacy_table_seq" != "$legacy_table_used" && legacy_source_lost; then return 0; fi
      fi
    done
  else
    sleep 1
  fi
}

legacy_lock() {
  # Never race another instance by deleting its lock. Boot's RAM filesystem
  # starts fresh; a manual deploy reclaims stale locks only after a PID check.
  mkdir "$R/audio-owner.lock" 2>/dev/null || return 1
  if echo "$$" >"$R/audio-owner.lock/pid"; then return 0; fi
  rm -r "$R/audio-owner.lock" 2>/dev/null
  return 1
}

legacy_cleanup() {
  trap - 0
  test "$legacy_pending" != 1 || legacy_release
  rm -f "$R/audio-owner.heartbeat" "$R/audio-owner.lock/pid" "$R/audio-owner-events"
  rm -r "$R/audio-owner.lock" 2>/dev/null
}

legacy_main() {
  trap '' HUP
  test -d "$R" || return 1
  legacy_lock || return 0
  legacy_init
  legacy_cache_profile=1
  legacy_cached_active=0
  legacy_enabled && test ! -e "$P/disabled" && legacy_cached_active=1
  trap legacy_cleanup 0
  trap 'exit 0' INT TERM
  while legacy_step; do legacy_wait; done
}

case "${1:-}" in
  --environment) legacy_environment ;;
  --run) legacy_main ;;
  --library|--test-library) : ;; # Shared readiness checks; no audio ownership operations.
  *) echo 'Use --environment (sourced) or --run' >&2; return 2 2>/dev/null || exit 2 ;;
esac
