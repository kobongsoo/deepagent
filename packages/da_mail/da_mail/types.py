#----------------------------------------------------------------------
# 메일 한 통의 모양과 메일함 약속 (DA-050) + 메일 원문 → Mail 바꾸기
# - 본문은 메모리에만 둔다. 첨부는 이름과 크기만 (받거나 열지 않음)
# - HTML 에서 보이지 않게 숨긴 글은 뺀다 => 사람 눈에 안 보이는 글로 모델에게 시키는 것을 줄이려고
#--------------------------------------------------------------------------------
# 호출 예시
# mail = mail_from_bytes(data=open('메일.eml', 'rb').read(), ref='1', company_addresses=['me@company.example'])
#--------------------------------------------------------------------------------
import email
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.policy import default as default_policy
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Protocol

from da_core import PortError, remove_hidden_characters

from .company import CompanyRule

__all__ = ["Mail", "MailAuthError", "MailSource", "build_mail", "html_to_text", "pick_body", "mail_from_bytes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_TEXT_CHARS = 20000                          # 메모리에 두는 본문의 상한 (모델에는 더 짧게 잘라 줌)
MIN_PLAIN_CHARS = 20                            # 글 본문이 이보다 짧고 HTML 이 있으면 HTML 쪽을 씀 ("HTML 로 보세요" 만 든 메일)
RECEIVER_HEADERS = ["to", "cc", "delivered-to", "x-original-to", "x-forwarded-to", "envelope-to"]
SKIP_TAGS = {"script", "style", "head", "title", "template", "noscript"}
VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
BLOCK_TAGS = {"p", "div", "tr", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "section", "ul", "ol"}
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$|!)|font-size\s*:\s*[01](?:\.\d+)?(?:px|pt|em|rem|%)?\s*(?:;|$|!)"
                          r"|(?:max-)?(?:height|width)\s*:\s*0(?:px)?\s*(?:;|$|!)|mso-hide\s*:\s*all|text-indent\s*:\s*-\d{3,}"
                          r"|(?:^|;)\s*color\s*:\s*(?:#fff(?:fff)?|white|transparent)\s*(?:;|$|!)", re.IGNORECASE)


# 로그인이 풀림 => 다시 연결할 때까지 쉼
class MailAuthError(PortError):
    def __init__(self, message:str):
        super().__init__("mail", message)


@dataclass
class Mail:
    ref:str                                     # 메일함에서 이 메일을 가리키는 번호
    thread:str                                  # 대화 번호 (없으면 ref)
    message_id:str                              # 메일마다 하나뿐인 값 => 양쪽 메일함의 겹침을 막음
    sender:str                                  # 보낸 사람 이름 (없으면 주소)
    sender_address:str
    title:str
    text:str
    received:datetime                           # 메일함에 들어온 때
    is_company:bool = False                     # 회사 주소로 온 메일 (FR-007)
    is_bulk:bool = False                        # 대량 발송 표시
    is_automatic:bool = False                   # 자동으로 보낸 표시
    is_colleague:bool = False                   # [bong][2027-01-02] 보낸 사람이 적어 둔 회사 도메인
    labels:list[str] = field(default_factory=list)
    attachments:list[tuple[str, int]] = field(default_factory=list)       # [('견적서.pdf', 12345)]
    link:str = ""


# 메일함이 지킬 약속 => Gmail · 연습용 · (나중에) IMAP. 쓰는 함수가 하나도 없음
class MailSource(Protocol):
    def new_refs(self, since:datetime, always_from:list[str]=[])->list[str]: ...      # always_from = 늘 알릴 사람들의 주소
    def read(self, ref:str)->Mail | None: ...
    def is_answered(self, thread:str, since:datetime)->bool: ...


#######################################################################################################
# HTML → 보이는 글
#######################################################################################################
class _VisibleText(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts:list = []
        self.stack:list = []                    # (태그, 숨김인지)

    def _is_hidden(self)->bool:
        return any(is_hidden for _, is_hidden in self.stack)

    def handle_starttag(self, tag, attrs):
        if tag in BLOCK_TAGS or tag == "br":
            self.parts.append("\n")
        if tag in VOID_TAGS:
            return
        values = {name: value or "" for name, value in attrs}
        is_hidden = tag in SKIP_TAGS or "hidden" in values or HIDDEN_STYLE.search(values.get("style", "")) is not None or values.get("aria-hidden") == "true"
        self.stack.append((tag, is_hidden))

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK_TAGS or tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        # 닫는 태그가 빠진 메일이 많음 => 같은 태그가 열린 데까지만 닫음
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if not self._is_hidden():
            self.parts.append(data)


def html_to_text(html:str)->str:
    reader = _VisibleText()
    reader.feed(html)
    reader.close()
    return _tidy("".join(reader.parts))


#----------------------------------------------------------------------
# 메일의 조각들에서 본문 고르기 (FR-030)
# - 같은 글의 두 모양(multipart/alternative)이면 글자 쪽, 이어진 조각들이면 차례대로 모두
# - 출처 : 조각을 차례로 보는 방식은 OpenUltron 의 connectors/gmail.py 를 보고 다시 씀 (THIRD_PARTY.md)
# -in : node = ('text/plain' | 'text/html', 글) 또는 ('multipart/…', [node, …])
#----------------------------------------------------------------------
def pick_body(node:tuple)->str:
    kind, content = node
    if kind == "text/html":
        return html_to_text(content)
    if not kind.startswith("multipart/"):
        return _tidy(content)
    if kind == "multipart/alternative":
        plain = "".join(pick_body(child) for child in content if child[0] == "text/plain")
        others = [pick_body(child) for child in content if child[0] != "text/plain"]
        return max(others + [plain], key=len) if len(plain) < MIN_PLAIN_CHARS else plain
    bodies:list = []
    for child in content:
        body = pick_body(child)
        flat = "".join(body.split())
        if flat == "" or any(flat in "".join(other.split()) for other in bodies):       # 같은 글을 두 모양으로 붙여 보낸 메일
            continue
        bodies = [other for other in bodies if "".join(other.split()) not in flat] + [body]
    return "\n\n".join(bodies)


# 빈 줄 · 빈칸을 줄이고 보이지 않는 글자를 뺌
def _tidy(text:str)->str:
    lines = [" ".join(line.split()) for line in remove_hidden_characters(text).splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# '=?UTF-8?B?…?=' 모양의 머리말 풀기
def _plain_header(value:str)->str:
    text = str(value or "")
    if "=?" in text:
        try:
            text = str(make_header(decode_header(text)))
        except (LookupError, ValueError):
            pass
    return " ".join(remove_hidden_characters(text).split())


#----------------------------------------------------------------------
# 읽어 온 조각들 → Mail (Gmail · 메일 원문이 함께 씀)
# -in : headers = [('From', '이부장 <lee@gaon.example>'), …], plain · html = 본문, received = 들어온 때
# -in : company_addresses = 회사 주소들 (이 주소로 온 것은 회사 메일)
#----------------------------------------------------------------------
def build_mail(ref:str, thread:str, headers:list[tuple[str, str]], plain:str, html:str, received:datetime, company_addresses:list[str],
               labels:list[str] | None=None, attachments:list | None=None, link:str="")->Mail:
    values:dict[str, list] = {}
    for name, value in headers:
        values.setdefault(name.lower(), []).append(str(value))

    def first(name:str)->str:
        return values.get(name, [""])[0]

    company = CompanyRule(company_addresses)                # [bong][2027-01-02] '@도메인' 도 적을 수 있음
    name, address = parseaddr(_plain_header(first("from")))
    # 자동전달하며 보낸 사람이 내 회사 주소로 바뀐 메일 => 답 받을 주소가 원래 보낸 사람
    reply_name, reply_address = parseaddr(_plain_header(first("reply-to")))
    #   도메인으로 견주지 않음 => 답 받을 주소를 밖으로 적은 동료의 메일까지 바뀜
    if address.lower() in company.addresses and reply_address != "" and not company.has(reply_address):
        name, address = reply_name, reply_address
    receivers = {one.lower() for _, one in getaddresses([text for header in RECEIVER_HEADERS for text in values.get(header, [])])}
    text = _tidy(plain)
    if len(text) < MIN_PLAIN_CHARS and html.strip() != "":
        text = html_to_text(html)
    automatic = first("auto-submitted").strip().lower()
    precedence = first("precedence").strip().lower()
    return Mail(ref=ref, thread=thread or ref, message_id=first("message-id").strip() or ref, sender=name or address or "(보낸 사람 없음)", sender_address=address.lower(),
                title=_plain_header(first("subject")) or "(제목 없음)", text=text[:MAX_TEXT_CHARS], received=received, is_company=any(company.has(one) for one in receivers),
                is_bulk="list-unsubscribe" in values or "list-id" in values or precedence in ["bulk", "list", "junk"],
                is_automatic=automatic not in ["", "no"] or "x-autoreply" in values, is_colleague=company.has_domain(address), labels=list(labels or []), attachments=list(attachments or []), link=link)


#----------------------------------------------------------------------
# 메일 원문(.eml) → Mail
# -option : received = 들어온 때 (없으면 Date 머리말)
#----------------------------------------------------------------------
def mail_from_bytes(data:bytes, ref:str, company_addresses:list[str], thread:str="", received:datetime | None=None, link:str="")->Mail:
    message = email.message_from_bytes(data, policy=default_policy)
    attachments:list = []

    def node_of(part)->tuple:
        if part.is_multipart():
            if part.get_content_maintype() == "multipart":
                return part.get_content_type(), [node_of(child) for child in part.get_payload()]
            return "multipart/mixed", [node_of(child) for child in part.get_payload()]          # 안에 든 전달 메일
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            attachments.append((_plain_header(name or "(이름 없음)"), len(part.get_payload(decode=True) or b"")))
        elif part.get_content_type() in ["text/plain", "text/html"]:
            try:
                text = part.get_content()
            except (LookupError, ValueError):   # 모르는 글자표
                text = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
            return part.get_content_type(), text
        return "text/plain", ""

    body = pick_body(node_of(message))
    if received is None:
        try:
            received = parsedate_to_datetime(str(message["Date"]))
        except (TypeError, ValueError):
            received = datetime.now(timezone.utc)
        if received.tzinfo is None:
            received = received.replace(tzinfo=timezone.utc)
    return build_mail(ref=ref, thread=thread, headers=[(name, str(value)) for name, value in message.items()], plain=body, html="",
                      received=received, company_addresses=company_addresses, attachments=attachments, link=link)
