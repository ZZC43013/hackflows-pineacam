"""Local UART2 monitor. Start with python uart2_lan.py <camera-ip>"""
import base64, collections, getpass, ipaddress, json, paramiko, pathlib, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

root = pathlib.Path(__file__).resolve().parent
host = str(ipaddress.IPv4Address(sys.argv[1]))
local = '127.0.0.1:3457'
script = base64.b64encode((root.parent/'device'/'uart2_stream.py').read_bytes()).decode()
password = getpass.getpass("SSH password: ") if sys.stdin.isatty() else sys.stdin.readline().strip()
remote = "python3 -u -c \"import base64;exec(base64.b64decode('"+script+"'))\""
events = collections.deque(maxlen=2048)
lock = threading.Lock()
channel = None
seq = rx = tx = 0

def pump():
    global channel, seq, rx, tx
    while True:
        client = paramiko.SSHClient()
        try:
            client.load_system_host_keys(str(pathlib.Path.home()/'.ssh'/'known_hosts'))
            client.connect(host, username='root', password=password, timeout=5,
                           allow_agent=False, look_for_keys=False)
            client.get_transport().set_keepalive(5)
            writer, reader, errors = client.exec_command(remote, timeout=15)
            for line in reader:
                kind, _, data = line.strip().partition(' ')
                with lock:
                    if kind == 'READY':
                        channel = writer
                    elif kind == 'PING':
                        writer.write(b'PONG\n')
                        writer.flush()
                    elif kind in ('TX','RX'):
                        seq += 1
                        if kind == 'RX': rx += len(data)//2
                        else: tx += len(data)//2
                        events.append([seq, int(time.time()*1000), kind, data])
            print(errors.read()[:300], file=sys.stderr)
        except Exception as exc:
            print(str(exc), file=sys.stderr)
        finally:
            with lock: channel = None
            client.close()
        time.sleep(4)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def respond(self, payload, mime='application/json'):
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(payload)
    def do_GET(self):
        if self.headers.get('Host') != local: return self.send_error(403)
        url = urlsplit(self.path)
        if url.path == '/':
            return self.respond((root/'uart2.html').read_bytes(),'text/html; charset=utf-8')
        if url.path != '/events': return self.send_error(404)
        try: after = int(parse_qs(url.query).get('after',['0'])[0])
        except ValueError: return self.send_error(400)
        with lock:
            result = dict(host=host, online=channel is not None, rx=rx, tx=tx, seq=seq,
                          events=[e for e in events if e[0]>after][:128])
        self.respond(json.dumps(result).encode())
    def do_POST(self):
        if (self.headers.get('Host') != local or self.headers.get('Origin') != 'http://'+local
                or self.path != '/send' or self.headers.get('Content-Type') != 'application/octet-stream'):
            return self.send_error(403)
        try: n = int(self.headers.get('Content-Length',0))
        except ValueError: return self.send_error(400)
        if not 1 <= n <= 1024: return self.send_error(400)
        raw = self.rfile.read(n)
        if len(raw)!=n: return self.send_error(400)
        with lock:
            if channel is None: return self.send_error(503)
            try:
                channel.write(raw.hex().encode()+b'\n')
                channel.flush()
            except OSError: return self.send_error(503)
        self.respond(b'{}')

if __name__ == "__main__":
    server = ThreadingHTTPServer(('127.0.0.1',3457), Handler)
    threading.Thread(target=pump,daemon=True).start()
    server.serve_forever()
