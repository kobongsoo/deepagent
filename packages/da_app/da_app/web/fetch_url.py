#----------------------------------------------------------------------
# 주소로 파일 받기 (DA-024 US6 · FR-011) — 서버가 대신 접속하므로, 허락한 곳에만 가도록 접속을 직접 한다
# - 설정 [web.search].url_hosts 에 적은 서버만. 비면 꺼짐
# - 이름이 가리키는 IP 를 먼저 보고, 본 그 IP 로 접속한다 (이름을 두 번 물으면 그 사이에 다른 IP 로 바뀔 수 있음)
# - 이 컴퓨터 · 사내 주소면 거절. 사내 자료 서버는 url_private_nets 에 그 대역을 적었을 때만
# - 옮겨 간 주소(redirect)도 처음부터 다시 검사
# - 표준 라이브러리만 씀. 환경 변수의 프록시는 쓰지 않음
# - [bong][2027-01-02] 주소 · IP 검사와 접속은 da_core/safe_url.py 로 옮김 (조사 보고 DA-051 과 함께 씀)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# fetcher = UrlFetcher(hosts=['files.example.com'], private_nets=[], timeout_sec=1800)
# opened = await asyncio.to_thread(fetcher.open, 'https://files.example.com/회의.mp4')
# opened.name · opened.size · opened.read(1024 * 1024) · opened.close()
#--------------------------------------------------------------------------------
import http.client
import os
import time
from email.message import Message
from urllib.parse import unquote

# [bong][2027-01-02] 주소 검사를 함께 쓰기 (DA-051)
from da_core import FetchError, SafeOpener

__all__ = ["FetchError", "OpenedUrl", "UrlFetcher"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
NOT_FILE_TEXT = "파일을 바로 가리키는 주소만 됩니다 (웹 페이지 · 동영상 사이트 주소는 안 됨)"


#######################################################################################################
# 열린 응답 하나
#######################################################################################################
class OpenedUrl:

    # -in : connection · response = http.client 의 것, name = 파일 이름, size = 알린 크기(0 = 모름), deadline = 이때까지 (monotonic)
    def __init__(self, connection, response, name:str, size:int, deadline:float):
        self.connection = connection
        self.response = response
        self.name = name
        self.size = size
        self.deadline = deadline
        self.received = 0

    # 다음 조각 (끝이면 b'')
    def read(self, count:int)->bytes:
        if time.monotonic() > self.deadline:
            raise FetchError("받는 시간이 상한을 넘었습니다")
        try:
            data = self.response.read1(count)
        except (OSError, http.client.HTTPException) as e:
            raise FetchError("받는 도중에 끊겼습니다") from e
        self.received += len(data)
        if data == b"" and self.size > 0 and self.received < self.size:
            raise FetchError("받는 도중에 끊겼습니다")
        return data

    def close(self):
        self.connection.close()


#######################################################################################################
# 받기
#######################################################################################################
class UrlFetcher(SafeOpener):

    # -in : hosts = ['files.example.com', 'files.example.com:8443'], private_nets = 허락한 사내 대역 [ip_network], timeout_sec = 모두 합친 상한
    def __init__(self, hosts:list[str], private_nets:list, timeout_sec:float):
        super().__init__(private_nets=private_nets, timeout_sec=timeout_sec)
        self.hosts = hosts

    #------------------------------------------------------------------
    # 주소 열기 (머리까지만 받음)
    # -in : url = 'https://files.example.com/회의.mp4'
    # -out: OpenedUrl (안 되면 FetchError. 허락하지 않은 서버에는 접속하지 않음)
    #------------------------------------------------------------------
    def open(self, url:str)->OpenedUrl:
        deadline = time.monotonic() + self.timeout_sec
        # [bong][2027-01-02] 검사 · 접속 · 옮겨 가기는 SafeOpener 가 함
        connection, response, path, _ = self.open_response(url=url, headers={})
        try:
            return self._opened(connection=connection, response=response, path=path, deadline=deadline)
        except FetchError:
            connection.close()
            raise

    # [bong][2027-01-02] check_url 에서 나눔 => 설정에 적은 서버인지만 봄
    def check_host(self, scheme:str, host:str, port:int):
        is_plain_port = port in [80, 443] and host in self.hosts
        if not is_plain_port and f'{host}:{port}' not in self.hosts:
            raise FetchError(f'허락되지 않은 서버입니다: {host}. 관리자가 설정의 url_hosts 에 적은 서버만 됩니다')

    # 응답이 파일인지 보고 이름 · 크기 정하기
    def _opened(self, connection, response, path:str, deadline:float)->OpenedUrl:
        if response.status != 200:
            raise FetchError(f'서버가 파일을 주지 않았습니다 (응답 {response.status})')
        content_type = response.getheader("Content-Type", "").split(";")[0].strip().lower()
        if content_type in ["text/html", "application/xhtml+xml"]:
            raise FetchError(NOT_FILE_TEXT)
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise FetchError("서버가 압축해서 보내 받을 수 없습니다")
        # 이름 => 서버가 알려 준 이름, 없으면 주소의 마지막 부분
        header = Message()
        header["Content-Disposition"] = response.getheader("Content-Disposition", "")
        name = header.get_filename() or unquote(path.split("?")[0]).rsplit("/", 1)[-1]
        if os.path.splitext(name)[1] == "":
            raise FetchError(NOT_FILE_TEXT)
        try:
            size = max(int(response.getheader("Content-Length", "0")), 0)
        except ValueError:
            size = 0
        return OpenedUrl(connection=connection, response=response, name=name, size=size, deadline=deadline)
