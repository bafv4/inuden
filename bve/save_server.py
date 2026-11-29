"""運転台ページ（vehicle/cab_analog.html）から書き出したパネルの画像を受け取って、bve/assets/panel5000/ に保存する小さなサーバー。
使い方（犬電のフォルダで）: python bve/save_server.py   → http://127.0.0.1:8772/ で待つ。
ブラウザで運転台ページ（5000系）を開き、bve/panel_export.js を読み込んで走らせると、画像と配置（layout.json）がここへ送られる。
保存先はこのフォルダの assets/panel5000/ だけ（名前に / や .. は使えない）。"""
import os, re, http.server

HERE = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(HERE, "assets", "panel5000")
os.makedirs(DST, exist_ok=True)

class H(http.server.BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS"); self.send_header("Access-Control-Allow-Headers", "Content-Type")
    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()
    def do_POST(self):
        name = self.path.lstrip("/")
        if not re.fullmatch(r"[A-Za-z0-9_\-]+\.(png|json)", name):
            self.send_response(400); self._cors(); self.end_headers(); return
        n = int(self.headers.get("Content-Length", 0)); data = self.rfile.read(n)
        with open(os.path.join(DST, name), "wb") as f: f.write(data)
        self.send_response(200); self._cors(); self.end_headers(); self.wfile.write(b"ok")
        print("保存", name, len(data), "バイト", flush=True)
    def log_message(self, *a): pass

http.server.ThreadingHTTPServer(("127.0.0.1", 8772), H).serve_forever()
