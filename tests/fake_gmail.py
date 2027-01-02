#----------------------------------------------------------------------
# 가짜 구글 (DA-050 T013) — 로그인 · 메일 목록 · 한 통 · 대화를 메모리에서 흉내 냄. 메일은 모두 지어낸 것
# - httpx.MockTransport 로 끼워 넣으므로 밖에 접속하지 않음
#--------------------------------------------------------------------------------
# 호출 예시
# google = FakeGoogle();  google.add(title='회의', text='…', received=now)
# login = google.login(tmp_path);  source = google.source(login)
#--------------------------------------------------------------------------------
import base64
import json
import re
from datetime import datetime
from urllib.parse import parse_qs, unquote

import httpx

from da_mail import GMAIL_SCOPE, GmailSource, GoogleLogin, Vault

URLS = {"auth": "https://auth.example/o", "token": "https://token.example/t", "revoke": "https://token.example/r"}
API = "https://mail.example/me"
MY_ADDRESS = "me@hanbit.example"


# 메모리에만 있는 보관함
class MemoryKeyring:
    def __init__(self):
        self.values:dict = {}

    def get_password(self, service, name):
        return self.values.get((service, name))

    def set_password(self, service, name, value):
        self.values[(service, name)] = value

    def delete_password(self, service, name):
        self.values.pop((service, name), None)


def encode(text:str, charset:str="utf-8")->str:
    return base64.urlsafe_b64encode(text.encode(charset)).decode("ascii").rstrip("=")


class FakeGoogle:

    def __init__(self):
        self.mails:dict = {}
        self.requests:list = []                 # (방법, 주소, 보낸 값)
        self.scope = GMAIL_SCOPE
        self.is_revoked = False                 # True 면 새로고침 열쇠를 거절
        self.is_down = False
        self.now:datetime | None = None         # 이때까지 온 메일만 보임 (None = 모두)
        self.access = 0
        self.keyring = MemoryKeyring()
        self.transport = httpx.MockTransport(self._answer)

    def add(self, title:str, text:str="", sender:str="가온상사 이부장 <lee@gaon.example>", received:datetime | None=None, html:str="", thread:str="", message_id:str="",
            headers:dict | None=None, labels:list | None=None, attachment:str="", charset:str="utf-8", to:str=MY_ADDRESS)->str:
        ref = f'm{len(self.mails) + 1:03d}'
        parts:list = []
        for mime, body in [("text/plain", text), ("text/html", html)]:
            if body != "":
                parts.append({"mimeType": mime, "headers": [{"name": "Content-Type", "value": f'{mime}; charset="{charset}"'}], "body": {"data": encode(body, charset), "size": len(body)}})
        if attachment != "":
            parts.append({"mimeType": "application/pdf", "filename": attachment, "body": {"attachmentId": "a1", "size": 1234}})
        rows = {"From": sender, "To": to, "Subject": title, "Message-ID": message_id or f'<{ref}@gaon.example>', **(headers or {})}
        self.mails[ref] = {"id": ref, "threadId": thread or f't{ref}', "labelIds": labels if labels is not None else ["INBOX", "UNREAD"],
                           "internalDate": str(int(received.timestamp() * 1000)), "snippet": text[:50],
                           "payload": {"mimeType": "multipart/mixed", "headers": [{"name": name, "value": value} for name, value in rows.items()], "parts": parts}}
        return ref

    def _answer(self, request:httpx.Request)->httpx.Response:
        url = str(request.url)
        form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        self.requests.append((request.method, url, form))
        if self.is_down:
            return httpx.Response(503, text="down")
        if url.startswith(URLS["revoke"]):
            self.is_revoked = True
            return httpx.Response(200, json={})
        if url.startswith(URLS["token"]):
            if self.is_revoked:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.access += 1
            body = {"access_token": f'ACCESS-SECRET-{self.access}', "expires_in": 3599, "scope": self.scope, "token_type": "Bearer"}
            if form["grant_type"] == "authorization_code":
                body["refresh_token"] = "REFRESH-SECRET"
            return httpx.Response(200, json=body)
        if request.headers.get("Authorization") != f'Bearer ACCESS-SECRET-{self.access}' or self.is_revoked:
            return httpx.Response(401, json={})
        path = unquote(request.url.path).removeprefix("/me")
        if path == "/profile":
            return httpx.Response(200, json={"emailAddress": MY_ADDRESS})
        if path == "/messages":
            after = int(re.search(r"after:(\d+)", request.url.params["q"])[1])
            found = [row for row in self.mails.values() if int(row["internalDate"]) >= after * 1000 and "SENT" not in row["labelIds"]
                     and (self.now is None or int(row["internalDate"]) <= self.now.timestamp() * 1000)]
            # 받은편지함만 찾는 말이면 그 표시가 있는 것만. {to:…} 이면 받는 사람이 맞는 것만
            query = request.url.params["q"]
            if "in:inbox" in query:
                found = [row for row in found if "INBOX" in row["labelIds"]]
            wanted = re.findall(r"\bto:([^\s}]+)", query)
            if len(wanted) > 0:
                found = [row for row in found if any(header["name"] in ["To", "Cc"] and any(header["value"] == place or header["value"].endswith("@" + place) for place in wanted) for header in row["payload"]["headers"])]
            found.sort(key=lambda row: -int(row["internalDate"]))               # Gmail 처럼 새것부터
            start, size = int(request.url.params.get("pageToken", 0)), 100
            body = {"messages": [{"id": row["id"], "threadId": row["threadId"]} for row in found[start:start + size]]}
            if len(found) > start + size:
                body["nextPageToken"] = str(start + size)
            return httpx.Response(200, json=body)
        if path.startswith("/messages/"):
            row = self.mails.get(path.split("/")[2])
            return httpx.Response(404, json={}) if row is None else httpx.Response(200, json=row)
        if path.startswith("/threads/"):
            return httpx.Response(200, json={"messages": [row for row in self.mails.values() if row["threadId"] == path.split("/")[2]
                                                            and (self.now is None or int(row["internalDate"]) <= self.now.timestamp() * 1000)]})
        return httpx.Response(404, json={})

    def login(self, folder, is_connected:bool=True)->GoogleLogin:
        path = folder / "google_client.json"
        path.write_text(json.dumps({"installed": {"client_id": "client-id", "client_secret": "CLIENT-SECRET"}}), encoding="utf-8")
        vault = Vault(backend=self.keyring)
        if is_connected:
            vault.put("gmail", {"refresh_token": "REFRESH-SECRET"})
        return GoogleLogin(client_file=str(path), vault=vault, urls=URLS, transport=self.transport)

    def source(self, login:GoogleLogin, company_addresses:list | None=None, query:str="in:inbox")->GmailSource:
        return GmailSource(login=login, query=query, company_addresses=company_addresses or [], api_url=API, transport=self.transport)
