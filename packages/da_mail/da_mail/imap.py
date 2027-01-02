#----------------------------------------------------------------------
# 회사 메일 서버를 IMAP 으로 바로 읽기 (DA-050 US4) — 읽기 전용
# - 처음부터 암호화(SSL/TLS)로만 잇는다. 암호화하지 않는 서버 · 믿을 수 없는 인증서는 거부 (FR-005)
# - 받은편지함을 EXAMINE 으로 열고 BODY.PEEK 로 읽는다 => 읽음 표시가 바뀌지 않음. 옮기기 · 지우기 · 표시 · 보내기는 만들지 않음
# - 주소와 비밀번호는 운영체제의 비밀 보관함에만 둔다
# - 출처 : https://www.rfc-editor.org/rfc/rfc3501 (표준 라이브러리 imaplib 사용, 설치할 것 없음)
#--------------------------------------------------------------------------------
# 호출 예시
# login = ImapLogin(vault=Vault())
# login.connect(host='imap.company.example', port=993, user='me@company.example', password='…')
# source = ImapSource(login=login, company_addresses=[]);  source.new_refs(since=어제);  source.close()
#--------------------------------------------------------------------------------
import contextlib
import imaplib
import re
import ssl
from dataclasses import replace
from datetime import datetime, timedelta

from da_core import PortError

from .types import Mail, MailAuthError, mail_from_bytes
from .vault import Vault

__all__ = ["IMAP_PREFIX", "ImapLogin", "ImapSource"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
VAULT_NAME = "imap"                             # 보관함 안의 이름 (Gmail 열쇠와 따로)
IMAP_PREFIX = "imap:"                           # 메일 번호 앞에 붙임 => Gmail 번호와 섞이지 않게
REF_PATTERN = re.compile(r"imap:(\d+)\.(\d+)")  # imap:메일함판.번호 (판이 바뀌면 번호가 다른 메일을 가리킴)
TIMEOUT_SEC = 20
MAX_MAILS = 500                                 # 한 번에 줄 세울 상한 (Gmail 과 같음)
MAX_READ_BYTES = 1024 * 1024                    # 한 통에서 앞의 이만큼만 읽음 => 큰 첨부를 내려받지 않게. 본문은 앞쪽에 있음
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]       # 컴퓨터의 언어와 상관없이 영어로
BUSY_MARKS = ["[UNAVAILABLE]", "[INUSE]", "[LIMIT]", "[SERVERBUG]"]                                  # 비밀번호 탓이 아닌 거절
LOGIN_HELP = "회사 메일에 로그인하지 못했습니다. 주소와 비밀번호를 확인해 주세요. 메일 프로그램(IMAP)용 비밀번호를 따로 정하는 회사도 있습니다"


#----------------------------------------------------------------------
# 서버에 잇고 로그인 -in : account = {'host', 'port', 'user', 'password'}
# -option : context = 시험에서 바꿔 넣는 암호화 설정 (default=None → 운영체제가 믿는 인증서만)
# -out: 로그인한 imaplib 연결. 비밀번호가 틀리면 MailAuthError, 그 밖은 PortError (서버의 말은 옮기지 않음)
#----------------------------------------------------------------------
def _open_box(account:dict, context:ssl.SSLContext | None=None)->imaplib.IMAP4_SSL:
    # 1) 암호화 연결
    try:
        box = imaplib.IMAP4_SSL(account["host"], account["port"], ssl_context=context or ssl.create_default_context(), timeout=TIMEOUT_SEC)
    except ssl.SSLCertVerificationError:
        raise PortError("mail", "회사 메일 서버의 인증서를 믿을 수 없어 연결하지 않습니다. 서버 주소를 확인해 주세요") from None
    except ssl.SSLError:
        raise PortError("mail", "이 서버 · 포트는 처음부터 암호화(SSL/TLS)로 연결할 수 없어 거부합니다. 보통 993 포트를 씁니다") from None
    except (OSError, imaplib.IMAP4.error) as e:
        raise PortError("mail", f'회사 메일 서버에 연결하지 못했습니다. 서버 주소와 포트를 확인해 주세요 ({type(e).__name__})') from None
    # 2) 로그인
    try:
        box.login(account["user"], account["password"])
    except imaplib.IMAP4.abort:
        raise PortError("mail", "회사 메일 서버가 연결을 끊었습니다") from None
    except imaplib.IMAP4.error as e:
        is_busy = any(mark in str(e).upper() for mark in BUSY_MARKS)
        _close_box(box)
        if is_busy:
            raise PortError("mail", "회사 메일 서버가 바빠 로그인을 받지 않습니다") from None
        raise MailAuthError(LOGIN_HELP) from None
    except UnicodeEncodeError:
        _close_box(box)
        raise PortError("mail", "주소와 비밀번호는 영문 · 숫자 · 기호여야 합니다") from None
    except OSError as e:
        raise PortError("mail", f'회사 메일 서버가 답하지 않습니다 ({type(e).__name__})') from None
    return box


def _close_box(box):
    with contextlib.suppress(OSError, imaplib.IMAP4.error):
        box.logout()


#######################################################################################################
# 연결 정보 (보관함)
#######################################################################################################
class ImapLogin:

    def __init__(self, vault:Vault, context:ssl.SSLContext | None=None):
        self.vault = vault
        self.context = context

    #------------------------------------------------------------------
    # 연결하기 => 실제로 로그인해 받은편지함까지 열어 보고, 되면 보관함에 넣음
    #------------------------------------------------------------------
    def connect(self, host:str, port:int, user:str, password:str):
        if host == "" or user == "" or password == "":
            raise PortError("mail", "서버 주소 · 메일 주소 · 비밀번호를 모두 적어 주세요")
        # 줄바꿈이 들면 서버에 다른 명령을 보낼 수 있음
        if any(ord(letter) < 32 for letter in host + user + password):
            raise PortError("mail", "주소와 비밀번호에 줄바꿈을 넣을 수 없습니다")
        account = {"host": host, "port": port, "user": user, "password": password}
        source = ImapSource(login=self, company_addresses=[], account=account)
        try:
            source.check()
        finally:
            source.close()
        self.vault.put(VAULT_NAME, account)

    def account(self)->dict:
        account = self.vault.get(VAULT_NAME)
        if account is None:
            raise MailAuthError("회사 메일이 연결되지 않았습니다")
        return account

    def is_connected(self)->bool:
        return self.vault.get(VAULT_NAME) is not None

    def disconnect(self):
        self.vault.drop(VAULT_NAME)


#######################################################################################################
# 메일 읽기 (MailSource 약속)
#######################################################################################################
class ImapSource:

    # -in : company_addresses = 회사 메일 주소 설정 (같은 회사 사람인지 볼 때만 씀. 이 메일함의 메일은 모두 회사 메일로 봄)
    # -option : web_url = 카드의 [메일 열기] 가 여는 웹메일 첫 화면 ('' = 단추 없음), account = 아직 보관함에 넣지 않은 연결 정보
    def __init__(self, login:ImapLogin, company_addresses:list[str], web_url:str="", account:dict | None=None):
        self.login = login
        self.company_addresses = company_addresses
        self.web_url = web_url
        self._account = account
        self._box = None
        self._version = ""                      # 메일함 판 (UIDVALIDITY)

    # 이 메일함의 주소 (아이디만 적는 서버면 '')
    def address(self)->str:
        user = self._account_now()["user"]
        return user.lower() if "@" in user else ""

    def check(self):
        self._open()

    def close(self):
        if self._box is not None:
            _close_box(self._box)
        self._box = None

    def _account_now(self)->dict:
        if self._account is None:
            self._account = self.login.account()
        return self._account

    # 받은편지함을 읽기 전용으로 엶 (한 번 살피는 동안 연결 하나를 같이 씀)
    def _open(self):
        if self._box is not None:
            return self._box
        box = _open_box(account=self._account_now(), context=self.login.context)
        try:
            status, _ = box.select("INBOX", readonly=True)          # EXAMINE
            version = box.response("UIDVALIDITY")[1]
        except (OSError, imaplib.IMAP4.error) as e:
            _close_box(box)
            raise PortError("mail", f'회사 메일의 받은편지함을 열지 못했습니다 ({type(e).__name__})') from None
        if status != "OK":
            _close_box(box)
            raise PortError("mail", "회사 메일의 받은편지함을 열지 못했습니다")
        self._version = version[0].decode() if version and version[0] else "0"
        self._box = box
        return box

    # 명령 하나 -out: 서버가 준 조각들. 도중에 끊기면 PortError (다음 살피기에서 다시 이음)
    def _ask(self, command:str, *words)->list:
        box = self._open()
        try:
            status, rows = box.uid(command, *words)
        except (OSError, imaplib.IMAP4.error) as e:
            self.close()
            raise PortError("mail", f'회사 메일 서버가 답하지 않습니다 ({type(e).__name__})') from None
        if status != "OK":
            raise PortError("mail", "회사 메일 서버가 부탁을 거절했습니다")
        return [row for row in rows if row is not None]

    #------------------------------------------------------------------
    # 그 뒤에 온 메일 번호들 (먼저 온 것부터)
    # => 서버의 찾기는 날짜까지만 가르므로 하루 넉넉히 찾고, 들어온 시각으로 다시 고름
    #------------------------------------------------------------------
    def new_refs(self, since:datetime, always_from:list[str]=[])->list[str]:
        day = since - timedelta(days=1)
        found = self._ask("SEARCH", "SINCE", f'{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}')
        numbers = sorted({int(number) for row in found for number in row.split()})[-MAX_MAILS:]
        if len(numbers) == 0:
            return []
        rows = self._ask("FETCH", ",".join(str(number) for number in numbers), "(UID INTERNALDATE)")
        refs:list = []
        for row in rows:
            head = _head_of([row])
            number = re.search(rb"\bUID (\d+)", head)
            received = _received_of(head)
            if number is not None and received is not None and received >= since:
                refs.append((received, int(number[1])))
        return [f'{IMAP_PREFIX}{self._version}.{number}' for _, number in sorted(refs)]

    # 메일 번호 → 서버의 번호 (다른 메일함의 것이거나 메일함 판이 바뀌었으면 None)
    def _number_of(self, ref:str)->str | None:
        found = REF_PATTERN.fullmatch(ref)
        if found is None:
            return None
        self._open()
        return found[2] if found[1] == self._version else None

    # 메일 한 통 (지워졌으면 None)
    def read(self, ref:str)->Mail | None:
        number = self._number_of(ref)
        if number is None:
            return None
        rows = self._ask("FETCH", number, f'(UID INTERNALDATE BODY.PEEK[]<0.{MAX_READ_BYTES}>)')
        bodies = [row[1] for row in rows if isinstance(row, tuple)]
        if len(bodies) == 0:
            return None
        mail = mail_from_bytes(data=bodies[0], ref=ref, company_addresses=self.company_addresses, thread=ref, received=_received_of(_head_of(rows)), link=self.web_url)
        if len(bodies[0]) >= MAX_READ_BYTES:            # 잘린 마지막 첨부의 크기는 틀리므로 모름(0)으로
            mail.attachments = [(name, 0) for name, _ in mail.attachments]
        return replace(mail, is_company=True)

    # 내가 답했는지 => 답장하면 메일 프로그램이 원래 메일에 붙이는 표시(\Answered)를 봄
    def is_answered(self, thread:str, since:datetime)->bool:
        number = self._number_of(thread)
        if number is None:
            return False
        return b"\\ANSWERED" in _head_of(self._ask("FETCH", number, "(UID FLAGS)")).upper()


# 서버의 답에서 메일 글을 뺀 머리 부분만 이어 붙임
def _head_of(rows:list)->bytes:
    return b" ".join(row[0] if isinstance(row, tuple) else row for row in rows)


# 들어온 시각 (못 읽으면 None)
def _received_of(head:bytes)->datetime | None:
    found = re.search(rb'INTERNALDATE "([ \d]\d)-(\w{3})-(\d{4}) (\d\d:\d\d:\d\d ?[+-]\d{4})"', head)
    if found is None:
        return None
    day, month, year, clock = (part.decode() for part in found.groups())
    if month.title() not in MONTHS:
        return None
    return datetime.strptime(f'{year}-{MONTHS.index(month.title()) + 1}-{int(day)} {clock.replace(" ", "")}', "%Y-%m-%d %H:%M:%S%z").astimezone()
