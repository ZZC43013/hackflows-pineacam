#!/usr/bin/env python3
"""Authenticated, profile-gated LAN IO service for MaixCAM2."""

import base64
import binascii
import ctypes
import glob
import hmac
import json
import os
import re
import select
import signal
import struct
import termios
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

HOST = os.environ.get("HACKFLOWS_IO_HOST", "0.0.0.0")
PORT = int(os.environ.get("HACKFLOWS_IO_PORT", "8002"))
TOKEN_FILE = os.environ.get(
    "HACKFLOWS_IO_TOKEN_FILE",
    "/maixapp/modelbest/run/hackflows-io.token",
)
PROFILE_FILE = os.environ.get(
    "HACKFLOWS_IO_PROFILE_FILE",
    "/maixapp/modelbest/run/hackflows-io-profile.json",
)
SERVICE = "hackflows.cam-io"
VERSION = 2
MAX_BODY = 4096
MAX_TRANSFER = 4096
MAX_READ = 4096
SESSION_ID = str(uuid.uuid4())
SEQUENCE = 0
SEQUENCE_LOCK = threading.Lock()
RESOURCE_LOCK = threading.Lock()


def load_token():
    token = os.environ.get("HACKFLOWS_IO_TOKEN", "").strip()
    if not token:
        try:
            with open(TOKEN_FILE, "r") as token_file:
                token = token_file.read().strip()
        except OSError as exc:
            raise RuntimeError("Configure HACKFLOWS_IO_TOKEN or the token file") from exc
    if len(token) < 32:
        raise RuntimeError("IO service token must contain at least 32 characters")
    return token


def load_profile():
    try:
        with open(PROFILE_FILE, "r") as profile_file:
            profile = json.load(profile_file)
    except OSError:
        return {}
    except (TypeError, ValueError) as exc:
        raise RuntimeError("IO profile must be valid JSON") from exc
    if not isinstance(profile, dict):
        raise RuntimeError("IO profile must be a JSON object")
    return profile


TOKEN = load_token()
PROFILE = load_profile()


def envelope(request_id, data=None, error=None):
    global SEQUENCE
    with SEQUENCE_LOCK:
        SEQUENCE += 1
        sequence = SEQUENCE
    result = {
        "v": VERSION,
        "service": SERVICE,
        "source": "live",
        "session_id": SESSION_ID,
        "seq": sequence,
        "ts_ms": int(time.time() * 1000),
        "request_id": request_id,
    }
    if error is not None:
        result["error"] = error
    else:
        result["data"] = data
    return result


def error_message(code, message, status=503, result=None):
    body = {"code": code, "message": message}
    if result is not None:
        body["result"] = result
    return status, body


def profile_section(name):
    section = PROFILE.get(name, {})
    return section if isinstance(section, dict) else {}


def pin_capabilities():
    try:
        from maix import gpio, pinmap

        functions = [str(item) for item in pinmap.get_pin_functions("A6")]
        current = str(pinmap.get_pin_function("A6"))
        getattr(gpio.Mode, "OUT")
        return {
            "pin": "A6",
            "label": "onboard_system_status_led",
            "gpio_function": "GPIOA6",
            "functions": functions,
            "current_function": current,
            "write_allowed": True,
            "limits": {"logic_voltage_v": 3.3, "scope": "onboard LED only"},
        }
    except Exception as exc:
        return {
            "pin": "A6",
            "label": "onboard_system_status_led",
            "write_allowed": False,
            "reason": str(exc),
        }


def set_status_led(level):
    global LED, OLD_PIN_FUNCTION
    from maix import err, gpio, pinmap

    with LED_LOCK:
        if LED is None:
            OLD_PIN_FUNCTION = pinmap.get_pin_function("A6")
            err.check_raise(pinmap.set_pin_function("A6", "GPIOA6"), "Cannot map A6 to GPIO")
            LED = gpio.GPIO("GPIOA6", gpio.Mode.OUT)
        LED.value(level)
        readback = int(LED.value())
    return {"pin": "A6", "level": readback, "verified": readback == level}


def restore_pin_function():
    if OLD_PIN_FUNCTION is None:
        return
    from maix import err, pinmap

    err.check_raise(
        pinmap.set_pin_function("A6", OLD_PIN_FUNCTION),
        "Cannot restore A6 pin function",
    )


LED = None
LED_LOCK = threading.Lock()
OLD_PIN_FUNCTION = None


def uart_inventory():
    try:
        from maix import uart

        devices = uart.list_devices()
        api_available = True
    except Exception:
        devices = []
        api_available = False
    return devices, api_available


def bus_capabilities():
    from maix import i2c, pinmap

    pins = []
    pinmap_errors = []
    for pin in pinmap.get_pins():
        try:
            functions = [str(item) for item in pinmap.get_pin_functions(pin)]
            current_function = str(pinmap.get_pin_function(pin))
        except Exception as exc:
            pinmap_errors.append({"pin": str(pin), "reason": str(exc)})
            continue
        bus_functions = [
            item for item in functions
            if any(kind in item.upper() for kind in ("UART", "I2C", "SPI", "PWM"))
        ]
        if bus_functions:
            pins.append({
                "pin": pin,
                "functions": bus_functions,
                "current_function": current_function,
            })

    uart_devices, uart_api = uart_inventory()
    configured_uart = {
        name: {
            "device": item.get("device"),
            "control_enabled": bool(item.get("control_enabled")),
            "tx_allowed": bool(item.get("tx_allowed")),
        }
        for name, item in profile_section("uart").items()
        if isinstance(item, dict)
    }
    configured_spi = {
        name: {"device": item.get("device"), "control_enabled": bool(item.get("control_enabled"))}
        for name, item in profile_section("spi").items()
        if isinstance(item, dict)
    }
    try:
        import maix.pwm  # noqa: F401
        pwm_api_available = True
    except Exception:
        pwm_api_available = False

    return {
        "uart": {
            "api_available": uart_api,
            "devices": uart_devices,
            "profiles": configured_uart,
            "physical_connector_map_verified": False,
            "documented_connector": {"connector": "1.25mm 6-pin", "uart": "UART4", "tx": "A21", "rx": "A22", "io_voltage_v": 3.3},
            "control_enabled": any(item["control_enabled"] for item in configured_uart.values()),
            "reserved": {"UART4": ["A21", "A22", "/dev/ttyS4"], "owner": "Maix Comm Protocol"},
        },
        "i2c": {
            "api_available": True,
            "buses": i2c.list_devices(),
            "documented_connector": {"connector": "1.25mm 6-pin", "bus": 6, "sda": "A0", "scl": "A1", "io_voltage_v": 3.3},
            "scan_performed": False,
            "physical_peripheral_verified": False,
            "control_enabled": False,
        },
        "spi": {
            "api_available": True,
            "devices": sorted(glob.glob("/dev/spidev*")),
            "profiles": configured_spi,
            "physical_connector_map_verified": False,
            "control_enabled": any(item["control_enabled"] for item in configured_spi.values()),
        },
        "gpio": [pin_capabilities()],
        "pwm": {
            "api_available": pwm_api_available,
            "profiles": {
                name: {"pin": item.get("pin"), "control_enabled": bool(item.get("control_enabled"))}
                for name, item in profile_section("pwm").items()
                if isinstance(item, dict)
            },
            "control_enabled": False,
            "reason": "PWM API and pin/channel mapping require MaixPy 4.12.6 verification",
        },
        "bus_pin_functions": pins,
        "pinmap_errors": pinmap_errors,
        "profile_file": PROFILE_FILE,
        "profile_loaded": bool(PROFILE),
        "j3": {"mode": "listen_only", "transmit_allowed": False},
    }


def require_profile(section, name):
    item = profile_section(section).get(name)
    if not isinstance(item, dict) or not item.get("control_enabled"):
        raise RuntimeError(f"{section} profile {name} is not enabled")
    return item


def serial_speed(value):
    speeds = {
        9600: termios.B9600,
        19200: termios.B19200,
        38400: termios.B38400,
        57600: termios.B57600,
        115200: termios.B115200,
    }
    rate = int(value)
    if rate not in speeds:
        raise ValueError("baudrate must be one of 9600, 19200, 38400, 57600, 115200")
    return speeds[rate]


def open_uart(profile):
    import os as _os

    device = str(profile.get("device", ""))
    if not re.fullmatch(r"/dev/ttyS[0-5]", device) or device == "/dev/ttyS4":
        raise RuntimeError("UART device is outside the approved non-reserved ttyS0..ttyS5 range")
    fd = _os.open(device, _os.O_RDWR | _os.O_NOCTTY | _os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = termios.CLOCAL | termios.CREAD
    attrs[3] = 0
    attrs[4] = serial_speed(profile.get("baudrate", 115200))
    attrs[5] = attrs[4]
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def read_uart(name, max_bytes, timeout_ms):
    profile = require_profile("uart", name)
    limit = max(1, min(int(max_bytes), MAX_READ))
    timeout = max(0, min(int(timeout_ms), 1000)) / 1000
    with RESOURCE_LOCK:
        fd = open_uart(profile)
        try:
            ready, _, _ = select.select([fd], [], [], timeout)
            raw = os.read(fd, limit) if ready else b""
        finally:
            os.close(fd)
    return {
        "port": name,
        "device": profile["device"],
        "bytes_read": len(raw),
        "hex": raw.hex(),
        "base64": base64.b64encode(raw).decode("ascii"),
        "timestamp_ms": int(time.time() * 1000),
    }


def write_uart(name, raw):
    profile = require_profile("uart", name)
    if not profile.get("tx_allowed"):
        raise RuntimeError(f"UART profile {name} does not allow transmit")
    with RESOURCE_LOCK:
        fd = open_uart(profile)
        try:
            written = os.write(fd, raw)
        finally:
            os.close(fd)
    return {"port": name, "device": profile["device"], "bytes_written": written, "hex": raw[:written].hex()}


def spi_ioctl_request(size, direction, number):
    return (direction << 30) | (size << 16) | (ord("k") << 8) | number


def spi_transfer(name, raw, speed_hz, mode):
    profile = require_profile("spi", name)
    if profile.get("device", "") not in glob.glob("/dev/spidev*"):
        raise RuntimeError("SPI device is not present")
    if mode not in (0, 1, 2, 3):
        raise ValueError("SPI mode must be 0, 1, 2, or 3")
    max_speed = int(profile.get("max_speed_hz", 1000000))
    speed = max(1, min(int(speed_hz), max_speed))
    tx = ctypes.create_string_buffer(raw)
    rx = ctypes.create_string_buffer(len(raw))
    transfer = struct.pack("@QQIIII", ctypes.addressof(tx), ctypes.addressof(rx), len(raw), speed, 0, 0)
    with RESOURCE_LOCK:
        fd = os.open(profile["device"], os.O_RDWR)
        try:
            fcntl = __import__("fcntl")
            fcntl.ioctl(fd, spi_ioctl_request(1, 1, 1), bytes([mode]))
            fcntl.ioctl(fd, spi_ioctl_request(4, 1, 4), struct.pack("I", speed))
            fcntl.ioctl(fd, spi_ioctl_request(32, 1, 0), transfer)
            received = rx.raw
        finally:
            os.close(fd)
    return {
        "device": name,
        "path": profile["device"],
        "bytes": len(raw),
        "tx_hex": raw.hex(),
        "rx_hex": received.hex(),
        "mode": mode,
        "speed_hz": speed,
    }


def parse_hex_or_base64(body):
    if isinstance(body.get("hex"), str):
        try:
            raw = bytes.fromhex(body["hex"])
        except ValueError as exc:
            raise ValueError("hex must contain an even number of hexadecimal characters") from exc
    elif isinstance(body.get("base64"), str):
        try:
            raw = base64.b64decode(body["base64"], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("base64 payload is invalid") from exc
    else:
        raise ValueError("provide hex or base64 payload")
    if not raw or len(raw) > MAX_TRANSFER:
        raise ValueError(f"payload must contain 1..{MAX_TRANSFER} bytes")
    return raw


class Handler(BaseHTTPRequestHandler):
    server_version = "HackflowsCamIO/2"

    def log_message(self, fmt, *args):
        print("cam-io", self.command, self.path.split("?", 1)[0], self.log_date_time_string())

    def send_json(self, status, body):
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def authorized(self):
        supplied = self.headers.get("Authorization", "")
        prefix = "Bearer "
        return supplied.startswith(prefix) and hmac.compare_digest(supplied[len(prefix):].strip(), TOKEN)

    def body_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_BODY:
            raise ValueError(f"Request body must be between 1 and {MAX_BODY} bytes")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("Request body must be a JSON object")
        return body

    def reply_error(self, request_id, exc, code="io_unavailable", status=503):
        self.send_json(status, envelope(request_id, error={"code": code, "message": str(exc)}))

    def do_GET(self):
        request_id = self.headers.get("X-Request-ID", str(uuid.uuid4()))[:100]
        if not self.authorized():
            self.send_json(401, envelope(request_id, error={"code": "unauthorized", "message": "Bearer token required"}))
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/v1/health":
            self.send_json(200, envelope(request_id, data={"status": "ok", "device": "MaixCAM2", "backend": "MaixPy"}))
        elif parsed.path == "/api/v1/capabilities":
            try:
                self.send_json(200, envelope(request_id, data=bus_capabilities()))
            except Exception as exc:
                self.reply_error(request_id, exc, "capabilities_unavailable")
        else:
            match = re.fullmatch(r"/api/v1/uart/([A-Za-z0-9_.-]+)/read", parsed.path)
            if not match:
                self.send_json(404, envelope(request_id, error={"code": "not_found", "message": "Unknown endpoint"}))
                return
            query = parse_qs(parsed.query)
            try:
                result = read_uart(match.group(1), query.get("max_bytes", [MAX_READ])[0], query.get("timeout_ms", [100])[0])
                self.send_json(200, envelope(request_id, data=result))
            except ValueError as exc:
                self.reply_error(request_id, exc, "invalid_request", 400)
            except Exception as exc:
                self.reply_error(request_id, exc, "uart_unavailable")

    def do_POST(self):
        request_id = self.headers.get("X-Request-ID", str(uuid.uuid4()))[:100]
        if not self.authorized():
            self.send_json(401, envelope(request_id, error={"code": "unauthorized", "message": "Bearer token required"}))
            return
        parsed = urlparse(self.path)
        try:
            body = self.body_json()
            if parsed.path == "/api/v1/gpio/A6":
                level = body.get("level")
                if type(level) is not int or level not in (0, 1):
                    raise ValueError("level must be integer 0 or 1")
                result = set_status_led(level)
                if not result["verified"]:
                    status, error = error_message("readback_mismatch", "GPIO output did not match requested level", 502, result)
                    self.send_json(status, envelope(request_id, error=error))
                else:
                    self.send_json(200, envelope(request_id, data=result))
                return
            uart_match = re.fullmatch(r"/api/v1/uart/([A-Za-z0-9_.-]+)/write", parsed.path)
            if uart_match:
                result = write_uart(uart_match.group(1), parse_hex_or_base64(body))
                self.send_json(200, envelope(request_id, data=result))
                return
            spi_match = re.fullmatch(r"/api/v1/spi/([A-Za-z0-9_.-]+)/transfer", parsed.path)
            if spi_match:
                result = spi_transfer(
                    spi_match.group(1),
                    parse_hex_or_base64(body),
                    body.get("speed_hz", 1000000),
                    body.get("mode", 0),
                )
                self.send_json(200, envelope(request_id, data=result))
                return
            pwm_match = re.fullmatch(r"/api/v1/pwm/([A-Za-z0-9_.-]+)", parsed.path)
            if pwm_match:
                raise RuntimeError("PWM API and pin/channel mapping are not verified on this MaixPy build")
            self.send_json(404, envelope(request_id, error={"code": "not_found", "message": "Unknown endpoint"}))
        except ValueError as exc:
            self.reply_error(request_id, exc, "invalid_request", 400)
        except Exception as exc:
            self.reply_error(request_id, exc)


def request_stop(signum, frame):
    raise KeyboardInterrupt()


if __name__ == "__main__":
    server = HTTPServer((HOST, PORT), Handler)
    signal.signal(signal.SIGTERM, request_stop)
    print("Hackflows CAM IO service listening on %s:%d" % (HOST, PORT))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Hackflows CAM IO service stopped")
    finally:
        server.server_close()
        try:
            restore_pin_function()
        except Exception as exc:
            print("Could not restore A6 pin function:", exc)
