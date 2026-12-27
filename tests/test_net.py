import http.server
import threading

import pytest

from clipper_agent import net


@pytest.fixture
def server():
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.server.lines += 1

        def log_message(self, *a):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if body == b"hang up":
                self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.lines, s.daemon_threads = 0, True
    threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def test_one_line_is_kept_open_and_reopened_after_it_drops(server):
    line, url = net.Kept(), f"http://127.0.0.1:{server.server_address[1]}/x"
    assert [line.call("POST", url, {}, b, timeout=5).body for b in (b"a", b"b", b"hang up", b"c")] == [b"a", b"b", b"hang up", b"c"]
    assert server.lines == 2
    line.close()


def test_no_answer_is_unreachable_there_too():
    with pytest.raises(net.Unreachable):
        net.Kept().call("POST", "http://127.0.0.1:9/x", {}, b"a", timeout=1)
