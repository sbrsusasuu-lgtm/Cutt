"""
GiftClaim — Discord gift auto claim (Nitro / Nitro Basic / Boost / Decoration)
Kivy thuần (không KivyMD) -> build APK ổn định, ít xung đột thư viện.
Chế độ: Import list | Mutate | Random | Retry | (Proxy + 2captcha hỗ trợ)
"""

import os
import random
import re
import sqlite3
import string
import threading
import time
from datetime import datetime

import requests
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.storage.jsonstore import JsonStore
from kivy.uix.label import Label
from kivy.uix.screenmanager import Screen, ScreenManager, FadeTransition
from kivy.uix.scrollview import ScrollView

try:
    from plyer import notification
except Exception:
    notification = None

# ================== HẲNG SỐ / CẤU HÌNH ==================
CHARS = string.ascii_letters + string.digits   # base62
BASE = "https://discord.com/api/v9"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
DATA_FILE = os.path.join(os.path.expanduser("~"), ".giftclaim_data.json")
CODE_RE = re.compile(r"[A-Za-z0-9@_\-]{10,40}")

# Các endpoint redeem. App thử lần lượt, endpoint trả 404 sẽ bị loại khỏi danh sách.
ENDPOINTS = [
    "/subscriptions/transactions/{c}/redeem",
    "/entitlements/gift-codes/{c}/redeem",
]

# Map mã lỗi Discord -> ý nghĩa (dùng code số, ổn định hơn so với bắt text)
DISCORD_ERR = {
    50007: "Code không tồn tại",
    50010: "Code đã dùng rồi",
    10005: "Need to verify account",
    20018: "Too many requests",
    40152: "Captcha required",
    80088: "Unknown gift",
}

GIFT_TYPES = {0: "Purchase", 1: "Nitro", 2: "Nitro Basic", 3: "Nitro",
              4: "App Sub", 5: "Server Boost", 6: "Decoration", 7: "Badge"}


def parse_codes(text):
    """Nhận link discord.gift/... hoặc code thô, cách nhau bởi xuống dòng/phẩy/khoảng trắng."""
    out = []
    for chunk in re.split(r"[,\s]+", (text or "").strip()):
        if not chunk:
            continue
        tail = chunk.split("gift/")[-1].split("=")[-1].strip("/")
        m = CODE_RE.search(tail)
        if m:
            out.append(m.group(0))
    # loại trùng, giữ thứ tự
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


# ================== NGUỒN CODE ==================
class Source:
    def __init__(self, codes=None, length=18, base=None, repeats=1):
        self.codes = list(codes or [])
        self.length = length
        self.base = base
        self.repeats = max(1, int(repeats))
        self.done = 0
        self.total = 0
        if self.codes:
            self.total = len(self.codes) * self.repeats
        elif self.base:
            self.total = len(self.base) * len(CHARS)
        else:
            self.total = 0   # random: vô hạn

    def next(self):
        if self.codes:
            if self.done >= self.total:
                return None
            self.done += 1
            return self.codes[(self.done - 1) % len(self.codes)]
        if self.base:
            if self.done >= self.total:
                return None
            self.done += 1
            pos = self.done - 1
            p, ch = pos % len(self.base), CHARS[(pos // len(self.base)) % len(CHARS)]
            return self.base[:p] + ch + self.base[p + 1:]
        # random
        return "".join(random.choice(CHARS) for _ in range(self.length))


# ================== 2CAPTCHA (experimental) ==================
class CaptchaSolver:
    """Chỉ bật khi Discord trả 403 kèm captcha challenge. Cần key 2captcha."""

    def __init__(self, api_key):
        self.key = (api_key or "").strip()

    @property
    def enabled(self):
        return bool(self.key)

    def _post(self, url, payload, timeout=20):
        try:
            r = requests.post(url, data=payload, timeout=timeout)
            return r.json()
        except Exception:
            return {}

    def solve(self, sitekey, pageurl, kind="turnstile"):
        if not self.enabled or not sitekey:
            return None
        method = {"turnstile": "turnstile", "hcaptcha": "hcaptcha",
                  "recaptcha": "userrecaptcha"}.get(kind, "turnstile")
        payload = {"key": self.key, "method": method, "pageurl": pageurl, "json": 1}
        if kind == "recaptcha":
            payload["googlekey"] = sitekey
        else:
            payload[sitekey and "googlekey" or "googlekey"] = sitekey
        res = self._post("https://2captcha.com/in.php", payload)
        if res.get("status") != 1:
            return None
        cid = res.get("request")
        for _ in range(30):
            time.sleep(5)
            g = self._post("https://2captcha.com/res.php",
                           {"key": self.key, "action": "get", "id": cid, "json": 1})
            if g.get("status") == 1:
                return g.get("request")
            if g.get("request") != "CAPTCHA_NOT_READY":
                return None
        return None


# ================== CORE ==================
class Core:
    def __init__(self):
        self.token = ""
        self.user = {}
        self.proxies = []            # list[str] "http://user:pass@host:port"
        self.proxy_idx = 0
        self.captcha = CaptchaSolver("")
        self.eps = list(ENDPOINTS)
        self.source = None
        self.last_base = None
        self.last_codes = []
        self.running = False
        self.pause_until = 0.0
        self.lock = threading.Lock()
        # thống kê
        self.tried = 0
        self.hits = []
        self.rl = 0
        self.invalid = 0
        self.used = 0
        self.blocked = 0
        self.t0 = time.time()
        self._load()

    # ---- lưu / đọc ----
    def _load(self):
        st = JsonStore(DATA_FILE)
        if st.exists("cfg"):
            d = st.get("cfg")
            self.token = d.get("token", "")
            self.proxies = d.get("proxies", [])
            self.captcha = CaptchaSolver(d.get("captcha_key", ""))
            self.last_base = d.get("last_base")
            self.last_codes = d.get("last_codes", [])
        if st.exists("history"):
            self.hits = st.get("history")["items"]

    def save(self):
        st = JsonStore(DATA_FILE)
        st.put("cfg", token=self.token, proxies=self.proxies,
               captcha_key=self.captcha.key, last_base=self.last_base,
               last_codes=self.last_codes)
        st.put("history", items=self.hits[-300:])

    # ---- token ----
    def set_token(self, tk):
        self.token = (tk or "").strip()

    def validate(self):
        try:
            r = requests.get(BASE + "/users/@me",
                             headers=self._headers(), timeout=15)
            if r.status_code == 200:
                self.user = r.json()
                return True, "OK: @" + self.user.get("username", "?")
            return False, "Token sai (HTTP %s)" % r.status_code
        except Exception as e:
            return False, "Lỗi mạng: %s" % e

    def _headers(self):
        h = {"Authorization": self.token, "User-Agent": UA, "Content-Length": "0"}
        return h

    def _proxies(self):
        if not self.proxies:
            return None
        with self.lock:
            p = self.proxies[self.proxy_idx % len(self.proxies)]
            self.proxy_idx += 1
        return {"http": p, "https": p}

    # ---- notify ----
    def notify(self, text):
        try:
            if notification:
                notification.notify(title="🎉 Trúng gift!", message=text, timeout=6)
        except Exception:
            pass

    # ---- redeem 1 code ----
    def redeem(self, code):
        url_tpl = self.eps[0]
        url = BASE + url_tpl.format(c=code)
        try:
            r = requests.post(url, headers=self._headers(),
                              proxies=self._proxies(), timeout=15)
        except Exception:
            return "net", "mất kết nối"

        # ---- 200: thành công ----
        if r.status_code == 200:
            try:
                d = r.json()
                t = d.get("type")
                name = GIFT_TYPES.get(t, "Gift")
                sku = str(d.get("sku", "")).lower()
                if "decor" in sku:
                    name = "Decoration"
                elif "boost" in sku:
                    name = "Server Boost"
                elif "nitro" in sku:
                    name = "Nitro Basic" if "basic" in sku else "Nitro"
                return "hit", name
            except Exception:
                return "hit", "Gift thành công"

        # ---- 429: rate limit ----
        if r.status_code == 429:
            retry = 2.0
            try:
                retry = float(r.json().get("retry_after", 2))
            except Exception:
                try:
                    retry = float(r.headers.get("Retry-After", 2) or 2)
                except Exception:
                    retry = 2.0
            with self.lock:
                self.rl += 1
                self.pause_until = time.time() + retry + 0.5
            return "rl", "429 nghỉ %.1fs" % retry

        # ---- 401: token chết ----
        if r.status_code == 401:
            return "auth", "token hết hạn"

        # ---- 403: có thể bị captcha/chặn ----
        if r.status_code == 403:
            with self.lock:
                self.blocked += 1
            if self.captcha.enabled:
                html = r.text
                sitekey = None
                m = re.search(r'data-sitekey=["\']([^"\']+)', html) or \
                    re.search(r'recaptcha[^"\']*["\']([0-9A-Za-z_-]{20,})', html)
                if m:
                    sitekey = m.group(1)
                sol = self.captcha.solve(sitekey, "https://discord.com/gifts/" + code)
                if sol:
                    # thử lại với token captcha (best-effort, Discord có thể đổi)
                    try:
                        r2 = requests.post(url, headers=self._headers(),
                                           proxies=self._proxies(), timeout=15,
                                           data={"g-recaptcha-response": sol})
                        if r2.status_code == 200:
                            return "hit", "Gift (qua captcha)"
                    except Exception:
                        pass
            return "blocked", "403/chặn"

        # ---- 404: endpoint sai, đổi cái khác ----
        if r.status_code == 404 and len(self.eps) > 1:
            with self.lock:
                if self.eps[0] == url_tpl:
                    self.eps.pop(0)
            return "net", "đổi endpoint"

        # ---- các lỗi còn lại: phân loại theo mã Discord ----
        try:
            ec = r.json().get("code")
            if ec in (50010,):
                with self.lock:
                    self.used += 1
                return "used", DISCORD_ERR.get(ec, "đã dùng")
            if ec in (50007, 80088):
                with self.lock:
                    self.invalid += 1
                return "invalid", DISCORD_ERR.get(ec, "không tồn tại")
        except Exception:
            pass
        body = r.text.lower()
        if "already" in body or "redeemed" in body:
            with self.lock:
                self.used += 1
            return "used", "đã dùng"
        with self.lock:
            self.invalid += 1
        return "invalid", "HTTP %s" % r.status_code

    # ---- worker thread ----
    def worker(self):
        while self.running:
            wait = self.pause_until - time.time()
            if wait > 0:
                time.sleep(min(wait, 3))
                continue
            code = self.source.next()
            if code is None:
                self.running = False
                break
            kind, info = self.redeem(code)
            if kind == "hit":
                with self.lock:
                    self.tried += 1
                    self.hits.insert(0, {"code": code, "info": info,
                                         "time": datetime.now().strftime("%d/%m %H:%M:%S")})
                self.save()
                self.notify("%s — %s" % (info, code))
            elif kind == "auth":
                self.running = False
                break
        self.save()


# ================== MÀN HÌNH ==================
class LoginScreen(Screen):
    def paste_clip(self):
        try:
            from kivy.core.clipboard import Clipboard
            self.ids.token_in.text = Clipboard.paste()
            self.ids.msg.text = "Đã dán từ clipboard"
        except Exception:
            self.ids.msg.text = "Không đọc được clipboard"

    def autofetch(self):
        """Chỉ chạy được trên máy đã root. Đường dẫn khác nhau theo phiên bản Discord."""
        cands = [
            "/data/data/com.discord/app_files",
            "/data/data/com.discord/databases",
            "/data/data/com.discord/cache",
        ]
        pat = re.compile(r"[A-Za-z0-9._\-]{300,}")
        for d in cands:
            if not os.path.isdir(d):
                continue
            for fn in os.listdir(d):
                p = os.path.join(d, fn)
                if not (fn.endswith(".sqlite") or fn.endswith(".db")):
                    continue
                try:
                    con = sqlite3.connect(p)
                    cur = con.cursor()
                    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    for (tb,) in cur.fetchall():
                        try:
                            cur.execute("SELECT * FROM %s" % tb)
                            for row in cur.fetchall():
                                for v in row:
                                    if isinstance(v, str) and pat.fullmatch(v) and "." in v:
                                        self.ids.token_in.text = v
                                        self.ids.msg.text = "✅ Đã tự lấy token (root)"
                                        return
                        except Exception:
                            continue
                except Exception:
                    continue
        self.ids.msg.text = "⚠️ Không thấy token (cần root) → nhập thủ công"

    def login(self):
        app = App.get_running_app()
        tk = self.ids.token_in.text.strip()
        if len(tk) < 200:
            self.ids.msg.text = "❌ Token quá ngắn, dán lại giúp"
            return
        app.core.set_token(tk)
        ok, msg = app.core.validate()
        self.ids.msg.text = ("✅ " if ok else "❌ ") + msg
        if ok:
            app.core.save()
            app.home.ids.user_label.text = "@" + app.core.user.get("username", "?")
            self.manager.current = "home"


class HomeScreen(Screen):
    pass


class ImportScreen(Screen):
    def submit(self):
        app = App.get_running_app()
        codes = parse_codes(self.ids.bulk_in.text)
        if not codes:
            self.ids.msg.text = "Không đọc được code nào"
            return
        app.core.last_codes = codes
        app.core.last_base = codes[0]
        app.core.save()
        app.home.ids.status_label.text = "Đã nạp %s code" % len(codes)
        self.ids.msg.text = "✅ Đã nạp %s code (code đầu làm mẫu Mutate)" % len(codes)
        self.manager.current = "home"


class SettingsScreen(Screen):
    def on_enter(self):
        app = App.get_running_app()
        self.ids.proxies_in.text = "\n".join(app.core.proxies)
        self.ids.captcha_in.text = app.core.captcha.key

    def save(self):
        app = App.get_running_app()
        lines = [l.strip() for l in self.ids.proxies_in.text.splitlines() if l.strip()]
        app.core.proxies = lines
        app.core.captcha = CaptchaSolver(self.ids.captcha_in.text)
        app.core.save()
        self.ids.msg.text = "✅ Đã lưu proxy/captcha"


class HistoryScreen(Screen):
    pass


# ================== GIAO DIỆN (KV) ==================
KV = """
ScreenManager:
    LoginScreen:
    HomeScreen:
    ImportScreen:
    SettingsScreen:
    HistoryScreen:

<LoginScreen>:
    name: 'login'
    ScrollView:
        BoxLayout:
            orientation: 'vertical'
            padding: '18dp'
            spacing: '10dp'
            size_hint_y: None
            height: dp(760)
            Label:
                text: 'GiftClaim'
                font_size: '30sp'
                bold: True
                size_hint_y: None
                height: '54dp'
            Label:
                text: 'Đăng nhập bằng Token Discord'
                size_hint_y: None
                height: '26dp'
                opacity: 0.7
            TextInput:
                id: token_in
                multiline: False
                hint_text: 'Dán token (Authorization)'
                size_hint_y: None
                height: '52dp'
            BoxLayout:
                size_hint_y: None
                height: '46dp'
                spacing: '8dp'
                Button:
                    text: 'Dán clipboard'
                    on_release: root.paste_clip()
                Button:
                    text: 'Tự động (root)'
                    on_release: root.autofetch()
            Button:
                text: 'ĐĂNG NHẬP'
                size_hint_y: None
                height: '52dp'
                bold: True
                on_release: root.login()
            Label:
                id: msg
                size_hint_y: None
                height: '30dp'
                color: 1, 0.85, 0.3, 1
            Label:
                size_hint_y: None
                height: dp(190)
                text_size: self.width, None
                halign: 'left'
                opacity: 0.6
                text: ('Cách lấy token (không cần root):\\n'
                       '1. Mở Discord web -> F12 -> tab Network\\n'
                       '2. Gửi 1 tin nhắn bất kỳ\\n'
                       '3. Bấm request "messages" -> Headers\\n'
                       '4. Copy giá trị "authorization"\\n\\n'
                       'Cảnh báo: token = quyền đăng nhập. Đừng chia sẻ cho người lạ.')

<HomeScreen>:
    name: 'home'
    ScrollView:
        BoxLayout:
            orientation: 'vertical'
            padding: '14dp'
            spacing: '8dp'
            size_hint_y: None
            height: dp(780)
            Label:
                id: user_label
                text: 'Chưa đăng nhập'
                size_hint_y: None
                height: '28dp'
            Label:
                id: status_label
                text: 'Sẵn sàng'
                font_size: '17sp'
                bold: True
                size_hint_y: None
                height: '34dp'
            Label:
                id: stats_label
                text: 'Thử: 0 | Trúng: 0'
                size_hint_y: None
                height: '26dp'
            Label:
                id: rate_label
                text: ''
                size_hint_y: None
                height: '26dp'
                opacity: 0.7
            Spinner:
                id: mode_spinner
                text: 'Import code thật (khuyên dùng)'
                values: ['Import code thật (khuyên dùng)',
                         'Mutate quanh code mẫu',
                         'Retry danh sách (khi lỗi/429)',
                         'Random (may mắn, thấp tỉ lệ)']
                size_hint_y: None
                height: '46dp'
            BoxLayout:
                size_hint_y: None
                height: '40dp'
                Label:
                    text: 'Số luồng'
                    size_hint_x: 0.35
                Slider:
                    id: thr_slider
                    min: 1
                    max: 30
                    value: 8
                Label:
                    id: thr_label
                    text: '8'
                    size_hint_x: 0.15
            BoxLayout:
                size_hint_y: None
                height: '46dp'
                spacing: '8dp'
                Button:
                    text: 'BẬT'
                    bold: True
                    on_release: app.start_mode()
                Button:
                    text: 'DỪNG'
                    on_release: app.stop_mode()
                Button:
                    text: 'NHẬP CODE'
                    on_release: app.go('import')
            Button:
                text: 'Cài đặt proxy / captcha'
                size_hint_y: None
                height: '46dp'
                on_release: app.go('settings')
            Button:
                text: 'Lịch sử đã claim'
                size_hint_y: None
                height: '46dp'
                on_release: app.go('history')

<ImportScreen>:
    name: 'import'
    BoxLayout:
        orientation: 'vertical'
        padding: '14dp'
        spacing: '10dp'
        Label:
            text: 'Dán link/code gift. Mỗi dòng 1 cái, cách bằng phẩy cũng được.'
            text_size: self.width, None
            size_hint_y: None
            height: dp(50)
        TextInput:
            id: bulk_in
            hint_text: 'https://discord.gift/nSE4Y2bEI661yp6Z\\n3IK57eqkxy, MDCG835JY60f9Cvd'
        Label:
            id: msg
            size_hint_y: None
            height: '28dp'
        Button:
            text: 'NẠP & VỀ MÀN CHÍNH'
            size_hint_y: None
            height: '50dp'
            on_release: root.submit()
        Button:
            text: 'Quay lại'
            size_hint_y: None
            height: '44dp'
            on_release: app.go('home')

<SettingsScreen>:
    name: 'settings'
    BoxLayout:
        orientation: 'vertical'
        padding: '14dp'
        spacing: '10dp'
        Label:
            text: 'Proxy (mỗi dòng 1 cái)\\nhttp://user:pass@host:port'
            text_size: self.width, None
            size_hint_y: None
            height: dp(56)
        TextInput:
            id: proxies_in
            hint_text: 'http://127.0.0.1:8080\\nhttp://user:pass@1.2.3.4:3128'
        Label:
            text: '2captcha API key (tùy chọn, để chống 403/chặn)'
            text_size: self.width, None
            size_hint_y: None
            height: dp(40)
        TextInput:
            id: captcha_in
            hint_text: 'API key 2captcha'
            multiline: False
        Label:
            id: msg
            size_hint_y: None
            height: '28dp'
        Button:
            text: 'LƯU'
            size_hint_y: None
            height: '50dp'
            on_release: root.save()
        Button:
            text: 'Quay lại'
            size_hint_y: None
            height: '44dp'
            on_release: app.go('home')

<HistoryScreen>:
    name: 'history'
    BoxLayout:
        orientation: 'vertical'
        padding: '12dp'
        spacing: '8dp'
        Label:
            text: 'Gift đã claim được'
            size_hint_y: None
            height: '36dp'
            bold: True
        ScrollView:
            BoxLayout:
                id: list_box
                orientation: 'vertical'
                size_hint_y: None
                height: dp(400)
        Button:
            text: 'Xoá hết / Quay lại'
            size_hint_y: None
            height: '46dp'
            on_release: app.clear_history()
"""


# ================== APP ==================
class GiftClaimApp(App):
    def build(self):
        Window.softinput_mode = "below_target"
        self.core = Core()
        self.core.set_token(self.core.token)
        sm = ScreenManager(transition=FadeTransition())
        sm.add_widget(LoginScreen(name="login"))
        sm.add_widget(HomeScreen(name="home"))
        sm.add_widget(ImportScreen(name="import"))
        sm.add_widget(SettingsScreen(name="settings"))
        sm.add_widget(HistoryScreen(name="history"))
        if self.core.token:
            sm.current = "home"
        Clock.schedule_interval(self.tick, 0.5)
        return sm

    @property
    def home(self):
        return self.root.get_screen("home")

    def go(self, name):
        if name == "history":
            self.render_history()
        self.root.current = name

    def threads(self):
        return int(self.home.ids.thr_slider.value)

    def start_mode(self):
        c = self.core
        if not c.token:
            self.go("login")
            return
        mode = self.home.ids.mode_spinner.text
        if mode.startswith("Import"):
            self.go("import")
            return
        if mode.startswith("Mutate"):
            base = c.last_base
            if not base:
                self.home.ids.status_label.text = "Nhập code mẫu ở màn Import trước"
                self.go("import")
                return
            c.source = Source(base=base)
        elif mode.startswith("Retry"):
            if not c.last_codes:
                self.home.ids.status_label.text = "Chưa có danh sách để retry"
                self.go("import")
                return
            c.source = Source(codes=c.last_codes, repeats=3)
        else:  # Random
            c.source = Source(length=18)
        c.tried = c.rl = c.invalid = c.used = c.blocked = 0
        c.t0 = time.time()
        c.running = True
        self.home.ids.status_label.text = "🔍 Đang chạy..."
        for _ in range(self.threads()):
            threading.Thread(target=c.worker, daemon=True).start()

    def stop_mode(self):
        self.core.running = False
        self.home.ids.status_label.text = "⏸ Đã dừng"

    def tick(self, dt):
        c = self.core
        h = self.home
        h.ids.thr_label.text = str(self.threads())
        h.ids.stats_label.text = ("Thử: %s | Trúng: %s | Hết hạn: %s | 429: %s | Chặn: %s"
                                  % (c.tried, len(c.hits), c.used, c.rl, c.blocked))
        el = max(time.time() - c.t0, 0.001)
        h.ids.rate_label.text = ("Tốc độ: %.1f code/giây" % (c.tried / el)) if c.tried else ""
        if c.running:
            src = c.source
            prog = ""
            if getattr(src, "total", 0):
                prog = " | Tiến độ: %.1f%%" % (100.0 * src.done / src.total)
            h.ids.status_label.text = "🔍 Đang dò...%s" % prog

    def clear_history(self):
        self.core.hits = []
        self.core.save()
        self.render_history()
        self.root.current = "home"

    def render_history(self):
        box = self.root.get_screen("history").ids.list_box
        box.clear_widgets()
        if not self.core.hits:
            box.add_widget(Label(text="Chưa có gì. Hãy bật chế độ auto claim.",
                                 size_hint_y=None, height="40dp"))
            return
        for it in self.core.hits:
            box.add_widget(Label(
                text="🎁 %s\n%s   %s" % (it["info"], it["time"], it["code"]),
                size_hint_y=None, height="62dp", text_size=(None, None),
                halign="left", valign="middle"))


if __name__ == "__main__":
    GiftClaimApp().run()
