#----------------------------------------------------------------------
# 주소로 파일 받기 (DA-024 US6 · FR-011) — 서버가 대신 접속하므로, 허락한 곳에만 가도록 접속을 직접 한다
# - 설정 [web.search].url_hosts 에 적은 서버만. 비면 꺼짐
# - 이름이 가리키는 IP 를 먼저 보고, 본 그 IP 로 접속한다 (이름을 두 번 물으면 그 사이에 다른 IP 로 바뀔 수 있음)
# - 이 컴퓨터 · 사내 주소면 거절. 사내 자료 서버는 url_private_nets 에 그 대역을 적었을 때만
# - 옮겨 간 주소(redirect)도 처음부터 다시 검사
# - 표준 라이브러리만 씀. 환경 변수의 프록시는 쓰지 않음
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# fetcher = UrlFetcher(hosts=['files.example.com'], private_nets=[], timeout_sec=1800)
# opened = await asyncio.to_thread(fetcher.open, 'https://files.example.com/회의.mp4')
# opened.name · opened.size · opened.read(1024 * 1024) · opened.close()
#--------------------------------------------------------------------------------
import http.client
import ipaddress
import os
import socket
import ssl
import time
from email.message import Message
from urllib.parse import quote, unquote, urljoin, urlsplit

__all__ = ["FetchError", "OpenedUrl", "UrlFetcher"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_REDIRECTS = 5
SOCKET_TIMEOUT_SEC = 30                 # 접속 · 한 번 읽기의 상한
DEFAULT_PORTS = {"http": 80, "https": 443}
REDIRECT_CODES = [301, 302, 303, 307, 308]
NAT64_NET = ipaddress.ip_network("64:ff9b::/96")        # IPv6 안에 IPv4 를 숨긴 주소 => 사내 주소를 가리킬 수 있어 거절
NOT_FILE_TEXT = "파일을 바로 가리키는 주소만 됩니다 (웹 페이지 · 동영상 사이트 주소는 안 됨)"


# 사용자에게 그대로 보일 까닭
class FetchError(Exception):
    pass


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
class UrlFetcher:

    # -in : hosts = ['files.example.com', 'files.example.com:8443'], private_nets = 허락한 사내 대역 [ip_network], timeout_sec = 모두 합친 상한
    def __init__(self, hosts:list[str], private_nets:list, timeout_sec:float):
        self.hosts = hosts
        self.private_nets = private_nets
        self.timeout_sec = timeout_sec

    #------------------------------------------------------------------
    # 주소 열기 (머리까지만 받음)
    # -in : url = 'https://files.example.com/회의.mp4'
    # -out: OpenedUrl (안 되면 FetchError. 허락하지 않은 서버에는 접속하지 않음)
    #------------------------------------------------------------------
    def open(self, url:str)->OpenedUrl:
        deadline = time.monotonic() + self.timeout_sec
        current = url.strip()
        for _ in range(MAX_REDIRECTS + 1):
            # 1) 주소 · 서버 · IP 검사
            scheme, host, port, path = self.check_url(current)
            ip = self.check_ip(host=host, port=port)

            # 2) 검사한 IP 로 접속
            connection = self._connect(scheme=scheme, host=host, port=port, ip=ip)
            try:
                connection.request("GET", path, headers={"Accept-Encoding": "identity", "User-Agent": "deepagent"})
                response = connection.getresponse()
            except (OSError, http.client.HTTPException) as e:
                connection.close()
                raise FetchError(f'서버가 답하지 않습니다: {host}') from e

            # 3) 옮겨 간 주소면 처음부터 다시
            if response.status in REDIRECT_CODES:
                location = response.getheader("Location", "")
                connection.close()
                if location == "":
                    raise FetchError("서버가 옮겨 간 주소를 알려 주지 않았습니다")
                following = urljoin(current, location)
                if scheme == "https" and urlsplit(following).scheme != "https":
                    raise FetchError("암호화하지 않은 주소로 옮겨 가서 받지 않습니다")
                current = following
                continue

            # 4) 파일인지
            try:
                return self._opened(connection=connection, response=response, path=path, deadline=deadline)
            except FetchError:
                connection.close()
                raise
        raise FetchError("주소가 너무 여러 번 옮겨 갑니다")

    #------------------------------------------------------------------
    # 주소 글 검사 -out: (scheme, host, port, path)
    #------------------------------------------------------------------
    def check_url(self, url:str)->tuple[str, str, int, str]:
        try:
            parts = urlsplit(url)
            port = parts.port
            host = (parts.hostname or "").lower().encode("idna").decode()       # 한글 이름도 같은 글자로 견주게
        except (ValueError, UnicodeError) as e:
            raise FetchError("주소를 읽을 수 없습니다") from e
        if parts.scheme not in DEFAULT_PORTS or host == "":
            raise FetchError("http:// 나 https:// 로 시작하는 주소만 됩니다")
        if parts.username is not None or parts.password is not None:
            raise FetchError("주소에 아이디 · 비밀번호를 넣을 수 없습니다")
        if port is None:
            port = DEFAULT_PORTS[parts.scheme]
        is_plain_port = port in DEFAULT_PORTS.values() and host in self.hosts
        if not is_plain_port and f'{host}:{port}' not in self.hosts:
            raise FetchError(f'허락되지 않은 서버입니다: {host}. 관리자가 설정의 url_hosts 에 적은 서버만 됩니다')
        path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~")                # 한글 · 빈칸을 %.. 로
        if parts.query:
            path += "?" + quote(parts.query, safe="/%:@!$&'()*+,;=~?")
        return parts.scheme, host, port, path

    #------------------------------------------------------------------
    # 이름이 가리키는 IP 검사 => 하나라도 안 되는 곳이면 거절
    # -out: ip:str = 접속할 IP
    #------------------------------------------------------------------
    def check_ip(self, host:str, port:int)->str:
        try:
            found = self._resolve(host, port)
        except OSError as e:
            raise FetchError(f'서버를 찾을 수 없습니다: {host}') from e
        if len(found) == 0:
            raise FetchError(f'서버를 찾을 수 없습니다: {host}')
        for text in found:
            if not self.is_allowed_ip(text):
                raise FetchError(f'이 컴퓨터나 허락하지 않은 사내 주소를 가리켜서 받지 않습니다: {host}')
        return found[0]

    # -in : text = '10.0.0.5' | '::1'
    def is_allowed_ip(self, text:str)->bool:
        ip = ipaddress.ip_address(text.split("%")[0])
        if ip.version == 6:
            if ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped                             # '::ffff:127.0.0.1' → '127.0.0.1'
            elif ip.sixtofour is not None or ip.teredo is not None or ip in NAT64_NET:
                return False
        is_never = ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved
        if is_never:                                            # 적어 두었어도 안 됨 (이 컴퓨터의 다른 서버 · 클라우드 관리 주소)
            return False
        if ip.is_global:
            return True
        return any(ip.version == net.version and ip in net for net in self.private_nets)

    @staticmethod
    def _resolve(host:str, port:int)->list[str]:
        rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return [row[4][0] for row in rows]                      # IP 만

    # 정한 IP 에 접속한 http.client 연결 (인증서는 이름으로 확인)
    def _connect(self, scheme:str, host:str, port:int, ip:str):
        try:
            sock = self._open_socket(ip, port)
            if scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        except ssl.SSLError as e:
            raise FetchError(f'서버의 인증서를 확인할 수 없습니다: {host}') from e
        except OSError as e:
            raise FetchError(f'서버에 접속할 수 없습니다: {host}') from e
        connection = http.client.HTTPConnection(host, port, timeout=SOCKET_TIMEOUT_SEC)     # Host 머리에 쓸 이름
        connection.sock = sock                                  # 이미 연결했으므로 다시 이름을 묻지 않음
        return connection

    @staticmethod
    def _open_socket(ip:str, port:int):
        return socket.create_connection((ip, port), timeout=SOCKET_TIMEOUT_SEC)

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
