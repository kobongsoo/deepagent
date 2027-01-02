#----------------------------------------------------------------------
# 챙김 설정 · 부품 만들기 (DA-050) — [care] · [mail]
# - 쓰이는 값 = config.toml → 웹에서 바꾼 값(챙김 파일) → 관리자 정책이 잠근 값 차례로 겹침. 웹은 설정 파일을 고치지 않음
# - 메일 글을 받는 모델이 이 컴퓨터 · 사내에 있을 때만 시작한다 (FR-012)
#--------------------------------------------------------------------------------
# 호출 예시
# settings = effective_settings(config=config, store=care_store(config))
# sources = make_sources(config=config, settings=settings, store=store);  judge = make_judge(config)
#--------------------------------------------------------------------------------
import os
import re
from datetime import datetime, timedelta

from da_care import CareStore, parse_clock, parse_quiet
from da_core import ConfigError, PortError
from da_mail import IMAP_PREFIX, GmailSource, GoogleLogin, ImapLogin, ImapSource, Mail, MailJudge, PracticeSource, Vault, check_practice_folder, is_company_entry

from .care_flags import is_mail_ready, is_practice
from .mpower_setup import is_internal_address
from .policy import locked_mark
from .schedule.timing import MINUTE_STEPS

__all__ = ["BOX_LABELS", "COMPANY_BOX", "CONNECTED_MEMOS", "EDITABLE_KEYS", "MAIL_BOX", "MailDesk", "box_of", "care_now", "care_settings", "care_store", "effective_settings", "close_source", "is_company_allowed", "is_mail_ready", "is_practice",
           "locked_keys", "make_company_login", "make_judge", "make_login", "make_sources", "save_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DEFAULTS = {"care": {"enabled": False, "file": "~/.deepagent/care.sqlite", "every_min": 10, "daily_alerts": 8, "quiet": "20:00-08:00", "digest_at": "08:30",
                     "show_title": True, "keep_days": 30},
            "mail": {"enabled": False, "source": "gmail", "client_file": "", "query": "in:inbox -category:promotions -category:social", "company_addresses": [],
                     "max_per_tick": 30, "practice_dir": "",
                     # [bong][2027-01-02] 회사 메일 서버 (DA-050 US4)
                     "imap_enabled": False, "imap_host": "", "imap_port": 993, "imap_web": ""}}
RANGES = {"care.daily_alerts": (0, 50), "care.keep_days": (1, 365), "mail.max_per_tick": (1, 100), "mail.imap_port": (1, 65535)}
EDITABLE_KEYS = ["care.every_min", "care.daily_alerts", "care.quiet", "care.digest_at", "care.show_title", "mail.company_addresses"]      # 웹에서 바꿀 수 있는 값
NAMES = {"care.every_min": "간격", "care.daily_alerts": "하루 상한", "care.quiet": "밤 시간", "care.digest_at": "모음 시각", "care.show_title": "제목 보이기",
         "mail.company_addresses": "회사 메일 주소"}
MAX_ADDRESSES = 20
HOST_PATTERN = re.compile(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*")
# [bong][2027-01-02] 메일함 이름 => 챙김 파일에 줄 · 본 자리를 메일함마다 따로 둠. 카드는 모두 MAIL_BOX 이름으로 모음
MAIL_BOX = "mail"                               # Gmail (연습용 메일함도)
COMPANY_BOX = "mail_imap"                       # 회사 메일 서버
BOX_LABELS = {MAIL_BOX: "Gmail", COMPANY_BOX: "회사 메일"}
CONNECTED_MEMOS = {MAIL_BOX: "mail_connected", COMPANY_BOX: "mail_imap_connected"}


# 값 하나 검사 => 틀리면 ValueError (사용자에게 보여도 되는 글) -in : full_key = 'care.every_min'
def _check_value(full_key:str, value):
    section, key = full_key.split(".", 1)
    default = DEFAULTS[section][key]
    name = NAMES.get(full_key, f'[{section}].{key}')
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f'{name}: true · false 여야 합니다')
    elif isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f'{name}: 정수여야 합니다')
        if full_key == "care.every_min" and value not in MINUTE_STEPS:
            raise ValueError(f'{name}: {" · ".join(str(step) for step in MINUTE_STEPS)}분 가운데 하나여야 합니다')
        low, high = RANGES.get(full_key, (value, value))
        if not low <= value <= high:
            raise ValueError(f'{name}: {low} ~ {high} 이어야 합니다')
    elif isinstance(default, list):
        is_right = isinstance(value, list) and len(value) <= MAX_ADDRESSES and all(isinstance(one, str) and is_company_entry(one) for one in value)      # [bong][2027-01-02] @도메인 · *.* 도 받음
        if not is_right:
            raise ValueError(f'{name}: me@회사.co.kr · @회사.co.kr · *.* (모두) 가운데 {MAX_ADDRESSES}개까지 적어 주세요')
    elif not isinstance(value, str):
        raise ValueError(f'{name}: 글이어야 합니다')
    if full_key == "care.quiet":
        parse_quiet(value)
    if full_key == "care.digest_at":
        parse_clock(value)
    if full_key == "mail.imap_host" and value != "" and HOST_PATTERN.fullmatch(value) is None:
        raise ValueError(f'{name}: 서버 이름만 적어 주세요 (예: imap.회사.co.kr)')
    if full_key == "mail.imap_web" and value != "" and not value.startswith("https://"):
        raise ValueError(f'{name}: https:// 로 시작해야 합니다')
    if full_key == "mail.source" and value not in ["gmail", "practice"]:
        raise ValueError('[mail].source 는 "gmail" 이어야 합니다')


#----------------------------------------------------------------------
# 설정 파일의 값 읽고 검사 => 틀리면 ConfigError
# -out: {'care': {...}, 'mail': {...}} (빠진 값은 기본값)
#----------------------------------------------------------------------
def care_settings(config:dict)->dict:
    settings:dict = {}
    for section, defaults in DEFAULTS.items():
        given = config.get(section, {})
        if not isinstance(given, dict):
            raise ConfigError(f'[{section}] 는 절이어야 함')
        settings[section] = {**defaults, **{key: value for key, value in given.items() if key in defaults}}
        for key, value in settings[section].items():
            try:
                _check_value(f'{section}.{key}', value)
            except ValueError as e:
                raise ConfigError(f'[{section}].{key}: {e}') from None
    settings["care"]["file"] = os.path.abspath(os.path.expanduser(settings["care"]["file"]))
    if settings["mail"]["source"] == "practice":
        check_practice_folder(settings["mail"]["practice_dir"])
    return settings


def care_store(config:dict)->CareStore:
    return CareStore(care_settings(config)["care"]["file"])


# 관리자가 잠근 것 ['care.every_min', …]
def locked_keys(config:dict)->list[str]:
    return [full_key for full_key in EDITABLE_KEYS + ["care.enabled", "mail.enabled"] if locked_mark(config=config, full_key=full_key) != ""]


#----------------------------------------------------------------------
# 지금 쓰일 값 => 웹에서 바꾼 값을 겹침. 잠긴 값 · 이제는 틀린 값은 건너뜀
#----------------------------------------------------------------------
def effective_settings(config:dict, store:CareStore)->dict:
    settings = care_settings(config)
    locked = locked_keys(config)
    for full_key, value in (store.memo("settings") or {}).items():
        if full_key not in EDITABLE_KEYS or full_key in locked:
            continue
        try:
            _check_value(full_key, value)
        except ValueError:
            continue
        section, key = full_key.split(".", 1)
        settings[section][key] = value
    return settings


#----------------------------------------------------------------------
# 웹에서 바꾼 값 저장 -in : values = {'care.every_min': 30} => 하나라도 틀리면 아무것도 바꾸지 않고 ValueError
#----------------------------------------------------------------------
def save_settings(config:dict, store:CareStore, values:dict):
    locked = locked_keys(config)
    for full_key, value in values.items():
        if full_key not in EDITABLE_KEYS:
            raise ValueError("여기서 바꿀 수 없는 값입니다")
        if full_key in locked:
            raise ValueError(f'{NAMES[full_key]}: 관리자 정책으로 잠겨 있어 바꿀 수 없습니다')
        _check_value(full_key, value)
    store.set_memo("settings", {**(store.memo("settings") or {}), **values})


# 지금 시각 => 연습 화면에서는 바꿔 둔 시계만큼 옮김
def care_now(config:dict, store:CareStore)->datetime:
    now = datetime.now().astimezone()
    if is_practice(config):
        now += timedelta(seconds=int(store.memo("practice.shift_sec", 0)))
    return now


#----------------------------------------------------------------------
# 부품 만들기
#----------------------------------------------------------------------
def make_login(config:dict, vault:Vault | None=None)->GoogleLogin:
    return GoogleLogin(client_file=care_settings(config)["mail"]["client_file"], vault=vault if vault is not None else Vault())


# [bong][2027-01-02] 회사 메일 서버의 연결 정보 (주소 · 비밀번호는 보관함에)
def make_company_login(vault:Vault | None=None)->ImapLogin:
    return ImapLogin(vault=vault if vault is not None else Vault())


# 회사 메일을 쓸 수 있는지 (설정에서 켰고 연습 화면이 아님)
def is_company_allowed(config:dict)->bool:
    return care_settings(config)["mail"]["imap_enabled"] and not is_practice(config)


#----------------------------------------------------------------------
# [bong][2027-01-02] 살필 메일함들 => Gmail 과 회사 메일을 나란히 봄 (US4)
# -option : is_every = 연결이 끊긴 것까지 모두 (남은 카드의 메일을 읽을 때)
# -out: {'mail': GmailSource, 'mail_imap': ImapSource} => 회사 메일만 연결했으면 Gmail 은 뺌
#----------------------------------------------------------------------
def make_sources(config:dict, settings:dict, store:CareStore, is_every:bool=False)->dict:
    mail = settings["mail"]
    if mail["source"] == "practice":
        return {MAIL_BOX: PracticeSource(folder=mail["practice_dir"], company_addresses=mail["company_addresses"])}
    sources:dict = {}
    has_company = is_company_allowed(config) and store.memo(CONNECTED_MEMOS[COMPANY_BOX], False)
    if is_every or not has_company or store.memo(CONNECTED_MEMOS[MAIL_BOX], False):
        sources[MAIL_BOX] = GmailSource(login=make_login(config), query=mail["query"], company_addresses=mail["company_addresses"])
    if has_company:
        sources[COMPANY_BOX] = ImapSource(login=make_company_login(), company_addresses=mail["company_addresses"], web_url=mail["imap_web"])
    return sources


# 열어 둔 연결 닫기 (Gmail · 연습용은 닫을 것이 없음)
def close_source(source):
    if isinstance(source, ImapSource):
        source.close()


# 메일 번호가 어느 메일함의 것인지
def box_of(ref:str)->str:
    return COMPANY_BOX if ref.startswith(IMAP_PREFIX) else MAIL_BOX


def make_judge(config:dict)->MailJudge:
    llm = config["llm"]
    if not is_internal_address(url=llm["base_url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        raise ConfigError("생성 모델이 이 컴퓨터나 사내에 있지 않아 메일을 살피지 않습니다 (메일 글이 밖으로 나갑니다). 사내 서버면 [mpower].internal_hosts 에 이름을 적으세요")
    return MailJudge(base_url=llm["base_url"], model=llm["model"], api_key=str(llm.get("api_key", "") or ""))


#######################################################################################################
# 레시피 도구에 주는 것 (da_mail 의 MailToolBlock) => 카드에 있는 메일만 읽을 수 있음
#######################################################################################################
class MailDesk:

    def __init__(self, config:dict):
        make_judge(config)                              # 채팅도 같은 모델을 씀 => 밖에 있는 모델이면 만들지 않음
        self.config = config
        self.store = care_store(config)

    # -out: (열린 메일 카드들, 마지막으로 살핀 때 '2027-01-04 10:20')
    def cards(self)->tuple[list[dict], str]:
        cards = [card for card in self.store.cards() if card["source"] == "mail" and card["ref"] != ""]
        cards.sort(key=lambda card: (card["level"] != "reply", card["due"] or "9999-12-31", -card["id"]))
        return cards, str((self.store.memo("last_tick") or {}).get("at", ""))[:16].replace("T", " ")

    def read(self, card_id:int)->Mail | None:
        card = self.store.card(card_id)
        if card is None or card["source"] != "mail" or card["ref"] == "":
            return None
        settings = effective_settings(config=self.config, store=self.store)
        source = make_sources(config=self.config, settings=settings, store=self.store, is_every=True).get(box_of(card["ref"]))      # [bong][2027-01-02] 메일함이 둘
        if source is None:
            raise PortError("mail", "회사 메일 연결이 끊겨 이 메일을 읽을 수 없습니다")
        try:
            return source.read(card["ref"])
        finally:
            close_source(source)
