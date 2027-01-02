#----------------------------------------------------------------------
# Gmail 읽기 (DA-050) — gmail.readonly 로 목록 · 한 통 · 대화만 부른다 (모두 GET)
# - 새 메일은 '정한 검색말 + 언제 이후' 로 찾는다 => 라벨 · 받는 주소 조건(FR-007)을 그대로 쓰고, 오래 꺼 두어도 따로 다룰 것이 없음
# - 첨부는 받지 않는다 (이름과 크기만 옴)
# - 출처 : https://developers.google.com/workspace/gmail/api/reference/rest
#--------------------------------------------------------------------------------
# 호출 예시
# source = GmailSource(login=login, query='in:inbox', company_addresses=[])
# for ref in source.new_refs(since=어제): mail = source.read(ref)
#--------------------------------------------------------------------------------
import base64
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

from da_core import PortError

from .company import CompanyRule
from .types import Mail, build_mail, pick_body

__all__ = ["GmailSource"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
API_URL = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT_SEC = 20
PAGE_SIZE = 100
MAX_PAGES = 5                                   # 한 번에 500통까지 => 아주 오래 꺼 두었을 때의 상한

REFUSAL_WAITS = [2, 5]                          # 잠깐 거절하면 이만큼 쉬고 다시 (두 번까지, FR-029)
PLAIN_ADDRESS = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+")       # 검색말에 넣어도 되는 주소 모양 (보낸 사람 주소는 남이 쓴 글)


class GmailSource:

    # -in : login = GoogleLogin (token 함수), query = Gmail 검색말
    # -option : api_url · transport = 시험에서 바꿔 넣음
    def __init__(self, login, query:str, company_addresses:list[str], api_url:str=API_URL, transport=None, sleep=time.sleep):
        self.login = login
        self.query = query
        self.company_addresses = company_addresses
        self.api_url = api_url
        self.transport = transport
        self.sleep = sleep
        self._address = ""

    #------------------------------------------------------------------
    # 읽기 하나 -out: 답 dict (404 면 None). 열쇠가 끝났으면 한 번만 새로 받아 다시
    #------------------------------------------------------------------
    def _get(self, path:str, params:dict)->dict | None:
        refusals, is_renewed = 0, False
        while True:
            token = self.login.token(is_forced=is_renewed)
            try:
                with httpx.Client(timeout=TIMEOUT_SEC, transport=self.transport) as client:
                    response = client.get(self.api_url + path, params=params, headers={"Authorization": f'Bearer {token}'})
            except httpx.HTTPError as e:
                raise PortError("mail", f'Gmail 에 연결하지 못했습니다 ({type(e).__name__})') from None
            if response.status_code == 401 and not is_renewed:
                is_renewed = True
                continue
            if _is_brief_refusal(response) and refusals < len(REFUSAL_WAITS):
                self.sleep(REFUSAL_WAITS[refusals])
                refusals += 1
                continue
            break
        if response.status_code == 404:
            return None
        # [bong][2027-01-02] 구글 프로젝트에서 Gmail API 를 켜지 않음 => 기다려도 낫지 않으므로 까닭을 따로 알림
        if response.status_code == 403 and "accessNotConfigured" in response.text:
            raise PortError("mail_api", "구글 프로젝트에서 Gmail API 가 꺼져 있습니다")
        if response.status_code != 200:
            raise PortError("mail", f'Gmail 이 답하지 않았습니다 ({response.status_code})')
        try:
            return response.json()
        except ValueError:
            raise PortError("mail", "Gmail 의 답을 읽지 못했습니다") from None

    # 연결한 주소 (내가 보낸 메일을 가리고, 메일 열기 주소를 만들 때)
    def address(self)->str:
        if self._address == "":
            self._address = str((self._get("/profile", {}) or {}).get("emailAddress", "")).lower()
        return self._address

    # 그 뒤에 온 메일 번호들 (먼저 온 것부터)
    # -option : always_from = 늘 알릴 사람들 => 검색말이 광고함을 빼더라도 이 사람들의 메일은 찾음
    def new_refs(self, since:datetime, always_from:list[str]=[])->list[str]:
        # [bong][2027-01-02] 회사 메일 주소를 적었으면 그 범위만, *.* 면 모두 (FR-034) => 받은편지함을 건너뛰게 정리한 회사 메일도 찾음
        refs = self._search(query=CompanyRule(self.company_addresses).search_words(self.query), since=since)
        people = [address for address in always_from if PLAIN_ADDRESS.fullmatch(address) is not None]
        if len(people) > 0:
            refs += [ref for ref in self._search(query=f'in:inbox from:({" OR ".join(people)})', since=since) if ref not in refs]
        return refs

    def _search(self, query:str, since:datetime)->list[str]:
        refs:list = []
        params = {"q": f'{query} after:{int(since.timestamp())}'.strip(), "maxResults": PAGE_SIZE}
        for _ in range(MAX_PAGES):
            body = self._get("/messages", params) or {}
            refs += [row["id"] for row in body.get("messages", [])]
            if not body.get("nextPageToken"):
                break
            params["pageToken"] = body["nextPageToken"]
        return refs[::-1]

    # 메일 한 통 (지워졌으면 None)
    def read(self, ref:str)->Mail | None:
        body = self._get(f'/messages/{quote(ref, safe="")}', {"format": "full"})
        if body is None:
            return None
        payload = body.get("payload", {})
        attachments:list = []
        text = pick_body(_node_of(part=payload, attachments=attachments))
        received = datetime.fromtimestamp(int(body.get("internalDate", 0)) / 1000, tz=timezone.utc).astimezone()
        thread = body.get("threadId", ref)
        return build_mail(ref=ref, thread=thread, headers=[(row["name"], row["value"]) for row in payload.get("headers", [])],
                          plain=text or str(body.get("snippet", "")), html="",
                          received=received, company_addresses=self.company_addresses, labels=body.get("labelIds", []), attachments=attachments,
                          link=f'https://mail.google.com/mail/?authuser={quote(self.address())}#all/{thread}')

    # 그 대화에 내가 보낸 메일이 뒤에 있는지 -in : since = 메일을 받은 때
    def is_answered(self, thread:str, since:datetime)->bool:
        body = self._get(f'/threads/{quote(thread, safe="")}', {"format": "minimal"}) or {}
        received_ms = since.timestamp() * 1000
        return any("SENT" in row.get("labelIds", []) and int(row.get("internalDate", 0)) > received_ms for row in body.get("messages", []))


# 메일의 조각들 → pick_body 가 받는 모양. 첨부는 이름과 크기만 attachments 에
def _node_of(part:dict, attachments:list)->tuple:
    mime, body = part.get("mimeType", ""), part.get("body", {})
    if part.get("filename"):
        attachments.append((part["filename"], int(body.get("size", 0))))
        return "text/plain", ""
    if part.get("parts"):
        return mime if mime.startswith("multipart/") else "multipart/mixed", [_node_of(part=child, attachments=attachments) for child in part["parts"]]
    if mime in ["text/plain", "text/html"] and body.get("data"):
        headers = {row["name"].lower(): row["value"] for row in part.get("headers", [])}
        return mime, _decode(data=body["data"], content_type=headers.get("content-type", ""))
    return "text/plain", ""


# 잠깐 거절한 것인지 => 너무 자주 물음(429 · 403 의 두 까닭), 구글이 이따금 내는 400 failedPrecondition
# - 출처 : OpenJarvis connectors/gmail.py 의 판단을 보고 다시 씀 (THIRD_PARTY.md). 권한 없음 · 하루 한도는 다시 하지 않음
def _is_brief_refusal(response:httpx.Response)->bool:
    if response.status_code == 429:
        return True
    if response.status_code not in [400, 403]:
        return False
    try:
        error = response.json()["error"]
        reasons = {row.get("reason") for row in error.get("errors", [])} | {error.get("status")}
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    wanted = {"rateLimitExceeded", "userRateLimitExceeded"} if response.status_code == 403 else {"failedPrecondition", "FAILED_PRECONDITION"}
    return len(reasons & wanted) > 0


# 본문 풀기 => UTF-8 이 아니면 적힌 글자표, 그래도 안 되면 한국어 옛 글자표
def _decode(data:str, content_type:str)->str:
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    written = ""
    if "charset=" in content_type.lower():
        written = content_type.lower().split("charset=", 1)[1].split(";")[0].strip(" \"'")
    for charset in ["utf-8", written, "cp949"]:
        try:
            if charset:
                return raw.decode(charset)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")
