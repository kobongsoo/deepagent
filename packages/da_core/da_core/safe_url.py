#----------------------------------------------------------------------
# 남이 준 주소로 안전하게 접속하기 (DA-024 의 fetch_url.py 에서 옮김, DA-051 T006) — 파일 받기와 조사 보고가 함께 씀
# - 이름이 가리키는 IP 를 먼저 보고, 본 그 IP 로 접속한다 (이름을 두 번 물으면 그 사이에 다른 IP 로 바뀔 수 있음)
# - 이 컴퓨터 · 사내 주소면 거절. 옮겨 간 주소(redirect)도 처음부터 다시 검사
# - 어느 서버까지 허락할지는 check_host 를 바꿔 쓰는 쪽이 정함
# - 표준 라이브러리만 씀. 환경 변수의 프록시는 쓰지 않음
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# opener = SafeOpener(private_nets=[], timeout_sec=20)
# connection, response, path, url = opener.open_response('https://news.example.com/a', headers={})
#--------------------------------------------------------------------------------
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import quote, urljoin, urlsplit

__all__ = ["FetchError", "SafeOpener"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_REDIRECTS = 5
SOCKET_TIMEOUT_SEC = 30                 # 접속 · 한 번 읽기의 상한
DEFAULT_PORTS = {"http": 80, "https": 443}
REDIRECT_CODES = [301, 302, 303, 307, 308]
NAT64_NET = ipaddress.ip_network("64:ff9b::/96")        # IPv6 안에 IPv4 를 숨긴 주소 => 사내 주소를 가리킬 수 있어 거절


# 사용자에게 그대로 보일 까닭
class FetchError(Exception):
    pass


class SafeOpener:

    # -in : private_nets = 허락한 사내 대역 [ip_network], timeout_sec = 모두 합친 상한
    # -option : socket_timeout_sec = 접속 · 한 번 읽기의 상한
    def __init__(self, private_nets:list, timeout_sec:float, socket_timeout_sec:float=SOCKET_TIMEOUT_SEC):
        self.private_nets = private_nets
        self.timeout_sec = timeout_sec
        self.socket_timeout_sec = socket_timeout_sec

    # 이 서버에 가도 되는지 => 안 되면 FetchError (기본은 보통 포트만)
    def check_host(self, scheme:str, host:str, port:int):
        if port not in DEFAULT_PORTS.values():
            raise FetchError(f'보통 웹 포트(80 · 443)가 아니라서 접속하지 않습니다: {host}')

    #------------------------------------------------------------------
    # 주소 열기 (머리까지만 받음) => 옮겨 간 곳도 처음부터 다시 검사
    # -in : url = 'https://news.example.com/a', headers = 더 보낼 머리
    # -option : max_redirects = 0 이면 옮겨 가지 않음
    # -out: (connection, response, path, url) — url 은 마지막에 연 주소. 연결은 부른 쪽이 닫음
    #------------------------------------------------------------------
    def open_response(self, url:str, headers:dict, max_redirects:int=MAX_REDIRECTS)->tuple:
        current = url.strip()
        for _ in range(max_redirects + 1):
            # 1) 주소 · 서버 · IP 검사
            scheme, host, port, path = self.check_url(current)
            ip = self.check_ip(host=host, port=port)

            # 2) 검사한 IP 로 접속 => Host 머리에 보통 포트는 적지 않음 ('이름:443' 을 거절하는 사이트가 있음)
            shown_host = f'[{host}]' if ":" in host else host
            host_header = shown_host if port == DEFAULT_PORTS[scheme] else f'{shown_host}:{port}'
            connection = self._connect(scheme=scheme, host=host, port=port, ip=ip)
            try:
                connection.request("GET", path, headers={"Accept-Encoding": "identity", "User-Agent": "deepagent", **headers, "Host": host_header})
                response = connection.getresponse()
            except (OSError, http.client.HTTPException) as e:
                connection.close()
                raise FetchError(f'서버가 답하지 않습니다: {host}') from e

            # 3) 옮겨 간 주소면 처음부터 다시
            if response.status not in REDIRECT_CODES:
                return connection, response, path, current
            location = response.getheader("Location", "")
            connection.close()
            if location == "":
                raise FetchError("서버가 옮겨 간 주소를 알려 주지 않았습니다")
            following = urljoin(current, location)
            if scheme == "https" and urlsplit(following).scheme != "https":
                raise FetchError("암호화하지 않은 주소로 옮겨 가서 받지 않습니다")
            current = following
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
        self.check_host(scheme=parts.scheme, host=host, port=port)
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
        connection = http.client.HTTPConnection(host, port, timeout=self.socket_timeout_sec)     # Host 머리에 쓸 이름
        connection.sock = sock                                  # 이미 연결했으므로 다시 이름을 묻지 않음
        return connection

    def _open_socket(self, ip:str, port:int):
        return socket.create_connection((ip, port), timeout=self.socket_timeout_sec)
