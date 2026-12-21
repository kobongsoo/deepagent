#----------------------------------------------------------------------
# 웹 화면 설정 [web] 읽기 · 빈 포트 찾기 (DA-010)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# settings = web_settings(config)          # {'host': '127.0.0.1', 'port': 8770, 'approval_timeout_sec': 300, 'open_browser': True}
# port = find_free_port(host='127.0.0.1', start=8770)
#--------------------------------------------------------------------------------
import socket

from da_core import ConfigError

__all__ = ["DEFAULT_PORT", "LOCAL_HOST", "find_free_port", "web_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
LOCAL_HOST = "127.0.0.1"            # 1단계는 이 컴퓨터에서만 (다른 값은 실행 거부)
DEFAULT_PORT = 8770                 # 기본 포트 (2026-12-21 확정, 쓰는 중이면 다음 빈 포트)
PORT_TRIES = 20                     # 기본 포트부터 몇 개까지 찾아볼지
DEFAULT_APPROVAL_TIMEOUT_SEC = 300  # 승인 버튼을 기다릴 시간 (5분)


#----------------------------------------------------------------------
# [web] 절 읽기
# -in : config = load_config 결과
# -out: settings:dict = host · port · approval_timeout_sec · open_browser (잘못된 값이면 ConfigError)
#----------------------------------------------------------------------
def web_settings(config:dict)->dict:
    section = config.get("web", {})
    host = str(section.get("host", LOCAL_HOST)).strip()
    if host != LOCAL_HOST:                              # 다른 PC 에서 열리게 하는 것은 1단계 범위 밖 (로그인 · 암호화 없음)
        raise ConfigError(f'[web].host 는 1단계에서 {LOCAL_HOST} 만 됩니다 (지금 값: {host})')

    port = section.get("port", DEFAULT_PORT)
    is_good_port = isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535
    if not is_good_port:
        raise ConfigError(f'[web].port 는 1024 ~ 65535 사이 정수여야 합니다 (지금 값: {port})')

    timeout_sec = section.get("approval_timeout_sec", DEFAULT_APPROVAL_TIMEOUT_SEC)
    is_good_timeout = isinstance(timeout_sec, (int, float)) and not isinstance(timeout_sec, bool) and timeout_sec >= 10
    if not is_good_timeout:
        raise ConfigError(f'[web].approval_timeout_sec 는 10 이상이어야 합니다 (지금 값: {timeout_sec})')

    open_browser = section.get("open_browser", True)
    if not isinstance(open_browser, bool):
        raise ConfigError(f'[web].open_browser 는 true · false 여야 합니다 (지금 값: {open_browser})')
    return {"host": host, "port": port, "approval_timeout_sec": float(timeout_sec), "open_browser": open_browser}


#----------------------------------------------------------------------
# 빈 포트 찾기 => start 부터 하나씩 열어 보고 처음 열리는 것
# -in : host = '127.0.0.1', start = 8770
# -out: port:int (모두 쓰는 중이면 ConfigError)
#----------------------------------------------------------------------
def find_free_port(host:str, start:int)->int:
    for port in range(start, min(start + PORT_TRIES, 65536)):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # uvicorn 과 같게 => 방금 끈 서버의 끝난 연결(TIME_WAIT)이 남아도 같은 포트를 다시 씀 (듣는 중인 포트는 그대로 걸림)
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
            return port
        except OSError:                                 # 쓰는 중 => 다음 포트
            continue
        finally:
            probe.close()
    raise ConfigError(f'{start} ~ {start + PORT_TRIES - 1} 포트가 모두 쓰는 중입니다. [web].port 를 바꿔 주세요')
