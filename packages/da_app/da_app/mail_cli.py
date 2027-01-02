#----------------------------------------------------------------------
# deepagent mail connect · disconnect · status (DA-050) — Gmail · 회사 메일(--company)을 읽기만 하게 연결 · 끊기
# - Gmail 은 로그인과 허락을 사용자가 브라우저에서 직접 한다 (구글 비밀번호를 받지 않음). 회사 메일은 주소와 비밀번호를 받는다.
# - 열쇠는 운영체제 보관함에만 둔다
#--------------------------------------------------------------------------------
# 호출 예시
# connect_mail(config=config, open_browser=webbrowser.open);  disconnect_mail(config)
#--------------------------------------------------------------------------------
import getpass
import sys
import webbrowser

from da_core import ConfigError, PortError
from da_mail import REVOKE_PAGE

from .care_setup import COMPANY_BOX, CONNECTED_MEMOS, MAIL_BOX, care_now, care_settings, care_store, is_company_allowed, is_practice, make_company_login, make_judge, make_login
from .care_tick import LOGIN_KEYS, SOURCE, start_watching
from .policy import locked_mark

__all__ = ["connect_company", "connect_mail", "disconnect_company", "disconnect_mail", "run_mail"]

EXIT_OK = 0
EXIT_ERROR = 1


# 켜져 있고 모델이 안에 있을 때만 (아니면 ConfigError)
def _check(config:dict):
    settings = care_settings(config)
    if not settings["care"]["enabled"] or not settings["mail"]["enabled"]:
        raise ConfigError("[care].enabled 와 [mail].enabled 를 먼저 켜 주세요")
    if is_practice(config):
        raise ConfigError("연습 화면에서는 진짜 메일함에 연결하지 않습니다")
    make_judge(config)


#----------------------------------------------------------------------
# 연결하기 => 브라우저에서 허락할 때까지 기다림. 이때부터 온 메일만 봄
# -option : login = 시험이나 웹에서 미리 만든 것
#----------------------------------------------------------------------
def connect_mail(config:dict, open_browser=webbrowser.open, login=None):
    _check(config)
    login = login if login is not None else make_login(config)
    login.connect(open_browser=open_browser)
    _mark_connected(config=config, box=MAIL_BOX)


# 연결된 것을 챙김 파일에 적기 -in : box = 메일함 이름 => 다른 메일함이 보던 자리는 그대로
def _mark_connected(config:dict, box:str):
    store = care_store(config)
    is_again = store.memo(f'{box}.login_lost', False)   # 풀려서 다시 연결한 것 => 그동안 온 메일도 이어서 봄
    if is_again:
        store.drop_memo(f'{box}.login_lost')
    else:
        start_watching(store=store, now=care_now(config, store), boxes=[box])
    store.set_memo(CONNECTED_MEMOS[box], True)
    for card in store.cards():
        if card["source"] == SOURCE and card["key"] == LOGIN_KEYS[box]:
            store.set_state(card_id=card["id"], state="done")


#----------------------------------------------------------------------
# [bong][2027-01-02] 회사 메일 서버에 연결 (US4) => 로그인이 되면 보관함에 넣고 이때부터 온 메일을 봄
# -in : user = 메일 주소, password = 비밀번호 (보관함 말고는 어디에도 적지 않음)
# -option : host · port = 비우면 설정의 값. 관리자가 잠갔으면 늘 설정의 값
#----------------------------------------------------------------------
def connect_company(config:dict, user:str, password:str, host:str="", port:int=0, login=None):
    _check(config)
    if not is_company_allowed(config):
        raise ConfigError("[mail].imap_enabled 를 먼저 켜 주세요")
    settings = care_settings(config)["mail"]
    if host == "" or locked_mark(config=config, full_key="mail.imap_host") != "":
        host = settings["imap_host"]
    if port == 0 or locked_mark(config=config, full_key="mail.imap_port") != "":
        port = settings["imap_port"]
    login = login if login is not None else make_company_login()
    login.connect(host=host.strip(), port=port, user=user.strip(), password=password)
    _mark_connected(config=config, box=COMPANY_BOX)


# 회사 메일 끊기 => 보관함의 주소 · 비밀번호를 지움. 회사 쪽은 바뀌는 것이 없음
def disconnect_company(config:dict, login=None):
    (login if login is not None else make_company_login()).disconnect()
    store = care_store(config)
    store.forget_source(COMPANY_BOX)
    store.set_memo(CONNECTED_MEMOS[COMPANY_BOX], False)


# 끊기 -out: 구글에서도 취소됐는지
def disconnect_mail(config:dict, login=None)->bool:
    login = login if login is not None else make_login(config)
    is_revoked = login.disconnect()
    store = care_store(config)
    store.forget_source(SOURCE)
    store.set_memo(CONNECTED_MEMOS[MAIL_BOX], False)
    return is_revoked


def run_mail(config:dict, args)->int:
    try:
        #-------------------------------------------------------------------
        # [bong][2027-01-02] 회사 메일 (--company)
        if args.mail_command == "connect" and args.company:
            user = input("회사 메일 주소: ")
            connect_company(config=config, user=user, password=getpass.getpass("비밀번호 (보이지 않습니다): "), host=args.host, port=args.port)
            print("회사 메일을 연결했습니다 (읽기만). 지금부터 온 메일을 살핍니다. 켜기: deepagent care on")
            return EXIT_OK
        #-------------------------------------------------------------------
        if args.mail_command == "disconnect" and args.company:
            disconnect_company(config=config)
            print("회사 메일 연결을 끊고 이 컴퓨터에 둔 주소와 비밀번호를 지웠습니다")
            return EXIT_OK
        #-------------------------------------------------------------------
        if args.mail_command == "connect":
            print("브라우저에서 구글 계정을 고르고 '메일 보기' 만 허락해 주세요. 메일을 보내거나 지우는 권한은 부탁하지 않습니다.", file=sys.stderr)
            connect_mail(config=config)
            print("연결했습니다. 지금부터 온 메일만 살핍니다. 켜기: deepagent care on")
            return EXIT_OK
        #-------------------------------------------------------------------
        if args.mail_command == "disconnect":
            is_revoked = disconnect_mail(config=config)
            print("연결을 끊고 이 컴퓨터의 열쇠를 지웠습니다")
            if not is_revoked:
                print(f'구글 쪽 권한은 취소하지 못했습니다. 직접 지워 주세요: {REVOKE_PAGE}')
            return EXIT_OK
        #-------------------------------------------------------------------
        print("연습용 메일함" if is_practice(config) else "Gmail: 연결됨 (읽기만)" if make_login(config).is_connected() else "Gmail: 연결 안 됨 (deepagent mail connect)")
        if is_company_allowed(config):
            print("회사 메일: 연결됨 (읽기만)" if make_company_login().is_connected() else "회사 메일: 연결 안 됨 (deepagent mail connect --company)")
        return EXIT_OK
    except PortError as e:
        print(f'[error]{e.message}', file=sys.stderr)
        return EXIT_ERROR
