#!/bin/sh
# Android Auto on the original NBT: start the service from the PERSISTENT package (installed by car-aa-autostart-install.sh).
# Started by the "Android Auto" HMI plugin (libNbtAndroidAuto.so) ~15 s after the HMI loaded it, and again when the page
# is opened while the service is not running. Also usable by hand: sh /var/opt/hmi/data/rw/NbtAndroidAutoRT/boot.sh
# Hardware video path (VideoApp, car-proven 2026-11-07), iDrive controller (nbt_knob), RAM only at runtime.
# Disable the automatic start: touch /var/opt/hmi/data/rw/NbtAndroidAutoRT/disabled
P=/var/opt/hmi/data/rw/NbtAndroidAutoRT
R=/fs/ram3/nbt-aa-native
LOG=/fs/ram3/nbt-aa-boot.log
exec >> $LOG 2>&1
# Older NBT software exposes MOST 4.2; keep this car-specific override through service restarts.
if test -f $P/most-minor; then
  MOST_MINOR=`sed 1q $P/most-minor`
  case "$MOST_MINOR" in
    ''|*[!0-9]*) ;;
    *) export NBT_MOST_MINOR="$MOST_MINOR" ;;
  esac
fi
# An opt-in profile for the verified old NBT: B8 audio and steering-wheel keys.
# Source only the environment setup here; the companion starts after the service.
LEGACY_AUDIO=
if test -f "$P/audio-owner.sh"; then
  if . "$P/audio-owner.sh" --environment; then LEGACY_AUDIO=1; fi
fi
AUTO_DISPLAY=
if test -f "$P/display-owner.sh" && test "$(cat "$P/display-profile" 2>/dev/null)" = connect; then
  # Keep the native 40-second decoder guard/boot-ready marker, but let the
  # connection companion request foreground on each real phone connection.
  export NBT_AA_FAVORITE=0
  AUTO_DISPLAY=1
fi
echo "=== boot.sh `date`"
# CarPlay calls in the car's call audio (docs/CARPLAY.md): at every boot the shim is linked as natp's liba2i_client.so
# (process manager link, memory only) before the starter launches natp, which waits for the HMI. Guard: a2i-shim.trying
# is written before the link and removed once natp has run 60 s with the shim; still there at a boot (that boot did not
# get so far: a natp failing with the shim may reset the head unit), this boot goes without the shim and removes it, so
# the next one tries again. a2i-shim.off: never (a2i-shim.sh off / on).
# "Maintain Bluetooth" (iDrive's Advanced page, 2026-12-03; ticked: maintain-bt-on in the package; off by default since
# 2026-12-03, user): ticked = as before; unticked = the CarPlay-only call mode (docs/CARPLAY.md): the iPhone's calls through the car's
# own ring and call connections without Bluetooth, and the shim is not linked at all. Decided once per boot, like the
# link (natp loads its libraries at its start): /fs/ram3/nbt-cp-bt-mode says "on" or "off" for the whole boot (a
# change on the page applies after a reboot); nbt_knob and nbt_carplay read it.
if test ! -e /fs/ram3/nbt-cp-bt-mode; then
  if test -e $P/maintain-bt-on; then echo on > /fs/ram3/nbt-cp-bt-mode; else echo off > /fs/ram3/nbt-cp-bt-mode; fi
  echo "Maintain Bluetooth: `cat /fs/ram3/nbt-cp-bt-mode` for this boot"
fi
# The kill switch of the CarPlay-only call mode, without reinstalling: NBT_CP_TEL=0 in the environment (nbt_knob,
# nbt_carplay), also set from the package file cp-tel.off; Maintain Bluetooth off then behaves as on, without the shim.
if test -e $P/cp-tel.off; then export NBT_CP_TEL=0; echo "cp-tel.off: NBT_CP_TEL=0"; fi
if test "`cat /fs/ram3/nbt-cp-bt-mode`" = off; then
  echo "a2i-shim: not linked (Maintain Bluetooth off)"
elif test -e $P/a2i-shim.off; then
  echo "a2i-shim: off (a2i-shim.off)"
elif pidin -p natp arg 2>/dev/null | grep -q natp; then
  echo "a2i-shim: natp already running, not linked"
elif test -e $P/a2i-shim.trying; then
  rm -f $P/a2i-shim.trying
  echo "a2i-shim: the last boot with it did not get natp through 60 s: not linked this time"
elif test -f $P/libnbt_a2i_shim.so; then
  touch $P/a2i-shim.trying
  if ln -sP $P/libnbt_a2i_shim.so /opt/speech/lib/liba2i_client.so; then
    echo "a2i-shim: linked before natp"
    (sleep 60
     if pidin -p natp mem 2>/dev/null | grep -q nbt-a2i-real; then
       rm -f $P/a2i-shim.trying
       echo "a2i-shim: natp runs with it"
     else
       echo "a2i-shim: natp not running with it after 60 s"
     fi) &
  else
    rm -f $P/a2i-shim.trying
  fi
fi
if test -e $P/disabled; then echo 'disabled'; exit 0; fi
if test -e $R/service.lock; then echo 'service already running (lock)'; exit 0; fi
mkdir -p $R
chmod 700 $R
for f in native_service oneplus_native nbt_knob nbt_hwvideo decode_runner accessory_window fifo_http; do
  cp $P/$f $R/$f && chmod 700 $R/$f
done
# io-nme's global options as they are at boot, saved by decode_runner on its first start (2026-11-12, see
# nbt_decode_runner.c): a new boot takes a new copy
rm -f $R/nme-options.saved $R/nme-options.saved.tmp
cp $P/cert.pem $P/key.pem $P/ca.pem $R/ && chmod 600 $R/*.pem
cp /opt/mm/bin/NmeCmdLine /opt/mm/lib/cinemo/cinemo_classes.xml /opt/mm/lib/cinemo/cinemo_links.xml $R/
chmod 700 $R/NmeCmdLine
touch $R/hw.mode
# optional sharper picture: phone sends 1280x720 (touch $P/res720 to enable, rm to go back to 800x480)
rm -f $R/res720
if test -e $P/res720; then touch $R/res720; echo 'res720 on'; fi
rm -f $R/wal.args $R/shadow.path
# No gate (user 2026-11-12): the phone is taken at once, the session runs in the background and the picture stays hidden
# (/fs/ram3/nbt-aa-hidden) until the Android Auto page is opened. The old behaviour (phone only after the page was opened
# once): touch $P/gate-on ("Connect automatically" unticked in iDrive's menu; native_service looks at it before every
# connection, so this copy only matters for older native_service builds)
rm -f $R/gate.mode
if test -e $P/gate-on; then touch $R/gate.mode; echo 'gate on'; fi
# Decoder mode (2026-11-18): nbt_decoder (FFmpeg decoder, the car's video path, src/android_auto/decoder), used whenever
# it is installed, at 60 fps. touch $P/decoder.off = old picture path (Cinemo), touch $P/decoder.30fps = ask the phone for
# 30 fps, $P/decoder.args = extra arguments, $P/decoder.stale = ms without a picture before its window hides (default
# 5000). In $R, decoder.mode and decoder.60fps tell native_service and nbt_knob.
# A running nbt_decoder (decoder.pid, native_service) outlives service restarts (2026-11-24: its car stream works once per
# boot): its program file stays, a new one in the package runs after a reboot.
rm -f $R/decoder.mode $R/decoder.60fps $R/decoder.bgvideo $R/decoder.args $R/decoder.stale $R/decoder.delay $R/decoder.720
test -e $R/decoder.pid || rm -f $R/nbt_decoder
rm -f $R/decoder.hw $R/decoder.hwfail
if test -f $P/nbt_decoder -a ! -e $P/decoder.off; then
  test -e $R/decoder.pid || { cp $P/nbt_decoder $R/nbt_decoder && chmod 700 $R/nbt_decoder; }
  test -x $R/nbt_decoder && touch $R/decoder.mode
  test -e $P/decoder.30fps || touch $R/decoder.60fps
  test -e $P/decoder.bgvideo && touch $R/decoder.bgvideo   # keep decoding while the page is not on screen (as before 2026-11-25)
  test -f $P/decoder.args && cp $P/decoder.args $R/decoder.args
  test -f $P/decoder.stale && cp $P/decoder.stale $R/decoder.stale
  test -e $P/decoder.800 || touch $R/decoder.720       # full screen 1280x720, top 480 rows 1:1 (default; touch $P/decoder.800 = 800x480 stretched)
  test -e $P/decoder.sw || touch $R/decoder.hw         # the car's hardware H.264 decoder (default since 2026-11-27; $P/decoder.sw = FFmpeg on the CPU, "Use software decoder" in iDrive's menu)
  test -f $P/decoder.delay && cp $P/decoder.delay $R/decoder.delay   # seconds after "MARKER HMIReady" at boot (default 2)
  echo "video: nbt_decoder (`test -e $R/decoder.60fps && echo 60 || echo 30` fps)"
fi
# CarPlay mode (2026-11-23, docs/CARPLAY.md): with nbt_carplay installed, an iPhone gets CarPlay through the same
# decoder and window (decoder mode only). touch $P/carplay.off = Apple devices left alone, as before.
rm -f $R/nbt_carplay
if test -f $P/nbt_carplay -a ! -e $P/carplay.off -a -e $R/decoder.mode; then
  cp $P/nbt_carplay $R/nbt_carplay && chmod 700 $R/nbt_carplay && echo "CarPlay: nbt_carplay"
fi
DPI=140
if test -f $P/vid.dpi; then DPI=`sed 1q $P/vid.dpi`; fi
# picture mode (car-tested 2026-11-08), one flag file in $P, none = classic 800x300 stretched to the whole display:
#   anamorph   whole 800x480 canvas, phone told pixels are 1.6x wide, stretched to 1280 horizontally only
#   center800  whole 800x480 canvas 1:1 in the middle, black bars left/right
#   split800   whole 800x480 canvas 1:1 at the left edge, iDrive split screen visible on the right
# These modes use the full 800x480 canvas: DPI 150 by default (the 800x300 DPI of 100 would make everything tiny),
# own value in $P/mode.dpi.
# Default without any flag: anamorph ("Breitbild" in the Android Auto page, which writes split800 or anamorph);
# $P/classic restores the old 800x300 picture.
rm -f $R/center800 $R/anamorph $R/split800
MODE=anamorph
for m in split800 center800 anamorph classic; do
  if test -e $P/$m; then MODE=$m; break; fi
done
if test $MODE != classic; then
  touch $R/$MODE; DPI=150                    # 140 -> 150 (user 2026-11-09: everything a bit bigger)
  if test -f $P/mode.dpi; then DPI=`sed 1q $P/mode.dpi`; fi
fi
echo "picture mode $MODE, dpi $DPI"
cd $R
NBT_VID_DPI=$DPI NBT_VID_INSETS=0,180,0,0 LD_LIBRARY_PATH=/opt/mm/lib:/opt/mm/lib/cinemo:/lib:/usr/lib ./native_service </dev/null >$R/native.log 2>&1 &
echo "native_service started pid=$!"
if test "$LEGACY_AUDIO" = 1; then
  if cp "$P/audio-owner.sh" "$R/audio-owner.sh" && chmod 700 "$R/audio-owner.sh"; then
    # Detach from the launching shell, including when boot.sh is run over SSH.
    on -d -s sh "$R/audio-owner.sh" --run </dev/null >>"$R/audio-owner.log" 2>&1
    echo "legacy audio companion started"
  fi
fi
if test "$AUTO_DISPLAY" = 1; then
  if cp "$P/display-owner.sh" "$R/display-owner.sh" && chmod 700 "$R/display-owner.sh"; then
    on -d -s sh "$R/display-owner.sh" --run </dev/null >>"$R/display-owner.log" 2>&1
    echo "automatic CarPlay display companion started"
  fi
fi
if test "$LEGACY_AUDIO" = 1 && test -f "$P/vol-owner.sh" && test -f "$P/nbt_vol_watch" && test ! -e "$P/vol-owner.off"; then
  if cp "$P/nbt_vol_watch" "$R/nbt_vol_watch" && chmod 700 "$R/nbt_vol_watch" && cp "$P/vol-owner.sh" "$R/vol-owner.sh" && chmod 700 "$R/vol-owner.sh"; then
    on -d -s sh "$R/vol-owner.sh" --run </dev/null >>"$R/vol-owner.log" 2>&1
    echo "legacy CarPlay volume companion started"
  fi
fi

# Android Auto turn-by-turn in the instrument cluster (arrow, distance, street, road shield, lanes; nbt_cluster draws only
# while the phone guides and yields to the iDrive navigation). Disable: touch $P/cluster-off
if test -f $P/nbt_cluster -a ! -e $P/cluster-off; then
  # stop a running copy first: a running binary cannot be overwritten (car 2026-11-10: "cp: Resource busy")
  slay nbt_cluster 2>/dev/null
  sleep 1
  cp $P/nbt_cluster $R/nbt_cluster && chmod 700 $R/nbt_cluster
  (cd $R; LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib ./nbt_cluster </dev/null > /fs/ram3/nbt-cluster.log 2>&1 &)
  echo 'cluster guidance started'
fi

# Diagnostic logs on PERSISTENT storage (car 2026-11-07: after an Android Auto drop-out SSH only worked again after a
# restart, and the RAM logs were gone). Written only when the public state changes (connecting, running, draining, ...),
# so the flash sees a few small writes per session. The previous boot's set is kept as logs.prev.
L=$P/logs
rm -r $L.prev 2>/dev/null
if test -d $L; then mv $L $L.prev; fi
mkdir -p $L
# optional passive MOST trace of the cluster graphics terminal (FBlock 0x82) right after the start, when the NBT creates
# its drawing instances (touch $P/trace-most; writes $L/most-boot-82.txt, 4 minutes, observe only)
if test -e $P/trace-most -a -x $R/nbt_knob; then
  (cd $R; LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib ./nbt_knob --trace --filter 82 --seconds 240 --fifo /fs/ram3/nbt-trace-dummy.fifo > $L/most-boot-82.txt 2>&1 &)
  echo 'most boot trace started'
fi
# iDrive graphics hang recorder (2026-11-26): snapshots every 20 s from the first NVRM wait on, see gpu-watch.sh
if test ! -e $P/gpu-watch.off -a -f $P/gpu-watch.sh; then
  sh $P/gpu-watch.sh </dev/null >/dev/null 2>&1 &
fi
# optional read-only observer for the cluster investigation (touch $P/trace-cluster; writes $L/cluster-trace.txt)
if test -e $P/trace-cluster -a -f $P/cluster-trace.sh; then
  sh $P/cluster-trace.sh 3600 </dev/null >/dev/null 2>&1 &
  echo "cluster trace started pid=$!"
fi
(
  last=''
  while test -e $R/service.lock -o -z "$last"; do
    s=`cat /fs/ram3/nbt-aa-state 2>/dev/null | tr '\n' ' '`
    if test "$s" != "$last"; then
      last="$s"
      echo "`date +%T` $s" >> $L/states.txt
      cp /fs/ram3/nbt-aa-plugin.log /fs/ram3/nbt-aa-boot.log $R/native.log $L/ 2>/dev/null
      for k in capture decoder hwvideo; do
        f=`ls -t $R/$k-*.log 2>/dev/null | sed 1q`
        if test -n "$f"; then cp $f $L/$k-last.log; fi
      done
      tail -200 $R/knob.log > $L/knob-tail.log 2>/dev/null
      tail -100 /fs/ram3/nbt-cluster.log > $L/cluster-tail.log 2>/dev/null
      sloginfo 2>/dev/null | grep -e DisplayManagerScreen -e nvideocapture -e 'WindowVisible' -e 'zorder' -e 'NVRM' -e watchdog -e nme -e Nme -e NME -e udio | tail -60 > $L/slog-tail.txt
    fi
    sleep 5
  done
  echo "`date +%T` service ended" >> $L/states.txt
) </dev/null >/dev/null 2>&1 &
