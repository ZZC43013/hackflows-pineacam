"""Run on MaixCAM2 only with the selected TX wired directly to its RX."""
import argparse
import glob
import os
import select
import signal
import termios
import time
import tty
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("port", choices=["ttyS0", "ttyS2", "ttyS4"])
parser.add_argument("--pause-video", action="store_true")
args = parser.parse_args()
path = "/dev/" + args.port
if args.port in Path("/sys/class/tty/console/active").read_text().split():
    raise SystemExit("Active console")
owners = {int(f.split("/")[2]) for f in glob.glob("/proc/[0-9]*/fd/*")
          if os.path.realpath(f) == path}
paused = None
failed = False
try:
    if owners:
        pid = next(iter(owners))
        if not (args.pause_video and args.port == "ttyS4" and len(owners) == 1
                and b"/maixapp/apps/pineacam-webrtc/main.py" in
                Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
                and "State:\tT" not in Path(f"/proc/{pid}/status").read_text()):
            raise SystemExit(f"Busy: {owners}")
        os.kill(pid, signal.SIGSTOP)
        paused = pid
        time.sleep(0.05)
    with open(path, "r+b", buffering=0, opener=lambda p, f: os.open(
            p, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)) as device:
        fd = device.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setraw(fd, termios.TCSANOW)
            config = termios.tcgetattr(fd)
            config[2] = (config[2] | termios.CLOCAL | termios.CREAD) & ~termios.CRTSCTS
            config[4] = config[5] = termios.B115200
            termios.tcsetattr(fd, termios.TCSANOW, config)
            termios.tcflush(fd, termios.TCIFLUSH)
            for index in range(5):
                data = bytes([0, 255, 85, 170]) + os.urandom(60)
                if os.write(fd, data) != len(data):
                    raise IOError("Short write")
                received = bytearray()
                end = time.monotonic() + 0.4
                while len(received) < len(data) and select.select(
                        [fd], [], [], max(0, end - time.monotonic()))[0]:
                    received.extend(os.read(fd, 256))
                print(path, index+1, "TX", len(data), "RX", len(received),
                      "match", received == data)
                if received != data:
                    failed = True
                    break
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)
finally:
    if paused:
        os.kill(paused, signal.SIGCONT)
        print("Video resumed")
raise SystemExit(int(failed))
