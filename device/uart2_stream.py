"""Stream UART2 through an SSH channel. Run this file on the camera via ssh."""
import glob, os, select, sys, termios, tty, fcntl

port = '/dev/ttyS2'
if any(os.path.realpath(f) == port for f in glob.glob('/proc/[0-9]*/fd/*')):
    sys.exit('UART2 busy')
fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
old = termios.tcgetattr(fd)
try:
    fcntl.ioctl(fd, termios.TIOCEXCL)
    tty.setraw(fd, termios.TCSANOW)
    opts = termios.tcgetattr(fd)
    opts[2] = (opts[2] | termios.CLOCAL | termios.CREAD) & ~termios.CRTSCTS
    opts[4] = opts[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, opts)
    print('READY', flush=True)
    pending = b''
    while True:
        readable, _, _ = select.select([fd, 0], [], [])
        if fd in readable:
            data = os.read(fd, 4096)
            if not data:
                break
            print('RX', data.hex(), flush=True)
        if 0 in readable:
            chunk = os.read(0, 4096)
            if not chunk:
                break
            pending += chunk
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                buf = bytes.fromhex(line.decode())
                while buf:
                    select.select([], [fd], [])
                    n = os.write(fd, buf)
                    print('TX', buf[:n].hex(), flush=True)
                    buf = buf[n:]
finally:
    termios.tcsetattr(fd, termios.TCSANOW, old)
    os.close(fd)
