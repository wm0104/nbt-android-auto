#!/bin/sh
# Opt-in CarPlay foreground controller. No PLAY, audio routing or native writes.
P=${NBT_DISPLAY_PACKAGE:-/var/opt/hmi/data/rw/NbtAndroidAutoRT}
R=${NBT_DISPLAY_RUNTIME:-/fs/ram3/nbt-aa-native}
S=${NBT_DISPLAY_STATE_DIR:-/fs/ram3}
NBT_AUDIO_PACKAGE=$P; NBT_AUDIO_RUNTIME=$R; NBT_AUDIO_STATE_DIR=$S
. "$P/audio-owner.sh" --library || exit 1

display_enabled() {
  display_prof=
  test -r "$P/display-profile" && IFS= read -r display_prof <"$P/display-profile"
  test "$display_prof" = connect
}
display_pdc_off() {
  display_pdc_line=
  test -r "$S/nbt-aa-pdc" && IFS= read -r display_pdc_line <"$S/nbt-aa-pdc" || return 1
  case "$display_pdc_line" in
    *'"PDCStatus":2,'*|*'"PDCStatus":2}'*|*'"PDCStatus": 2,'*|*'"PDCStatus": 2}'*|*'"PDCStatus" : 2,'*|*'"PDCStatus" : 2}'*)
      return 0 ;;
  esac
  return 1
}
display_alive() { legacy_service_alive; }
display_fresh() {
  if test "$display_pid" != "$legacy_pid" || test "$R/status.txt" -nt "$R/display-owner.heartbeat"; then
    display_pid=$legacy_pid; display_age=0; touch "$R/display-owner.heartbeat"
  else display_age=$((display_age + 1)); fi
  test "$display_age" -lt 8
}
display_cancel_show() {
  display_show_cur=
  test -r "$S/nbt-aa-show" && IFS= read -r display_show_cur <"$S/nbt-aa-show"
  test "$display_show_cur" != auto-display || rm -f "$S/nbt-aa-show"
}
# Only newly queued leave records at a new-connection boundary need ordering.
# CarPlay prints seconds modulo100000. Reduce first so arithmetic also fits
# the car's 32-bit shell; compare circular offsets only for this fresh batch.
display_stamp_ms() {
  display_seconds=${1%%.*}; display_fraction=${1#*.}
  case "$display_seconds" in ''|*[!0-9]*) return 1 ;; esac
  case "$display_fraction" in [0-9][0-9][0-9]) ;; *) return 1 ;; esac
  display_fraction=$(echo "$display_fraction" | sed 's/^0*//')
  echo $(( (display_seconds % 100000) * 1000 + ${display_fraction:-0} ))
}
display_save() {
  display_snap="$display_connected $display_phase $display_focus $display_stock|$display_cursor"
  test "$display_snap" != "$display_last_saved" || return 0
  { echo "$display_connected $display_phase $display_focus $display_stock"; echo "$display_cursor"; } >"$R/display-owner.state.tmp"
  mv "$R/display-owner.state.tmp" "$R/display-owner.state"
  display_last_saved=$display_snap
}
display_init() {
  display_connected=0; display_phase=idle; display_focus=0; display_cursor=
  display_pid=; display_age=0; display_wait=0; display_tries=0
  display_visible=0; display_stock=0
  display_last_saved=; display_plog_sig=
  if test -r "$R/display-owner.state"; then
    { read -r display_connected display_phase display_focus display_stock; IFS= read -r display_cursor; } <"$R/display-owner.state"
    case "$display_connected:$display_focus" in 0:0|0:1|1:0|1:1) ;; *) display_connected=0; display_focus=0 ;; esac
    case "$display_phase" in idle|pending|requesting|shown|left|failed) ;; *) display_phase=idle ;; esac
    case "$display_stock" in 0|1|2) ;; *) display_stock=0 ;; esac
    display_last_saved="$display_connected $display_phase $display_focus $display_stock|$display_cursor"
  else
    display_cursor=$(sed -n '/hold focus/p; /check: leave key/p; /verify: no hold/p' "$S/nbt-aa-plugin.log" 2>/dev/null | tail -n 1)
    case "$display_cursor" in *'hold focus 1,'*) display_focus=1 ;; esac
  fi
  touch "$R/display-owner.heartbeat"
}
display_events() {
  if test ! -r "$S/nbt-aa-plugin.log"; then
    display_plog_sig=
    return 0
  fi
  set -- $(ls -ln "$S/nbt-aa-plugin.log" 2>/dev/null)
  display_cur_sig="${5:-}:${6:-}:${7:-}:${8:-}"
  case "$display_phase" in
    pending|requesting) ;;
    *) test "$display_cur_sig" != "$display_plog_sig" || return 0 ;;
  esac
  display_plog_sig=$display_cur_sig
  sed -n '/hold focus/p; /check: leave key/p; /verify: no hold/p' "$S/nbt-aa-plugin.log" 2>/dev/null >"$R/display-owner.events"
  display_seen=0; test -n "$display_cursor" || display_seen=1
  display_last=
  while IFS= read -r display_line; do
    display_last=$display_line
    if test "$display_seen" = 0; then
      test "$display_line" != "$display_cursor" || display_seen=1
      continue
    fi
    case "$display_line" in
      *'hold focus 1,'*)
        if test "$display_connected" = 0 && test "$display_focus" = 0; then display_boundary_entered=1; fi
        display_focus=1 ;;
      *'hold focus 0,'*|*'verify: no hold'*) display_focus=0; display_visible=0 ;;
      *'check: leave key'*)
        if test "$display_connected" = 1; then
          display_phase=left; display_cancel_show
          echo '[AutoDisplay] driver left; no more automatic show for this connection'
        else
          display_boundary_leave=${display_line%% *}
          display_boundary_exit_from_page=$display_boundary_entered
        fi ;;
    esac
  done <"$R/display-owner.events"
  # The plugin's 64KB rotation truncates the whole file. Replay its newly
  # written events without comparing the plugin's full uptime with CarPlay's
  # wrapped log clock. Existing left/failed decisions remain latched.
  if test -n "$display_last"; then
    if test "$display_seen" = 0; then
      display_cursor=
      display_plog_sig=
      display_events
      return
    fi
    display_cursor=$display_last
  fi
}
display_disconnect() {
  display_previous_phase=$display_phase
  display_connected=0; display_phase=idle; display_tries=0; display_wait=0; display_visible=0
  display_cancel_show
  rm -f "$R/display-owner.request"
  if { test "$display_focus" = 1 && test ! -e "$S/nbt-aa-hidden"; } ||
     { test "$display_previous_phase" = shown && ! display_pdc_off; }; then
    display_stock=2
  fi
  echo '[AutoDisplay] phone disconnected; automatic show cancelled'
}
display_tick() {
  if test "${display_cache_profile:-0}" != 1; then
    display_enabled || { display_cancel_show; return 1; }
  fi
  display_boundary_leave=
  display_boundary_entered=0; display_boundary_exit_from_page=0
  display_events
  display_status=0; display_ready=0
  if legacy_read_status && display_alive && display_fresh; then
    display_status=1
    if test "$legacy_phone" = 1; then
      case "$display_connected:$display_phase:$display_stock" in
        0:*|*:pending:*|*:requesting:*|*:*:1|*:*:2)
          if legacy_ready && test "$legacy_kind" = carplay; then display_ready=1; fi ;;
      esac
    fi
  fi
  # Consume queued old events before arming physical presence. If the same
  # batch includes an exit after the new RECORD, honor that new choice too.
  if test "$display_status" = 1 && test "$legacy_phone" = 1; then
    display_stock=0
    if test "$display_connected" = 0; then
      display_connected=1; display_phase=pending; display_tries=0; display_wait=0; display_visible=0
      rm -f "$R/display-owner.request"
      if test -n "$display_boundary_leave" && test "$display_boundary_exit_from_page" = 1; then
        # A connecting/status page entered and left in this fresh batch is
        # an explicit new choice, whether RECORD arrived before this poll or not.
        display_phase=left
      elif test -n "$display_boundary_leave" && test "$display_ready" = 1; then
        display_record_stamp=$(sed -n 's/^[[:space:]]*\([0-9][0-9]*\.[0-9][0-9][0-9]\) airplay: RECORD$/\1/p' "$R/carplay-$legacy_session.log" | tail -n 1)
        if display_leave_time=$(display_stamp_ms "$display_boundary_leave") && display_record_time=$(display_stamp_ms "$display_record_stamp"); then
          display_delta=$((display_leave_time - display_record_time))
          test "$display_delta" -ge -50000000 || display_delta=$((display_delta + 100000000))
          test "$display_delta" -le 50000000 || display_delta=$((display_delta - 100000000))
          test "$display_delta" -lt 0 || display_phase=left
        else display_phase=left; fi
      fi
      echo "[AutoDisplay] connected; phase=$display_phase"
    fi
  fi
  if test "$display_status" = 1 && test "$legacy_phone" = 0 && test "$legacy_state" = waiting_for_phone; then
    if test "$display_connected" = 1; then display_disconnect; fi
  fi
  # Cancel an old MENU as soon as USB is present, without waiting for RECORD.
  if test "$display_status" = 1 && test "$legacy_phone" = 1; then display_stock=0; fi
  if test "$display_stock" -gt 0 && ! display_pdc_off; then display_stock=2; fi
  if test "$display_stock" -gt 0 && test "$display_ready" = 0 && test "$display_status" = 1 && display_pdc_off; then
    if test "$display_stock" = 2; then
      # This is our automatic return, not the driver's leave choice. Writing
      # kLeave here would create a late "leave key" record in a new connection.
      touch "$S/nbt-aa-hidden" "$S/nbt-aa-tuikey"
      display_stock=1
    else
      echo 01 >"$S/nbt-aa-hmi-key"
      echo '[AutoDisplay] returning to the stock menu'
      display_stock=0
    fi
  fi
  case "$display_phase" in pending|requesting) ;;
    *) display_save; return 0 ;;
  esac
  # A real key creates kLeave before the plugin logs its acknowledgement.
  # Ignore old markers from the stock page; respect a visible-page leave or
  # a marker created after our own outstanding show request.
  if test -e "$S/nbt-aa-leave" &&
     { test "$display_focus" = 1 || { test -e "$R/display-owner.request" && test "$S/nbt-aa-leave" -nt "$R/display-owner.request"; }; }; then
    display_phase=left; display_cancel_show; display_save; return 0
  fi
  if ! display_pdc_off; then
    if test "$display_phase" = requesting; then
      display_phase=pending; display_wait=0; display_tries=$((display_tries - 1)); display_cancel_show
    fi
    display_visible=0; display_save; return 0
  fi
  if test "$display_ready" != 1 || test ! -e "$S/nbt-aa-fav-done"; then
    display_visible=0; display_save; return 0
  fi
  if test "$display_focus" = 1 && test ! -e "$S/nbt-aa-hidden"; then
    display_visible=$((display_visible + 1))
    if test "$display_visible" -ge 2; then
      display_phase=shown
      echo '[AutoDisplay] CarPlay foreground confirmed; no further automatic show'
    fi
    display_save; return 0
  fi
  display_visible=0
  if test "$display_wait" -gt 0; then
    display_wait=$((display_wait - 1)); display_save; return 0
  fi
  if test "$display_tries" -ge 3; then
    display_phase=failed; display_cancel_show
    echo '[AutoDisplay] no foreground acknowledgement after three requests'
  elif test ! -e "$S/nbt-aa-show"; then
    touch "$R/display-owner.request"
    echo auto-display >"$S/nbt-aa-show"
    display_phase=requesting; display_tries=$((display_tries + 1)); display_wait=6
    echo "[AutoDisplay] show request $display_tries"
  fi
  display_save
}
display_cleanup() {
  trap - 0
  display_cancel_show
  rm -f "$R/display-owner.heartbeat"
  # This private directory was atomically created by this process. The car
  # has rm but no standalone rmdir (nor an rm option for empty directories).
  rm -r "$R/display-owner.lock"
}
display_main() {
  trap '' HUP
  display_enabled || return 0
  mkdir "$R/display-owner.lock" 2>/dev/null || return 0
  if ! echo "$$" >"$R/display-owner.lock/pid"; then rm -r "$R/display-owner.lock"; return 1; fi
  display_init
  display_cache_profile=1
  trap display_cleanup 0
  trap 'exit 0' INT TERM
  while display_tick; do sleep 1; done
}
case "${1:-}" in
  --run) display_main ;;
  --test-library) : ;;
  *) echo 'Use --run' >&2; return 2 2>/dev/null || exit 2 ;;
esac
