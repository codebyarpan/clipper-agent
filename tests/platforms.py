"""A stand-in for the platforms' servers. Tests queue the answers and read back what was asked."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

DROP = object()  # hang up without answering


class MemoryKeys:
    def __init__(self, **kw):
        self.d = dict(kw)

    def get(self, name):
        return self.d.get(name)

    def put(self, name, value):
        self.d[name] = value

    def remove(self, name):
        self.d.pop(name, None)


class Platform:
    def __init__(self):
        self.answers, self.asked = {}, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _go(self):
                u = urlsplit(self.path)
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.asked.append({"method": self.command, "path": u.path, "query": {k: v[0] for k, v in parse_qs(u.query).items()},
                                    "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                queue = outer.answers.get((self.command, u.path)) or [(599, {"error": f"no answer queued for {self.command} {u.path}"})]
                a = queue.pop(0) if len(queue) > 1 else queue[0]
                if a is DROP:
                    self.close_connection = True
                    return
                status, data, *more = a
                raw = json.dumps(data).encode() if data is not None else b""
                self.send_response(status)
                for k, v in (more[0] if more else {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            do_GET = do_POST = do_PUT = _go

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def on(self, method, path, *answers):
        self.answers[(method, path)] = list(answers)

    def calls(self, method=None, path=None):
        return [a for a in self.asked if method in (None, a["method"]) and path in (None, a["path"])]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
