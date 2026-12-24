"""A tiny Odoo stand-in over real HTTP: login and canned call_kw answers. Enough for CLI tests without a live Odoo."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


class FakeOdoo:
    def __init__(self, db="demo", login="admin", password="secret", version=17, answers=None):
        self.db, self.login, self.password, self.version = db, login, password, version
        self.answers = answers or {}      # (model, method) -> result
        self.calls = []                   # every call_kw request, to prove nothing unexpected was written
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                params = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["params"]
                if self.path == "/web/session/authenticate":
                    good = (params["db"], params["login"], params["password"]) == (owner.db, owner.login, owner.password)
                    result = owner.session() if good else {"uid": False}
                elif self.path == "/web/webclient/version_info":
                    result = {"server_version": f"{owner.version}.0", "server_version_info": [owner.version, 0]}
                else:
                    owner.calls.append((params["model"], params["method"]))
                    try:
                        result = owner.answer(params)
                    except ValueError as error:
                        return self.reply({"error": {"message": "Odoo Server Error", "data": {"message": str(error)}}})
                self.reply({"result": result})

            def reply(self, said):
                body = json.dumps({"jsonrpc": "2.0", "id": 1, **said}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def session(self):
        return {"uid": 2, "user_context": {}, "server_version_info": [self.version, 0]}

    def answer(self, params):
        return self.answers.get((params["model"], params["method"]), [])

    def close(self):
        self.server.shutdown()
        self.server.server_close()
