"""Minimal PineaCAM camera owner for the Hackflows workbench.

The camera is handed to MaixPy WebRTC and is not read by this process after
bind_camera(). Stop SongBan/O5 Harness before starting this app.
"""

import os
import time

from maix import camera, image, webrtc

BUSY_FILE = "/maixapp/modelbest/run/busy"
BUSY_PREFIX = "hackflows-pineacam-webrtc:"
APP_PATH = "/maixapp/apps/pineacam-webrtc/main.py"
WIDTH = 640
HEIGHT = 480


def read_app_pids():
    pids = []
    try:
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open("/proc/" + name + "/cmdline", "rb") as f:
                    cmdline = f.read().replace(b"\0", b" ").decode(errors="replace")
                if APP_PATH in cmdline:
                    pids.append(int(name))
            except Exception:
                pass
    except Exception:
        pass
    return pids


def claim_busy():
    owner = str(os.getpid())
    try:
        with open(BUSY_FILE, "x") as f:
            f.write(BUSY_PREFIX + owner + "\n")
        return
    except FileExistsError:
        pass

    try:
        with open(BUSY_FILE, "r") as f:
            current = f.read().strip()
    except Exception as exc:
        raise RuntimeError("Cannot read CAM ownership marker") from exc

    app_pids = read_app_pids()
    if current.startswith(BUSY_PREFIX):
        try:
            old_pid = int(current[len(BUSY_PREFIX):])
        except ValueError:
            old_pid = -1
        if old_pid in app_pids:
            raise RuntimeError("CAM is already owned by process " + str(old_pid))
        # Only remove this app's marker after confirming its recorded process ended.
        if old_pid > 0:
            try:
                os.kill(old_pid, 0)
                raise RuntimeError("CAM marker PID is still running")
            except ProcessLookupError:
                pass
            except PermissionError:
                raise RuntimeError("Cannot verify CAM marker process")
        elif app_pids:
            raise RuntimeError("CAM app is running without a valid ownership marker")
    elif current == "hackflows-pineacam-webrtc":
        if app_pids:
            raise RuntimeError("CAM app is already running")
        # Recover the legacy marker left by this app before it recorded a PID.
    else:
        raise RuntimeError("CAM is busy; refusing to replace another app's marker")

    os.remove(BUSY_FILE)
    with open(BUSY_FILE, "x") as f:
        f.write(BUSY_PREFIX + owner + "\n")


def clear_busy():
    try:
        with open(BUSY_FILE, "r") as f:
            current = f.read()
        if current == BUSY_PREFIX + str(os.getpid()) + "\n":
            os.remove(BUSY_FILE)
    except Exception as exc:
        print("CAM busy marker cleanup failed:", exc)


def main():
    claim_busy()
    server = None
    try:
        # WebRTC owns this camera for the lifetime of the stream.
        cam = camera.Camera(WIDTH, HEIGHT, image.Format.FMT_YVU420SP)
        server = webrtc.WebRTC()
        server.bind_camera(cam)
        server.start()
        print("Hackflows CAM WebRTC started")
        print("CAM_URL=" + str(server.get_url()))
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Hackflows CAM WebRTC stopped")
    finally:
        try:
            if server is not None:
                server.stop()
        finally:
            clear_busy()


if __name__ == "__main__":
    main()
