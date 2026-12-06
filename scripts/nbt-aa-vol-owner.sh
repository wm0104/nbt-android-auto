#!/bin/sh
# Dynamic CarPlay-only B8 volume-to-zero companion for legacy MOST 4.2 NBT.
# Watches steering-wheel volume (15/02 fkt=401) and center-console knob (15/0C fkt=C01)
# via isolated nbt_vol_watch, and writes a 1-byte attenuation (0=full .. 255=exact 0 silence)
# to /dev/shmem/nbt-cp-call offset 24 (callshm.reserved[0]) read live by nbt_carplay_dyngain.
#
# Strictly active ONLY while CarPlay is running and source is 00b8.
# Leaves stock radio / Music Collection / AUX / Bluetooth / PDC / calls completely untouched.
P=${NBT_VOL_PACKAGE:-/var/opt/hmi/data/rw/NbtAndroidAutoRT}
R=${NBT_VOL_RUNTIME:-/fs/ram3/nbt-aa-native}
VOL_STATE_DIR=${NBT_VOL_STATE_DIR:-/fs/ram3}
VOL_SHM=${NBT_VOL_SHM:-/dev/shmem/nbt-cp-call}
VOL_SHM_MIN_SIZE=${NBT_VOL_SHM_MIN_SIZE:-32832}
VOL_HOLD_DELAY_MS=${NBT_VOL_HOLD_DELAY_MS:-450}
VOL_HOLD_REPEAT_MS=${NBT_VOL_HOLD_REPEAT_MS:-85}
# Default 30-step gentle curve (pos 0=exact silence .. pos 30=100% full):
# Ultra-gentle ~0.48-0.75 dB/step on top (OEM feel alongside hardware B8), whisper tail at bottom (1/256..0).
VOL_DEFAULT_CURVE='255 254 253 251 249 246 242 238 233 227 220 213 205 196 187 177 167 156 145 134 122 110 98 86 74 62 50 38 26 13 0'

vol_load_curve() {
  vol_curve=$VOL_DEFAULT_CURVE
  if test -r "$P/vol-curve"; then
    vol_cfg=$(sed 1q "$P/vol-curve" 2>/dev/null)
    vol_ok=1
    vol_cnt=0
    for vol_v in $vol_cfg; do
      case "$vol_v" in
        ''|*[!0-9]*) vol_ok=0; break ;;
      esac
      if test "$vol_v" -lt 0 || test "$vol_v" -gt 255; then
        vol_ok=0; break
      fi
      vol_cnt=$((vol_cnt + 1))
    done
    if test "$vol_ok" = 1 && test "$vol_cnt" -ge 2; then
      vol_curve=$vol_cfg
    fi
  fi
  if test -r "$P/vol-hold-delay-ms"; then
    vol_d=$(sed 1q "$P/vol-hold-delay-ms" 2>/dev/null)
    case "$vol_d" in
      ''|*[!0-9]*) ;;
      *) VOL_HOLD_DELAY_MS=$vol_d ;;
    esac
  fi
  if test -r "$P/vol-hold-repeat-ms"; then
    vol_d=$(sed 1q "$P/vol-hold-repeat-ms" 2>/dev/null)
    case "$vol_d" in
      ''|*[!0-9]*) ;;
      *) VOL_HOLD_REPEAT_MS=$vol_d ;;
    esac
  fi
  vol_max=-1
  for vol_v in $vol_curve; do
    vol_max=$((vol_max + 1))
  done
}

vol_atten_for_pos() {
  vol_idx=0
  for vol_v in $vol_curve; do
    if test "$vol_idx" = "$1"; then
      vol_atten=$vol_v
      return 0
    fi
    vol_idx=$((vol_idx + 1))
  done
  vol_atten=0
}

vol_shm_size() {
  test -r "$VOL_SHM" && test -w "$VOL_SHM" || return 1
  set -- $(ls -ln "$VOL_SHM" 2>/dev/null)
  test "$#" -ge 5 || return 1
  case "$5" in ''|*[!0-9]*) return 1 ;; esac
  vol_size=$5
  test "$vol_size" -ge "$VOL_SHM_MIN_SIZE"
}

vol_write_atten() {
  vol_target=$1
  if test "$vol_written" = "$vol_target"; then
    return 0
  fi
  if ! vol_shm_size; then
    return 1
  fi
  vol_o1=$((vol_target / 64))
  vol_o2=$(((vol_target / 8) % 8))
  vol_o3=$((vol_target % 8))
  if test "$vol_has_print" = 1; then
    print -n "\\0${vol_o1}${vol_o2}${vol_o3}" | dd of="$VOL_SHM" bs=1 seek=24 count=1 conv=notrunc 2>/dev/null || return 1
  else
    printf "\\${vol_o1}${vol_o2}${vol_o3}" | dd of="$VOL_SHM" bs=1 seek=24 count=1 conv=notrunc 2>/dev/null || return 1
  fi
  vol_written=$vol_target
  return 0
}

vol_reset_full() {
  vol_pos=$vol_max
  vol_wheel_dir=0
  vol_wheel_t0=-1
  vol_wheel_last=-1
  if test "$vol_written" != 0 && test -n "$vol_written"; then
    vol_write_atten 0 || vol_written=
    echo "[VolOwner] reset to full volume ($1)"
  fi
}

vol_init() {
  LC_ALL=C; export LC_ALL
  if test "$(print -n '\0124' 2>/dev/null)" = T; then
    vol_has_print=1
  else
    vol_has_print=0
  fi
  vol_load_curve
  vol_pos=$vol_max
  vol_wheel_dir=0
  vol_wheel_t0=-1
  vol_wheel_last=-1
  vol_active=0
  vol_session=
  vol_written=
  vol_watch_pid=
}

# Active strictly when CarPlay is running AND B8 is the active source.
vol_check_session() {
  vol_st=; vol_ph=; vol_kd=; vol_sn=
  if test -r "$VOL_STATE_DIR/nbt-aa-state"; then
    while IFS='=' read -r vol_k vol_v; do
      case "$vol_k" in
        state) vol_st=$vol_v ;;
        phone) vol_ph=$vol_v ;;
        kind) vol_kd=$vol_v ;;
        session) vol_sn=$vol_v ;;
      esac
    done <"$VOL_STATE_DIR/nbt-aa-state"
  fi
  vol_src=$(sed 1q "$VOL_STATE_DIR/nbt-aa-source" 2>/dev/null)
  if test "$vol_st" = running && test "$vol_ph" = 1 && test "$vol_kd" = carplay && test "$vol_src" = 00b8; then
    if test "$vol_active" = 0 || test "$vol_sn" != "$vol_session"; then
      vol_session=$vol_sn
      vol_active=1
      vol_pos=$vol_max
      vol_wheel_dir=0
      vol_wheel_t0=-1
      vol_wheel_last=-1
      vol_written=
      vol_write_atten 0 || true
      echo "[VolOwner] armed for CarPlay session=$vol_session (steps=$vol_max hold=${VOL_HOLD_DELAY_MS}/${VOL_HOLD_REPEAT_MS}ms)"
    fi
    return 0
  fi
  if test "$vol_active" = 1; then
    vol_active=0
    vol_session=
    vol_reset_full "inactive state=$vol_st phone=$vol_ph kind=$vol_kd src=$vol_src"
  fi
  return 1
}

# Parse monotonic timestamp "SSS.mmm" into milliseconds without octal issues on QNX sh.
vol_parse_ts_ms() {
  vol_raw=$1
  vol_sec=${vol_raw%%.*}
  vol_ms=${vol_raw#*.}
  case "$vol_sec:$vol_ms" in
    *[!0-9:]*|:|*:|*:) return 1 ;;
  esac
  # Strip leading zeros safely (e.g. 008 -> 8, 000 -> 0)
  while case "$vol_ms" in 0[0-9]*) true ;; *) false ;; esac; do
    vol_ms=${vol_ms#0}
  done
  while case "$vol_sec" in 0[0-9]*) true ;; *) false ;; esac; do
    vol_sec=${vol_sec#0}
  done
  vol_ts=$((vol_sec * 1000 + vol_ms))
  return 0
}

vol_step() {
  vol_delta=$1
  vol_src_tag=$2
  vol_next=$((vol_pos + vol_delta))
  if test "$vol_next" -lt 0; then vol_next=0; fi
  if test "$vol_next" -gt "$vol_max"; then vol_next=$vol_max; fi
  if test "$vol_next" != "$vol_pos" || test -z "$vol_written"; then
    vol_pos=$vol_next
    vol_atten_for_pos "$vol_pos"
    if vol_write_atten "$vol_atten"; then
      echo "[VolOwner] $vol_src_tag -> pos=$vol_pos/$vol_max atten=$vol_atten"
    fi
  fi
}

# Steering wheel 15/02 fkt=401 is a held-state signal (100ms frames while pressed, 00 on release).
# Edge triggers 1 step immediately; holding past VOL_HOLD_DELAY_MS repeats every VOL_HOLD_REPEAT_MS.
vol_apply_wheel() {
  vol_dir=$1
  vol_now=$2
  vol_src_tag=$3
  if test "$vol_dir" = 0; then
    vol_wheel_dir=0
    vol_wheel_t0=-1
    vol_wheel_last=-1
    return 0
  fi
  if test "$vol_dir" != "$vol_wheel_dir" || test "$vol_wheel_t0" -lt 0; then
    vol_wheel_dir=$vol_dir
    vol_wheel_t0=$vol_now
    vol_wheel_last=$vol_now
    vol_step "$vol_dir" "$vol_src_tag"
    return 0
  fi
  vol_held=$((vol_now - vol_wheel_t0))
  vol_rep=$((vol_now - vol_wheel_last))
  if test "$vol_held" -lt 0 || test "$vol_rep" -lt 0; then
    vol_wheel_t0=$vol_now
    vol_wheel_last=$vol_now
    vol_step "$vol_dir" "$vol_src_tag"
    return 0
  fi
  if test "$vol_held" -ge "$VOL_HOLD_DELAY_MS" && test "$vol_rep" -ge "$VOL_HOLD_REPEAT_MS"; then
    vol_wheel_last=$vol_now
    vol_step "$vol_dir" "$vol_src_tag"
  fi
}

# Center console knob 15/0C fkt=C01 sends one discrete frame per detent ("01 01" left, "02 01" right).
vol_apply_knob() {
  vol_dir=$1
  vol_cnt_hex=$2
  vol_src_tag=$3
  case "$vol_cnt_hex" in
    02) vol_cnt=2 ;;
    03) vol_cnt=3 ;;
    04) vol_cnt=4 ;;
    *)  vol_cnt=1 ;;
  esac
  vol_step $((vol_dir * vol_cnt)) "$vol_src_tag"
}

vol_process_line() {
  vol_line=$1
  vol_check_session || return 0
  case "$vol_line" in
    *' 15/02 fkt=401 op=C '*' len=4: '*)
      vol_tok=${vol_line%% *}
      vol_parse_ts_ms "$vol_tok" || return 0
      vol_pay=${vol_line##*: }
      case "$vol_pay" in
        '00 00 01 01'*) vol_apply_wheel -1 "$vol_ts" 'wheel-' ;;
        '00 00 02 01'*) vol_apply_wheel  1 "$vol_ts" 'wheel+' ;;
        '00 00 00 01'*) vol_apply_wheel  0 "$vol_ts" 'wheel0' ;;
      esac
      ;;
    *' 15/0C fkt=C01 op=C '*' len=2: '*)
      vol_pay=${vol_line##*: }
      case "$vol_pay" in
        '01 '*)
          vol_b2=${vol_pay#01 }
          vol_apply_knob -1 "${vol_b2%% *}" 'knob-'
          ;;
        '02 '*)
          vol_b2=${vol_pay#02 }
          vol_apply_knob  1 "${vol_b2%% *}" 'knob+'
          ;;
      esac
      ;;
  esac
}

vol_acquire_lock() {
  mkdir "$R/vol-owner.lock" 2>/dev/null || return 1
  if echo "$$" >"$R/vol-owner.lock/pid"; then return 0; fi
  rm -r "$R/vol-owner.lock" 2>/dev/null
  return 1
}

vol_cleanup() {
  trap - 0
  vol_wp=$(sed 1q "$R/vol-watch.pid" 2>/dev/null)
  if test -n "$vol_wp"; then
    kill -TERM "$vol_wp" 2>/dev/null
    vol_w=0
    while kill -0 "$vol_wp" 2>/dev/null && test "$vol_w" -lt 10; do
      sleep 0.2 2>/dev/null || sleep 1
      vol_w=$((vol_w + 1))
    done
    kill -KILL "$vol_wp" 2>/dev/null
  fi
  vol_written=
  vol_write_atten 0 2>/dev/null || true
  rm -f "$R/vol-watch.pid" "$R/vol-owner.lock/pid"
  rm -r "$R/vol-owner.lock" 2>/dev/null
}

vol_main() {
  vol_acquire_lock || { echo '[VolOwner] already running (lock)'; exit 0; }
  vol_init
  trap vol_cleanup 0
  trap 'exit 0' INT TERM HUP
  echo "[VolOwner] started pid=$$ curve=[$vol_curve] hold=${VOL_HOLD_DELAY_MS}/${VOL_HOLD_REPEAT_MS}ms"
  while true; do
    if test ! -x "$R/nbt_vol_watch"; then
      echo '[VolOwner] missing nbt_vol_watch'
      sleep 5
      continue
    fi
    LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib \
      sh -c 'echo "$$" >"$1"; shift; exec "$@"' _ "$R/vol-watch.pid" \
      "$R/nbt_vol_watch" --trace --filter 15 --seconds 0 --fifo /fs/ram3/vol-unused.fifo 2>&1 \
    | while IFS= read -r vol_line; do
      vol_process_line "$vol_line"
    done
    rm -f "$R/vol-watch.pid"
    vol_written=
    vol_write_atten 0 2>/dev/null || true
    echo '[VolOwner] watcher exited; reset full and restarting'
    sleep 1
  done
}

case "${1:-}" in
  --run) vol_main ;;
  --test-library) : ;;
  *) echo 'Use --run or --test-library' >&2; return 2 2>/dev/null || exit 2 ;;
esac
