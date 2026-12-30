#----------------------------------------------------------------------
# ClamAV 엔진 (DA-039, 선택) — 이 컴퓨터에서 도는 clamd 에 파일 내용을 건네 묻는다
# - 이 컴퓨터 밖의 주소에는 연결하지 않는다 (유닉스 소켓 · 127.0.0.1 · ::1). 시그니처를 내려받지 않는다
# - 출처 : https://docs.clamav.net/manual/Usage/Scanning.html#clamd (PING · VERSION · INSTREAM)
#----------------------------------------------------------------------
import ipaddress
import os
import socket
import struct
from datetime import datetime

__all__ = ["ClamMissing", "ask_clamd", "clamd_version", "is_local_place", "parse_version"]

CONNECT_TIMEOUT_SEC = 3
BLOCK_BYTES = 64 * 1024


# clamd 를 찾지 못함 (꺼져 있음 · 소켓 없음)
class ClamMissing(Exception):
    pass


# '127.0.0.1:3310' → ('127.0.0.1', 3310), '[::1]:3310' → ('::1', 3310), '/var/run/clamd.sock' → None
def _split(place:str)->tuple[str, int] | None:
    if os.path.isabs(place) and ":" not in place:
        return None
    host, _, port = place.rpartition(":")
    return host.strip("[]"), int(port)


#----------------------------------------------------------------------
# 이 컴퓨터의 주소인지 => 이름('localhost')은 다른 곳으로 풀릴 수 있어 받지 않음
#----------------------------------------------------------------------
def is_local_place(place:str)->bool:
    try:
        parts = _split(place)
        if parts is None:
            return True
        return ipaddress.ip_address(parts[0]).is_loopback and 0 < parts[1] < 65536
    except ValueError:
        return False


def _connect(place:str, timeout_sec:float)->socket.socket:
    assert is_local_place(place), f'place is not local'
    parts = _split(place)
    try:
        if parts is None:
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(CONNECT_TIMEOUT_SEC)
            connection.connect(place)
        else:
            connection = socket.create_connection(parts, timeout=CONNECT_TIMEOUT_SEC)
    except (OSError, AttributeError) as e:              # AttributeError = 윈도우에는 유닉스 소켓이 없음
        raise ClamMissing(str(e)) from e
    connection.settimeout(timeout_sec)
    return connection


def _read_answer(connection:socket.socket)->str:
    answer = b""
    while not answer.endswith(b"\0"):
        block = connection.recv(4096)
        if block == b"":
            break
        answer += block
    return answer.rstrip(b"\0\n").decode("utf-8", errors="replace")


# -out: 'ClamAV 1.4.3/27862/Mon Dec 28 09:12:01 2026' (없으면 ClamMissing)
def clamd_version(place:str)->str:
    with _connect(place=place, timeout_sec=CONNECT_TIMEOUT_SEC) as connection:
        connection.sendall(b"zVERSION\0")
        return _read_answer(connection)


# -out: ('ClamAV 1.4.3/27862', 시그니처 날짜 | None)
def parse_version(text:str)->tuple[str, datetime | None]:
    parts = text.split("/", 2)
    if len(parts) < 3:
        return text, None
    try:
        return "/".join(parts[:2]), datetime.strptime(parts[2].strip(), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return "/".join(parts[:2]), None


#----------------------------------------------------------------------
# 파일 하나 묻기 -out: 시그니처 이름 'Eicar-Test-Signature' | '' (깨끗함). 답을 못 받으면 OSError
#----------------------------------------------------------------------
def ask_clamd(place:str, path:str, timeout_sec:float)->str:
    with _connect(place=place, timeout_sec=timeout_sec) as connection, open(path, "rb") as f:
        try:
            connection.sendall(b"zINSTREAM\0")
            while True:
                block = f.read(BLOCK_BYTES)
                connection.sendall(struct.pack(">I", len(block)) + block)       # 길이 0 이 끝 표시
                if block == b"":
                    break
        except (BrokenPipeError, ConnectionResetError):                         # 크기 상한을 넘으면 clamd 가 먼저 끊고 까닭을 줌
            pass
        answer = _read_answer(connection)
    if answer.endswith(" FOUND"):
        return answer.removesuffix(" FOUND").split(": ", 1)[-1]
    if answer.endswith(" OK"):
        return ""
    raise OSError(f'clamd 답을 읽을 수 없음: {answer[:80]}')
