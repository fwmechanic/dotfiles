#!/usr/bin/env python3
"""Screen recorder for COSMIC/Wayland.

xdg-desktop-portal ScreenCast -> PipeWire -> 1920x1080 @30 h264 (CRF 23) + mic, MKV.

Not normally run by hand: ~/.local/bin/rec starts and stops it (Ctrl+Alt+R).
Feedback is audible, never visual, because anything on screen lands in the video.
"""

import argparse
import datetime
import itertools
import os
import pathlib
import subprocess
import sys
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

STATE = pathlib.Path(
    os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state"))
) / "rec"
TOKEN_FILE = STATE / "restore-token"
PID_FILE = STATE / "pid"
ROLLING_FILE = STATE / "rolling"
LAST_FILE = STATE / "last"
SOUNDS = "/usr/share/sounds/freedesktop/stereo"

# Portal enums
MONITOR = 1
CURSOR_EMBEDDED = 2
PERSIST_UNTIL_REVOKED = 2

_counter = itertools.count()

# `rec` plays the first blip (~0.3s) just before launching this process. When no
# picker is needed the handshake is quick, so hold the second blip back far
# enough that the two never merge into one sound.
_STARTED = time.monotonic()
MIN_BLIP_GAP = 0.6


def log(msg):
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def cue(name):
    """Audible feedback. Goes to the default sink (headphones), not the screen."""
    subprocess.Popen(
        ["paplay", f"{SOUNDS}/{name}.oga"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class Portal:
    """Minimal xdg-desktop-portal ScreenCast client."""

    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.unique = self.bus.get_unique_name()[1:].replace(".", "_")
        self.session = None

    def _request(self, method, build_params, timeout_s=120):
        """Call a ScreenCast method and wait for its Request::Response signal."""
        token = f"rec{os.getpid()}_{next(_counter)}"
        path = f"/org/freedesktop/portal/desktop/request/{self.unique}/{token}"
        loop = GLib.MainLoop()
        out = {}

        def on_response(_conn, _sender, _obj, _iface, _signal, params):
            out["code"], out["results"] = params.unpack()
            loop.quit()

        sub = self.bus.signal_subscribe(
            "org.freedesktop.portal.Desktop",
            "org.freedesktop.portal.Request",
            "Response",
            path,
            None,
            Gio.DBusSignalFlags.NONE,
            on_response,
        )
        GLib.timeout_add_seconds(timeout_s, lambda: (loop.quit(), False)[1])
        self.bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.ScreenCast",
            method,
            build_params(token),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )
        loop.run()
        self.bus.signal_unsubscribe(sub)
        if "code" not in out:
            raise TimeoutError(f"{method}: no response within {timeout_s}s")
        return out["code"], out["results"]

    def create_session(self):
        code, results = self._request(
            "CreateSession",
            lambda t: GLib.Variant(
                "(a{sv})",
                (
                    {
                        "handle_token": GLib.Variant("s", t),
                        "session_handle_token": GLib.Variant("s", f"recs{os.getpid()}"),
                    },
                ),
            ),
        )
        if code != 0:
            raise RuntimeError(f"CreateSession refused (code {code})")
        self.session = results["session_handle"]

    def select_sources(self):
        restore = None
        if TOKEN_FILE.exists():
            restore = TOKEN_FILE.read_text().strip() or None

        def build(t):
            opts = {
                "handle_token": GLib.Variant("s", t),
                "types": GLib.Variant("u", MONITOR),
                "multiple": GLib.Variant("b", False),
                "cursor_mode": GLib.Variant("u", CURSOR_EMBEDDED),
                "persist_mode": GLib.Variant("u", PERSIST_UNTIL_REVOKED),
            }
            if restore:
                opts["restore_token"] = GLib.Variant("s", restore)
            return GLib.Variant("(oa{sv})", (self.session, opts))

        code, _ = self._request("SelectSources", build)
        if code != 0:
            raise RuntimeError("source selection cancelled")

    def start(self):
        code, results = self._request(
            "Start",
            lambda t: GLib.Variant(
                "(osa{sv})",
                (self.session, "", {"handle_token": GLib.Variant("s", t)}),
            ),
        )
        if code != 0:
            raise RuntimeError("capture cancelled at the picker")
        token = results.get("restore_token")
        if token:
            STATE.mkdir(parents=True, exist_ok=True)
            TOKEN_FILE.write_text(token)
            log("saved restore token (no picker next time)")
        streams = results.get("streams") or []
        if not streams:
            raise RuntimeError("portal returned no streams")
        return streams[0][0]  # pipewire node id

    def open_remote(self):
        res, fds = self.bus.call_with_unix_fd_list_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.ScreenCast",
            "OpenPipeWireRemote",
            GLib.Variant("(oa{sv})", (self.session, {})),
            GLib.VariantType("(h)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )
        return fds.steal_fds()[res.unpack()[0]]

    def close(self):
        if not self.session:
            return
        try:
            self.bus.call_sync(
                "org.freedesktop.portal.Desktop",
                self.session,
                "org.freedesktop.portal.Session",
                "Close",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
        except GLib.Error:
            pass


def build_pipeline(fd, node, outfile, fps, crf, preset):
    # videorate pins a constant frame rate (the old SSR files drifted to 30.30).
    # videoconvertscale does the 4K->1080p in one step; at an exact 2:1 ratio
    # bilinear is a clean box average, which is kinder to text than lanczos.
    desc = (
        f"pipewiresrc fd={fd} path={node} do-timestamp=true keepalive-time=1000 "
        f"! videorate ! video/x-raw,framerate={fps}/1 "
        f"! videoconvertscale ! video/x-raw,width=1920,height=1080,format=I420 "
        f"! x264enc pass=qual quantizer={crf} speed-preset={preset} key-int-max={fps * 2} "
        f"! queue max-size-buffers=0 max-size-bytes=0 max-size-time=3000000000 ! mux. "
        f"pulsesrc ! audioconvert ! audioresample ! audio/x-raw,channels=2,rate=48000 "
        f"! vorbisenc quality=0.4 "
        f"! queue max-size-buffers=0 max-size-bytes=0 max-size-time=3000000000 ! mux. "
        f'matroskamux name=mux ! filesink location="{outfile}"'
    )
    log(f"pipeline: {desc}")
    return Gst.parse_launch(desc)


def arm(portal, args):
    """Everything before the first captured frame: portal handshake, output
    name, pre-roll. Returns (pipewire node, pipewire fd, output path)."""
    portal.create_session()
    portal.select_sources()
    node = portal.start()
    fd = portal.open_remote()

    # Second blip: the picker (if one appeared) is behind you; pre-roll starts.
    time.sleep(max(0.0, MIN_BLIP_GAP - (time.monotonic() - _STARTED)))
    cue("message")
    log("portal ready")

    outdir = pathlib.Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    outfile = outdir / f"{stamp}_rec.mkv"
    if outfile.exists():
        outfile = outdir / f"{datetime.datetime.now():%Y%m%d_%H%M%S}_rec.mkv"

    if args.preroll > 0:
        log(f"pre-roll {args.preroll}s")
        time.sleep(max(0, args.preroll - 1))
    cue("camera-shutter")
    time.sleep(0.7)  # let the cue finish so the mic never hears it
    return node, fd, outfile


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preroll", type=int, default=3, help="seconds before capture starts")
    ap.add_argument("--outdir", default=os.path.expanduser("~/Videos"))
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--crf", type=int, default=23)
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--max-minutes", type=int, default=60, help="safety stop")
    args = ap.parse_args()

    STATE.mkdir(parents=True, exist_ok=True)
    # Claim the slot before the portal handshake, so a second Ctrl+Alt+R during
    # the picker or the pre-roll stops this one instead of starting a rival.
    PID_FILE.write_text(str(os.getpid()))
    Gst.init(None)

    portal = Portal()
    try:
        node, fd, outfile = arm(portal, args)
    except KeyboardInterrupt:
        # A second Ctrl+Alt+R while arming. SIGINT surfaces as KeyboardInterrupt
        # from both the portal's main loop and the pre-roll sleep.
        log("aborted before recording; no file written")
        cue("bell")
        portal.close()
        return 130
    except Exception as e:
        log(f"ERROR: {e}")
        cue("bell")
        portal.close()
        return 1

    pipeline = build_pipeline(fd, node, outfile, args.fps, args.crf, args.preset)
    loop = GLib.MainLoop()
    state = {"stopping": False, "rc": 0}

    def finish():
        pipeline.set_state(Gst.State.NULL)
        loop.quit()
        return False

    def stop(*_):
        if state["stopping"]:
            return True
        state["stopping"] = True
        log("stopping: sending EOS")
        pipeline.send_event(Gst.Event.new_eos())
        GLib.timeout_add_seconds(8, finish)  # don't hang if EOS is swallowed
        return True

    def on_message(_bus, message):
        t = message.type
        if t == Gst.MessageType.EOS:
            log("EOS received, file finalized")
            finish()
        elif t == Gst.MessageType.ERROR:
            err, dbg = message.parse_error()
            log(f"ERROR: {err} | {dbg}")
            state["rc"] = 1
            finish()
        return True

    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message)

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 2, stop)   # SIGINT
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 15, stop)  # SIGTERM
    GLib.timeout_add_seconds(args.max_minutes * 60, stop)

    if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
        log("ERROR: pipeline failed to start")
        cue("bell")
        portal.close()
        return 1

    ROLLING_FILE.write_text(str(outfile))
    LAST_FILE.write_text(str(outfile))
    started = time.time()
    log(f"RECORDING -> {outfile}")

    try:
        loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
        portal.close()

    dur = int(time.time() - started)
    size = outfile.stat().st_size if outfile.exists() else 0
    log(f"stopped after {dur // 60}m{dur % 60:02d}s, {size / 1_000_000:.0f} MB")
    cue("complete" if state["rc"] == 0 else "bell")
    return state["rc"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        PID_FILE.unlink(missing_ok=True)
        ROLLING_FILE.unlink(missing_ok=True)
