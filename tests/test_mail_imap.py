#----------------------------------------------------------------------
# 회사 메일 바로 읽기 시험 (DA-050 US4 T026) — 이 컴퓨터 안의 가짜 IMAP 서버로
#----------------------------------------------------------------------
import ssl
from datetime import datetime, timedelta, timezone

import pytest

from da_app.care_setup import care_settings, care_store, make_sources
from da_app.care_tick import run_tick, start_watching
from da_app.mail_cli import connect_company, disconnect_company
from da_core import ConfigError, PortError
from da_mail import ImapLogin, ImapSource, MailAuthError, Vault
from fake_gmail import FakeGoogle, MemoryKeyring
from fake_imap import PASSWORD, USER, FakeImap
from test_care_tick import FakeJudge, make_config

KST = timezone(timedelta(hours=9))
NOW = datetime(2027, 1, 4, 10, 0, tzinfo=KST)


@pytest.fixture
def server():
    with FakeImap() as fake:
        yield fake


def make_login(server)->ImapLogin:
    return ImapLogin(vault=Vault(backend=MemoryKeyring()), context=server.context)


def make_source(server, **values)->ImapSource:
    login = make_login(server)
    login.connect(host="127.0.0.1", port=server.port, user=USER, password=PASSWORD)
    return ImapSource(login=login, company_addresses=["@company.example"], **values)


# 읽기만 함 => 메일함을 쓰기로 열거나 표시를 바꾸는 명령이 없음
def test_reads_without_touching(server):
    server.add(title="옛 메일", received=NOW - timedelta(hours=2))
    second = server.add(title="전체 안내", received=NOW + timedelta(minutes=2), to="all@company.example", file_bytes=10)
    first = server.add(title="회의 시간", received=NOW)
    source = make_source(server, web_url="https://mail.company.example/")
    refs = source.new_refs(since=NOW)
    assert refs == [f'imap:7.{first}', f'imap:7.{second}']                 # 먼저 온 것부터
    mail = source.read(refs[1])
    assert (mail.title, mail.sender, mail.is_company, mail.is_colleague) == ("전체 안내", "김대리", True, True)
    assert mail.text.startswith("내일 회의를") and mail.attachments == [("견적서.pdf", 10)]
    assert mail.received == NOW + timedelta(minutes=2) and mail.link == "https://mail.company.example/"
    assert source.address() == USER
    source.close()
    names = {" ".join(command.split()[:2]) if command.startswith("UID") else command.split()[0] for command in server.commands}
    assert names <= {"CAPABILITY", "LOGIN", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}
    assert all("BODY[" not in command for command in server.commands)


def test_answered_deleted_and_renumbered(server):
    number = server.add(title="회의", received=NOW, flags="\\Seen \\Answered")
    other = server.add(title="다른 메일", received=NOW)
    source = make_source(server)
    assert source.is_answered(thread=f'imap:7.{number}', since=NOW) and not source.is_answered(thread=f'imap:7.{other}', since=NOW)
    assert source.read("imap:7.999") is None and source.read("m001") is None
    assert source.read(f'imap:6.{number}') is None                         # 메일함 판이 바뀜 => 다른 메일일 수 있어 읽지 않음


def test_big_attachment_is_cut(server):
    number = server.add(title="큰 첨부", received=NOW, file_bytes=3_000_000)
    mail = make_source(server).read(f'imap:7.{number}')
    assert mail.text.startswith("내일 회의를") and mail.attachments == [("견적서.pdf", 0)]


def test_wrong_password_is_not_kept(server):
    login = make_login(server)
    with pytest.raises(MailAuthError) as caught:
        login.connect(host="127.0.0.1", port=server.port, user=USER, password="틀림x".encode("ascii", "ignore").decode())
    assert USER not in caught.value.message and not login.is_connected()
    server.is_busy = True                                                   # 바쁜 것은 비밀번호 탓이 아님
    with pytest.raises(PortError) as caught:
        login.connect(host="127.0.0.1", port=server.port, user=USER, password=PASSWORD)
    assert not isinstance(caught.value, MailAuthError)


@pytest.mark.parametrize("user, password", [("", "x"), ("a@b.example", ""), ("a@b.example\r\nA1 DELETE INBOX", "x"), ("a@b.example", "x\ny"), ("a@b.example", "한글")])
def test_odd_words_are_refused(server, user, password):
    with pytest.raises(PortError):
        make_login(server).connect(host="127.0.0.1", port=server.port, user=user, password=password)
    assert not any("DELETE" in command for command in server.commands)


def test_plain_or_untrusted_server_is_refused(server):
    with FakeImap(is_encrypted=False) as plain, pytest.raises(PortError, match="암호화"):
        make_login(plain).connect(host="127.0.0.1", port=plain.port, user=USER, password=PASSWORD)
    assert plain.commands == [] or not any(command.startswith("LOGIN") for command in plain.commands)
    with pytest.raises(PortError, match="인증서"):
        ImapLogin(vault=Vault(backend=MemoryKeyring()), context=ssl.create_default_context()).connect(host="127.0.0.1", port=server.port, user=USER, password=PASSWORD)


#######################################################################################################
# Gmail 과 나란히 살피기
#######################################################################################################
class TwoBoxes:
    def __init__(self, tmp_path, server):
        self.server = server
        self.config = make_config(tmp_path, mail={"imap_enabled": True, "imap_host": "127.0.0.1", "imap_port": server.port})
        self.google, self.judge, self.alerts = FakeGoogle(), FakeJudge(), []
        self.login = make_login(server)
        connect_company(config=self.config, user=USER, password=PASSWORD, login=self.login)
        self.gmail = self.google.source(self.google.login(tmp_path), company_addresses=["*.*"])
        self.store = care_store(self.config)
        start_watching(store=self.store, now=NOW - timedelta(minutes=1))

    def tick(self, now):
        self.google.now = now
        sources = {"mail": self.gmail, "mail_imap": ImapSource(login=self.login, company_addresses=[])}
        return run_tick(config=self.config, source=sources, judge=self.judge, now=now, alert=lambda title, text: self.alerts.append(title) or True)


def test_same_mail_in_both_boxes_alerts_once(tmp_path, server):
    desk = TwoBoxes(tmp_path, server)
    desk.google.add(title="답 양쪽", message_id="<same@x>", received=NOW)
    server.add(title="답 양쪽", message_id="<same@x>", received=NOW)
    server.add(title="답 회사만", received=NOW)
    report = desk.tick(NOW + timedelta(minutes=5))
    assert sorted(desk.alerts) == ["답 양쪽", "답 회사만"] and (report.status, report.looked, report.cards) == ("ok", 2, 2)
    assert {card["title"]: card["ref"].startswith("imap:") for card in desk.store.cards()} == {"답 양쪽": False, "답 회사만": True}
    assert desk.tick(NOW + timedelta(minutes=10)).looked == 0
    assert desk.server.commands.count("LOGOUT") >= 2                        # 살핀 뒤 연결을 닫음


# 한쪽이 막혀도 다른 쪽은 봄. 비밀번호가 바뀌면 카드 하나만 만들고 되풀이해 로그인하지 않음 (계정이 잠기지 않게)
def test_one_box_down_keeps_the_other(tmp_path, server):
    desk = TwoBoxes(tmp_path, server)
    server.is_locked = True
    desk.google.add(title="답 하나", received=NOW)
    report = desk.tick(NOW + timedelta(minutes=5))
    assert report.status == "login" and report.text().startswith("회사 메일:") and "카드 1장" in report.text()
    assert "회사 메일을 다시 연결해 주세요" in [card["title"] for card in desk.store.cards()]
    tried = sum(command.startswith("LOGIN") for command in server.commands)
    desk.tick(NOW + timedelta(minutes=15))
    assert sum(command.startswith("LOGIN") for command in server.commands) == tried
    # 다시 연결하면 그동안 온 메일도 이어서 봄
    server.add(title="답 그동안", received=NOW + timedelta(minutes=10))
    server.is_locked = False
    connect_company(config=desk.config, user=USER, password=PASSWORD, login=desk.login)
    desk.google.is_down = True
    report = desk.tick(NOW + timedelta(minutes=20))
    assert "답 그동안" in desk.alerts and report.status == "mail_down" and report.where == "Gmail"


# 회사 메일을 새로 연결하거나 끊어도 Gmail 이 보던 자리는 그대로
def test_company_box_does_not_reset_gmail(tmp_path, server):
    desk = TwoBoxes(tmp_path, server)
    desk.tick(NOW)
    before = desk.store.memo("mail.checked")
    disconnect_company(config=desk.config, login=desk.login)
    connect_company(config=desk.config, user=USER, password=PASSWORD, login=desk.login)
    assert desk.store.memo("mail.checked") == before and desk.store.memo("mail_imap.checked") is None


def test_which_boxes_are_watched(tmp_path, server):
    desk = TwoBoxes(tmp_path, server)
    settings = care_settings(desk.config)
    names = lambda: list(make_sources(config=desk.config, settings=settings, store=desk.store))
    assert names() == ["mail_imap"]                                         # Gmail 을 연결한 적 없음
    desk.store.set_memo("mail_connected", True)
    assert names() == ["mail", "mail_imap"]
    desk.config["mail"]["imap_enabled"] = False
    assert names() == ["mail"]


@pytest.mark.parametrize("values", [{"imap_host": "imap.a.example:993"}, {"imap_host": "https://a.example"}, {"imap_port": 0}, {"imap_web": "http://a.example"}])
def test_wrong_company_settings(tmp_path, values):
    with pytest.raises(ConfigError):
        care_settings(make_config(tmp_path, mail=values))
