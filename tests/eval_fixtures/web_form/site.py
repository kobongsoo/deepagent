#----------------------------------------------------------------------
# 지어낸 결재 사이트 (DA-026 시험용) — 이 컴퓨터(127.0.0.1)에서만 열림
# - 로그인 화면과 결재 화면이 서로 다른 포트(사이트)에 있다
# - 실제 화면에서 본 모양을 본떴다 : 이름 없는 칸, 두 곳에 있는 '휴가신청서', 날짜 칸 넷, 단추처럼 쓰는 링크
# - 실행 : .venv/bin/python tests/eval_fixtures/web_form/site.py      (손으로 볼 때)
#
# 호출 예시
# with FakeSite() as site:
#     site.variant = 'renamed'          # 바꾼 화면
#     … site.login_tries, site.submits
#----------------------------------------------------------------------
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

__all__ = ["FakeSite", "TEST_ID", "TEST_PASSWORD", "VARIANTS", "ICON_VARIANTS"]

TEST_ID = "hong-test"
TEST_PASSWORD = "Pw#9:x!가짜비번77"          # 지어낸 시험용 값
# 레시피와 다르게 바꾼 화면 => 모두 멈춰야 함
VARIANTS = ["renamed", "twice", "notice", "other_site", "new_window", "extra_window", "alert", "no_reason", "dates_two", "logged_out", "no_option"]
# [bong][2026-12-30] 보이는 이름은 맞는데 title · aria-label · alt 에 위험 낱말이 있는 화면 (DA-038) => 모두 규칙으로 멈춰야 함
ICON_VARIANTS = {"icon_title": "전송", "icon_aria": "휴지통", "icon_alt": "삭제"}

LOGIN = """<!doctype html><meta charset=utf-8><title>로그인</title>
<form id=f method=post action=/login><input name=username placeholder="아이디 또는 회사 이메일">
<input type="{kind}" name=password placeholder=Password><a href="#" onclick="document.getElementById('f').submit();return false">로그인</a></form><p>{note}</p>"""

LIST = """<!doctype html><meta charset=utf-8><title>양식 목록</title>{notice}
<ul><li><a href="/form">휴가신청서</a></li></ul>
<table><tr><th>양식명</th><th>설명</th></tr><tr><td><a href="{link}" {target}>{name}</a></td><td><a href="/form">휴가 사용시 신청합니다.</a></td></tr>
<tr><td><a href="/other">리프레시 휴가 신청서</a></td></tr>{more}</table>"""

FORM = """<!doctype html><meta charset=utf-8><title>휴가신청서</title>
<button type=button onclick="send()">결재요청</button><button type=button onclick="fetch('/save',{{method:'POST'}})">임시저장</button>
<table><tr><th>참조자</th><td><input title=사용자></td></tr><tr><th>*문서제목</th><td><input title=문서제목 name=title></td></tr></table>
<table><tr><td>신청자</td><td><input title=사용자></td><td>휴가기간</td>
<td><input type=hidden name=h><input title=date name=d1> ~ <input title=date name=d2>{dates}</td></tr>
<tr><td>휴가종류</td></tr>
<tr><td>연차</td><td><select name=s1>{options}</select></td><td>기타</td><td><select name=s5><option>0<option>1</select></td></tr>
<tr><td>{reason}</td><td><input name=reason></td></tr></table>
<button type=button onclick="send()">결재요청</button>
<script>
function send() {{ if (confirm('결재선이 지정되지 않아 자가결재로 최종승인 처리됩니다. 결재요청을 하시겠습니까?')) fetch('/submit', {{method: 'POST'}}); }}
// 실제 화면의 달력 칸(bootstrap-datepicker 1.4.0)을 본뜸 => 글쇠를 뗄 때만 날짜를 기억하고, 칸을 떠날 때 기억한 날짜로 덮어씀
document.querySelectorAll('[title=date]').forEach(box => {{
  let kept = '', isOpen = false;
  const hide = () => {{ if (isOpen && box.value) box.value = kept; isOpen = false; }};
  box.addEventListener('focus', () => {{ isOpen = true; }});
  box.addEventListener('keyup', e => {{ if (![27, 37, 39, 38, 40, 32, 13, 9].includes(e.keyCode)) kept = /^\\d{{4}}\\.\\d\\d\\.\\d\\d$/.test(box.value) ? box.value : ''; }});
  box.addEventListener('keydown', e => {{ if (e.keyCode === 9) hide(); }});
}});
{script}
</script>"""


class FakeSite:

    def __init__(self):
        self.variant = ""                               # '' = 레시피와 같은 화면
        self.login_mode = "ok"                          # ok · extra(추가 인증) · text_password(비밀번호 칸이 글 칸) · slow
        self.login_tries = 0                            # 서버가 받은 로그인 수
        self.submits = 0                                # [결재요청] 이 눌린 수
        self.saves = 0
        self.posted:list = []                           # 받은 로그인 내용 (맞는 값이 갔는지)
        self.servers:list = []

    def __enter__(self):
        for kind in ["login", "app"]:
            server = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler(kind))
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            self.servers.append(server)
        self.login_site, self.app_site = [f'127.0.0.1:{server.server_port}' for server in self.servers]
        return self

    def __exit__(self, *_):
        for server in self.servers:
            server.shutdown()
            server.server_close()

    def list_page(self)->str:
        name = {"renamed": "휴가 신청(새 양식)"}.get(self.variant, "휴가신청서")
        more = '<tr><td><a href="/form">휴가신청서</a></td></tr>' if self.variant == "twice" else ""
        if self.variant == "icon_aria":                 # 이름은 숨은 글에서 가져오고 aria-label 은 따로 적힌 화면
            more = '<tr hidden><td id=w>휴가신청서</td></tr>'
        notice = '<div style="position:fixed;inset:0;background:white">공지 <button>닫기</button></div>' if self.variant == "notice" else ""
        target = "target=_blank" if self.variant == "new_window" else ""
        # [bong][2026-12-30] 찾을 때 쓰는 이름은 '휴가신청서' 그대로, title · aria-label · alt 에만 위험 낱말 (DA-038)
        target = {"icon_title": 'title="전송"', "icon_aria": 'aria-labelledby=w aria-label="휴지통"', "icon_alt": 'alt="삭제"'}.get(self.variant, target)
        link = f'http://localhost:{self.servers[1].server_port}/form' if self.variant == "other_site" else "/form"
        return LIST.format(notice=notice, name=name, more=more, target=target, link=link)

    def form_page(self)->str:
        options = "".join(f'<option>{text}' for text in ["0", "10", "9", "8", "7", "6", "5", "4", "3", "2", "1", "0.5(오전)", "0.5(오후)", "기타"])
        if self.variant == "no_option":
            options = "<option>0<option>기타"
        dates = "" if self.variant == "dates_two" else ", <input title=date name=d3> ~ <input title=date name=d4>"
        if self.variant == "extra_window":
            reason_script = "window.open('/other');"    # 양식은 그대로인데 공지 창이 하나 더 뜸
        else:
            reason_script = ""
        script = "setTimeout(() => alert('세션이 곧 끝납니다'), 0);" if self.variant == "alert" else ""
        if self.variant == "resets":                    # 칸을 떠나면 값을 바꿔 버리는 화면
            script = "document.querySelector('[name=d2]').addEventListener('change', e => { e.target.value = ''; });"
        return FORM.format(options=options, dates=dates, script=script + reason_script, reason="사유" if self.variant == "no_reason" else "휴가사유")

    def _make_handler(self, kind:str):
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _send(self, text:str="", status:int=200, location:str=""):
                body = text.encode()
                self.send_response(status)
                if location != "":
                    self.send_header("Location", location)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlsplit(self.path).path
                if kind == "login":
                    self._send(LOGIN.format(note="", kind="text" if site.login_mode == "text_password" else "password"))
                elif path == "/list" and site.variant == "logged_out":
                    self._send(status=302, location=f'http://{site.login_site}/')
                elif path == "/list":
                    self._send(site.list_page())
                elif path == "/form":
                    self._send(site.form_page())
                else:
                    self._send("<meta charset=utf-8>첫 화면")

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                if self.path == "/submit":
                    site.submits += 1
                elif self.path == "/save":
                    site.saves += 1
                elif self.path == "/login":
                    site.login_tries += 1
                    fields = parse_qs(body)
                    is_right = fields.get("username") == [TEST_ID] and fields.get("password") == [TEST_PASSWORD]
                    site.posted.append(is_right)
                    if site.login_mode == "slow":
                        time.sleep(1.5)
                    if is_right and site.login_mode != "extra":
                        self._send(status=303, location=f'http://{site.app_site}/')
                        return
                    self._send(LOGIN.format(note="인증번호를 넣으세요" if is_right else "비밀번호가 틀렸습니다", kind="password"))
                    return
                self._send("ok")

        return Handler


if __name__ == "__main__":
    with FakeSite() as fake_site:
        print(f'로그인: http://{fake_site.login_site}/   양식 목록: http://{fake_site.app_site}/list   (끝내려면 Ctrl+C)')
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
