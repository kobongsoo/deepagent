#----------------------------------------------------------------------
# 설정 읽기 — config/config.toml + config.local.toml
# - 상대경로는 deepagent 폴더(설정 파일이 있는 config/ 의 위) 기준
# - "env:이름" 은 환경변수 값으로 바꾼다
# - [bong][2026-12-23] 관리자 정책(policy.toml)이 있으면 맨 마지막에 덮는다 (DA-014)
#----------------------------------------------------------------------
import os
import platform
import shutil
import sys
import tomllib
from datetime import date

from da_core import ConfigError, WorkHours, parse_hooks

from .policy import POLICY_KEY, apply_policy, default_policy_path, known_values, policy_report, read_policy

__all__ = ["load_config", "check_db_name", "DEFAULT_CONFIG_PATH", "EVAL_MODEL_ENV", "EVAL_BASE_URL_ENV"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "config.toml")
LOCAL_CONFIG_NAME = "config.local.toml"
MEDIA_TOOL = "media"            # [bong][2026-12-24] 도면 · 사진 찾기 블록의 이름 [tools.media] (UI-001 2단계)
EXTRACT_TOOL = "extract"        # [bong][2026-12-28] 서식 문서 항목 추출 블록의 이름 [tools.extract] (DA-031)
IMAGE_TOOL = "image"            # [bong][2027-01-01] 말로 그림 만들기 블록의 이름 [tools.image] (DA-045)
AUDIO_TOOL = "audio"            # [bong][2027-01-02] 글을 음성 파일로 만들기 블록의 이름 [tools.audio] (DA-049)
GRADE_TOOL = "grade"            # [bong][2026-12-23] 문서 등급 확인 블록의 이름 [tools.grade] (DA-018)
ENV_PREFIX = "env:"
# [bong][2026-12-22] 평가(deepagent eval)가 하위 프로세스에만 넣는 값 => 설정 파일을 고치지 않고 모델만 바꿔 잼 (DA-012)
EVAL_MODEL_ENV = "DEEPAGENT_EVAL_LLM_MODEL"
EVAL_MEMORY_ENV = "DEEPAGENT_EVAL_MEMORY"         # [bong][2026-12-23] 평가할 때만 쓸 사용자 지침 파일 (DA-016)
EVAL_BASE_URL_ENV = "DEEPAGENT_EVAL_LLM_BASE_URL"
FORBIDDEN_DB_PREFIX = "agentic_rag"         # AgenticRAG 운영 DB 를 실수로 덮어쓰지 않게 막는 이름

# 절대경로로 바꿀 값 (절 경로, 키)
PATH_KEYS = [(["parser"], "lib_path"), (["parser", "chunk"], "tokenizer"),
             (["trace"], "dir"), (["store", "uni"], "lib_path"), (["store", "uni"], "dir"),     # [bong][2026-12-24] UNI-INDEX (UI-001)
             (["store", "uni", "media"], "worker_python"), (["store", "uni", "media"], "worker"), (["store", "uni", "media"], "dwg2dxf"),
             (["store", "uni", "media", "av"], "worker"), (["store", "uni", "media", "av"], "ffmpeg"),        # [bong][2026-12-24] 3단계
             (["web", "recording"], "worker_python"), (["web", "recording"], "worker"), (["web", "recording"], "ffmpeg"),       # [bong][2027-01-01] DA-047
             (["guard", "volume"], "holidays_dir"),                                              # [bong][2026-12-29] DA-036
             (["web_form"], "holidays_dir"),                                                     # [bong][2026-12-25] DA-026
             (["tools", "extract"], "schema_dir"),                                               # [bong][2026-12-28] DA-031
             (["web", "search"], "upload_dir")]                                                  # [bong][2026-12-24] DA-024

SCAN_ENGINES = ["macro", "encrypted", "clamav"]      # [bong][2026-12-30] DA-039
HOOKS_FOLDER_KEY = "_folder"      # [bong][2026-12-30] [hooks] 절에 넣어 두는 deepagent 폴더 (DA-037)
VOLUME_TOOLS = ["get_document", "read_document", "mpower_read"]      # [bong][2026-12-29] 문서 전체를 여는 도구 (DA-036)

# 꼭 있어야 하는 값 (절, 키)
REQUIRED_KEYS = [("llm", "base_url"), ("llm", "model"), ("embed", "url"), ("embed", "model"), ("embed", "dim"),
                 ("rerank", "url"), ("rerank", "model"), ("mongo", "uri"), ("mongo", "db"),
                 ("parser", "lib_path"), ("parser", "min_version"), ("tools", "enabled")]

CONNECTOR_REASON = "서버 등록과 로그인은 커넥터 프로그램에서 합니다"
# [bong][2026-12-19] 예전에 쓰던 값 (절, 키, 까닭) => 남아 있어도 오류를 내지 않고 알리기만 한다 (DA-007)
OLD_KEYS = [("parser", "binding_dir", "파서의 파이썬 패키지를 설치해서 씁니다"),
            ("mpower", "use_connector", "서버에 바로 연결하는 길을 없애 늘 커넥터 프로그램을 거칩니다"),
            ("mpower", "base_url", CONNECTOR_REASON), ("mpower", "allow_http", CONNECTOR_REASON), ("mpower", "ca_file", CONNECTOR_REASON),
            ("mpower", "require_login_check", CONNECTOR_REASON), ("mpower", "state_file", CONNECTOR_REASON),
            ("mpower", "timeout_sec", CONNECTOR_REASON), ("mpower", "concurrency", CONNECTOR_REASON)]
# 둘러보기 · 읽기의 한도는 커넥터가 정한다. 절 이름에 점이 있으면 안쪽 절 ('tools.mpower' = config['tools']['mpower'])
LIMIT_REASON = "둘러보기와 읽기의 한도는 커넥터 프로그램이 정합니다"
for _key in ["content_search", "max_items", "max_search_folders", "search_timeout_sec", "extensions", "max_file_mb", "parse_timeout_sec",
             "max_ocr_pages"]:
    OLD_KEYS.append(("tools.mpower", _key, LIMIT_REASON))


#----------------------------------------------------------------------
# 설정에 남아 있지만 이제 쓰지 않는 값
# -out: notices:list = ['설정 [parser].binding_dir 은 이제 쓰지 않습니다 (…)', …]
#----------------------------------------------------------------------
def find_old_settings(config:dict)->list[str]:
    notices:list = []
    for section_name, key, reason in OLD_KEYS:
        section = config
        for name in section_name.split("."):
            section = section.get(name, {})
        if key in section:
            notices.append(f'설정 [{section_name}].{key} 은(는) 이제 쓰지 않습니다 ({reason}). 지워도 됩니다')
    return notices


#----------------------------------------------------------------------
# 두 설정 겹치기 => override 값이 base 를 덮는다 (안쪽 절도 차례로)
#----------------------------------------------------------------------
def _deep_merge(base:dict, override:dict)->dict:
    merged = dict(base)
    for key, value in override.items():
        both_are_sections = isinstance(value, dict) and isinstance(merged.get(key), dict)
        if both_are_sections:
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


# "env:이름" → 환경변수 값 (안쪽까지)
def _resolve_env(value):
    if isinstance(value, dict):
        resolved:dict = {}
        for key, inner_value in value.items():
            resolved[key] = _resolve_env(inner_value)
        return resolved
    if isinstance(value, str) and value.startswith(ENV_PREFIX):
        env_name = value[len(ENV_PREFIX):]
        if env_name not in os.environ:
            raise ConfigError(f'환경변수 없음:{env_name}')
        return os.environ[env_name]
    return value


def _read_toml(path:str)->dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f'설정 문법 오류:{path} — {e}') from e


#----------------------------------------------------------------------
# DB 이름 검사 => deepagent 는 전용 DB 만 쓴다
#----------------------------------------------------------------------
def check_db_name(db_name:str):
    if db_name.strip() == "":
        raise ConfigError("[mongo].db 가 비어 있음")
    if db_name.lower().startswith(FORBIDDEN_DB_PREFIX):
        raise ConfigError(f'AgenticRAG DB 는 쓸 수 없음:{db_name} (deepagent 전용 DB 이름을 쓰세요)')


#----------------------------------------------------------------------
# [bong][2026-12-24] 색인을 어디에 저장하고 무엇으로 찾는지 (UI-001 1단계)
# -in : config = 설정 ([store].backend, 적지 않았으면 mongo)
# -out: backend:str = 'mongo' | 'uni' (다른 값이거나, uni 인데 필요한 값이 없으면 ConfigError)
#----------------------------------------------------------------------
def store_backend(config:dict)->str:
    store = config.get("store", {})
    backend = store.get("backend", "mongo")
    if backend not in ["mongo", "uni"]:
        raise ConfigError(f'[store].backend 는 "mongo" 또는 "uni" 여야 함 (지금 값: {backend})')
    if backend == "uni":
        for key in ["lib_path", "dir"]:
            if not store.get("uni", {}).get(key):
                raise ConfigError(f'설정 값 없음:[store.uni].{key}')
        db_name = config["mongo"]["db"]                 # 파일 이름이 되므로 폴더를 벗어나는 글자는 거부
        if any(letter in db_name for letter in '/\\:') or db_name.startswith("."):
            raise ConfigError(f'DB 이름에 쓸 수 없는 글자가 있음:{db_name}')
        uni_store_settings(config)
    return backend


#----------------------------------------------------------------------
# [bong][2026-12-24] UNI-INDEX 가 색인을 둘 곳 (UI-002) => 라이브러리의 store 설정 모양으로 바꿈
# -in : config = 설정 ([store.uni].type · [store.uni.server])
# -out: settings:dict = {'type': 'sqlite', 'path': …} | {'type': 'mongo', 'url': …, 'database': …, …} (빠진 값이 있으면 ConfigError)
#----------------------------------------------------------------------
def uni_store_settings(config:dict)->dict:
    uni = config["store"]["uni"]
    db_name = config["mongo"]["db"]
    store_type = uni.get("type", "sqlite")
    if store_type == "sqlite":
        return {"type": "sqlite", "path": os.path.join(uni["dir"], db_name + ".db")}
    if store_type not in ["mongo", "qdrant"]:
        raise ConfigError(f'[store.uni].type 은 "sqlite" · "mongo" · "qdrant" 가운데 하나여야 함 (지금 값: {store_type})')

    # 서버 저장소 => 이름 앞에 uni_ 를 붙여 deepagent 가 원래 쓰는 MongoDB 와 겹치지 않게
    server = uni.get("server", {})
    for key in ["url", "source"]:
        if not server.get(key):
            raise ConfigError(f'설정 값 없음:[store.uni.server].{key}')
    settings = {"type": store_type, "url": server["url"], "source": server["source"], "allow_insecure": server.get("allow_insecure", False),
                "exact": server.get("exact", False), "wait_sec": float(server.get("wait_sec", 120))}
    if store_type == "mongo":
        settings.update({"database": "uni_" + db_name, "username": server.get("username", ""), "password_env": server.get("password_env", ""),
                         "search_mode": server.get("search_mode", "auto")})
    else:
        settings.update({"collection": "uni_" + db_name, "api_key_env": server.get("api_key_env", "")})
    return settings


# [bong][2026-12-23] 회사 밖 모델 평가를 막은 정책이면, 평가용 환경변수의 회사 밖 주소도 거부 (DA-014 FR-010)
def _check_eval_address(config:dict):
    from .mpower_setup import is_internal_address

    report = policy_report(config)
    if report.eval_allow_external is not False or os.environ.get(EVAL_BASE_URL_ENV, "") == "":
        return
    internal_hosts = config.get("mpower", {}).get("internal_hosts", [])
    if not is_internal_address(url=os.environ[EVAL_BASE_URL_ENV], internal_hosts=internal_hosts):
        raise ConfigError(f'관리자 정책으로 외부 모델 평가를 막았습니다 (환경변수 {EVAL_BASE_URL_ENV})')


#----------------------------------------------------------------------
# [bong][2026-12-23] 문서 등급 확인 도구의 설정 맞추기 (DA-018)
# - 등급 검사([guard.classify])가 꺼져 있으면 켤 도구에서 뺌 => 스위치는 하나, 쓸 수 없는 도구를 모델에 보이지 않음
# - 파일 읽기 도구(read)가 꺼져 있어도 뺌 => 관리자가 읽기를 막았는데 등급 확인으로 파일을 여는 길이 남지 않게
# - 읽기 폴더 · 상한은 [tools.read] 값을 베낌 => 관리자 정책이 폴더를 줄인 뒤에 불러야 함
#----------------------------------------------------------------------
def _prepare_grade_tool(config:dict):
    tools = config.get("tools", {})
    enabled = tools.get("enabled")
    if not isinstance(enabled, list) or GRADE_TOOL not in enabled:
        return
    is_classify_on = config.get("guard", {}).get("classify", {}).get("enabled") is True
    if not is_classify_on or "read" not in enabled:
        tools["enabled"] = [name for name in enabled if name != GRADE_TOOL]
        return
    read_settings = {key: value for key, value in tools.get("read", {}).items() if key != "block"}
    tools[GRADE_TOOL] = {**tools.get(GRADE_TOOL, {}), **read_settings}


#----------------------------------------------------------------------
# [bong][2026-12-25] 저장할 이름 · 폴더의 출처를 볼지 (DA-023, [guard.provenance])
# => 막는 줄 알았는데 경고만 하는 일이 없게, warn 이 아닌 값이면 시작하지 않음
# -out: is_enabled:bool (절이 없으면 True)
#----------------------------------------------------------------------
def check_provenance_settings(config:dict)->bool:
    section = {"enabled": True, "on_tainted": "warn", **config.get("guard", {}).get("provenance", {})}
    if not isinstance(section["enabled"], bool):
        raise ConfigError(f'[guard.provenance].enabled 는 true · false 여야 함:{section["enabled"]!r}')
    if section["on_tainted"] != "warn":
        raise ConfigError(f'[guard.provenance].on_tainted 는 지금 "warn" 만 됨:{section["on_tainted"]!r}')
    return section["enabled"]


#----------------------------------------------------------------------
# [bong][2026-12-29] 대량 열람 · 근무 시간 밖 확인 (DA-036, [guard.volume])
# => 켠 줄 알았는데 안 되는 일이 없게, 꺼져 있어도 값이 틀리면 시작하지 않음
# -out: settings:dict (enabled · daily_reads · count_tools · hours:WorkHours | None · allow_scheduled_off_hours)
#----------------------------------------------------------------------
def volume_settings(config:dict)->dict:
    section = {"enabled": False, "daily_reads": 50, "count_tools": list(VOLUME_TOOLS), "work_hours": "", "work_days": "월-금", "holidays_dir": "",
               "allow_scheduled_off_hours": False, **config.get("guard", {}).get("volume", {})}
    for key in ["enabled", "allow_scheduled_off_hours"]:
        if not isinstance(section[key], bool):
            raise ConfigError(f'[guard.volume].{key} 는 true · false 여야 함:{section[key]!r}')
    if type(section["daily_reads"]) is not int or section["daily_reads"] < 0:
        raise ConfigError(f'[guard.volume].daily_reads 는 0 이상의 정수여야 함:{section["daily_reads"]!r}')
    count_tools = section["count_tools"]
    if not isinstance(count_tools, list) or len(count_tools) == 0 or any(name not in VOLUME_TOOLS for name in count_tools):
        raise ConfigError(f'[guard.volume].count_tools 에는 {" · ".join(VOLUME_TOOLS)} 만 적을 수 있음:{count_tools!r}')
    for key in ["work_hours", "work_days", "holidays_dir"]:
        if not isinstance(section[key], str):
            raise ConfigError(f'[guard.volume].{key} 는 글이어야 함:{section[key]!r}')
    section["hours"] = None
    if section["work_hours"].strip() != "":
        try:
            section["hours"] = WorkHours(work_hours=section["work_hours"], work_days=section["work_days"], holidays_dir=section["holidays_dir"])
            section["hours"].holidays_of(date.today().year)         # 올해 표가 깨졌으면 시작할 때 알림
        except ValueError as e:
            raise ConfigError(f'[guard.volume].{e}') from None
    return section


#----------------------------------------------------------------------
# [bong][2026-12-30] 파일 안전 검사 (DA-039, [index.scan]) => 꺼져 있어도 값이 틀리면 시작하지 않음
# -out: {'enabled', 'engines', 'macro', 'on_detect', 'on_error', 'check_read', 'max_file_mb', 'timeout_sec', 'clamav': {'socket', 'required', 'max_age_days'}}
#----------------------------------------------------------------------
def scan_settings(config:dict)->dict:
    written = config.get("index", {}).get("scan", {})
    settings = {"enabled": False, "engines": ["macro", "encrypted"], "macro": "any", "on_detect": "skip", "on_error": "skip", "check_read": True,
                "max_file_mb": 50, "timeout_sec": 20, "clamav": {}}
    clamav = {"socket": "", "required": False, "max_age_days": 7}
    if not isinstance(written, dict) or not isinstance(written.get("clamav", {}), dict):
        raise ConfigError("[index.scan] · [index.scan.clamav] 는 절이어야 함")
    for section, defaults, values in [("index.scan", settings, written), ("index.scan.clamav", clamav, written.get("clamav", {}))]:
        unknown = [key for key in values if key not in defaults]        # 오타를 모르고 지나가면 켠 줄 알게 됨
        if len(unknown) > 0:
            raise ConfigError(f'[{section}] 에 모르는 키가 있음:{", ".join(unknown)}')
        defaults.update(values)
    settings["clamav"] = clamav

    for section, values, keys in [("index.scan", settings, ["enabled", "check_read"]), ("index.scan.clamav", clamav, ["required"])]:
        for key in keys:
            if not isinstance(values[key], bool):
                raise ConfigError(f'[{section}].{key} 는 true · false 여야 함:{values[key]!r}')
    for key, choices in {"macro": ["any", "suspicious"], "on_detect": ["skip", "warn"], "on_error": ["skip", "allow"]}.items():
        if settings[key] not in choices:
            raise ConfigError(f'[index.scan].{key} 는 {" · ".join(choices)} 가운데 하나여야 함:{settings[key]!r}')
    engines = settings["engines"]
    if not isinstance(engines, list) or len(engines) == 0 or any(name not in SCAN_ENGINES for name in engines):
        raise ConfigError(f'[index.scan].engines 에는 {" · ".join(SCAN_ENGINES)} 만 적을 수 있음:{engines!r}')
    for section, values, key in [("index.scan", settings, "max_file_mb"), ("index.scan", settings, "timeout_sec"), ("index.scan.clamav", clamav, "max_age_days")]:
        is_number = type(values[key]) in [int, float]
        if not is_number or not 0 < values[key] < float("inf"):
            raise ConfigError(f'[{section}].{key} 는 0 보다 큰 수여야 함:{values[key]!r}')
    if not isinstance(clamav["socket"], str):
        raise ConfigError(f'[index.scan.clamav].socket 은 글이어야 함:{clamav["socket"]!r}')
    if "clamav" in engines:
        from da_scan.clamav import is_local_place

        if not is_local_place(clamav["socket"]):
            raise ConfigError("[index.scan.clamav].socket 은 이 컴퓨터의 것만 됨 (유닉스 소켓의 전체 경로 · 127.0.0.1:포트 · [::1]:포트)")
    return settings


#----------------------------------------------------------------------
# [bong][2026-12-30] 도구 호출 훅 (DA-037, [hooks])
# => 꺼져 있어도 모양이 틀리면 시작하지 않음. 도구 이름과 env: 값은 켰을 때만 봄 (토큰이 없는 창에서도 다른 명령이 되게)
# -out: {'enabled', 'max_arg_chars', 'specs': [HookSpec], 'folder': 훅의 작업 폴더(deepagent 폴더)}
#----------------------------------------------------------------------
def hooks_settings(config:dict)->dict:
    from .registry import tool_names

    section = dict(config.get("hooks", {})) if isinstance(config.get("hooks", {}), dict) else config["hooks"]
    folder = section.pop(HOOKS_FOLDER_KEY, PROJECT_ROOT) if isinstance(section, dict) else PROJECT_ROOT
    try:
        specs = parse_hooks(section)
        is_on = section.get("enabled", False)
        if is_on and len(specs) > 0:
            specs = parse_hooks(section, tool_names=tool_names(config["tools"]))
    except ValueError as e:
        raise ConfigError(str(e)) from None
    if is_on:
        for spec in specs:
            spec.env = _resolve_env(spec.env)
    return {"enabled": is_on, "max_arg_chars": section.get("max_arg_chars", 20000), "specs": specs, "folder": folder}


#----------------------------------------------------------------------
# [bong][2026-12-24] 도면 · 사진을 색인하고 찾는지 (UI-001 2단계)
# -out: media:dict = [store.uni.media] 절 (꺼져 있거나 저장 방식이 uni 가 아니면 None, 켰는데 값이 없으면 ConfigError)
#----------------------------------------------------------------------
def media_settings(config:dict)->dict | None:
    if store_backend(config) != "uni":
        return None
    media = config["store"]["uni"].get("media", {})
    if media.get("enabled") is not True:
        return None
    for key in ["url", "model", "dim", "worker_python", "worker"]:
        if not media.get(key):
            raise ConfigError(f'설정 값 없음:[store.uni.media].{key}')
    return media


#----------------------------------------------------------------------
# [bong][2026-12-24] 음성 · 동영상 (UI-001 3단계) => 도면 · 사진([store.uni.media])을 켰을 때만
# -out: av:dict = [store.uni.media.av] 절 (꺼져 있으면 None, 켰는데 값이 없으면 ConfigError)
#----------------------------------------------------------------------
def av_settings(config:dict)->dict | None:
    media = media_settings(config)
    if media is None or media.get("av", {}).get("enabled") is not True:
        return None
    av = media["av"]
    for key in ["worker", "ffmpeg", "stt_url", "stt_model"]:
        if not av.get(key):
            raise ConfigError(f'설정 값 없음:[store.uni.media.av].{key}')
    return av


#----------------------------------------------------------------------
# [bong][2026-12-27] 동영상 장면을 보고 답하기 (DA-030, [tools.media.look])
# => 장면은 이 컴퓨터나 사내 주소의 모델로만 보냄. 바깥 주소면 켜 두었어도 도구를 만들지 않음 (FR-007)
# -out: (look:dict | None = 쓸 값 (끄면 None), reason:str = 꺼진 까닭). 값이 틀렸으면 ConfigError
#----------------------------------------------------------------------
LOOK_DEFAULTS = {"frames": 6, "max_side": 768, "around_sec": 10, "max_looks": 3, "timeout_sec": 30}
LOOK_RANGES = {"frames": (2, 12), "max_side": (256, 1536), "around_sec": (1, 120), "max_looks": (1, 10), "timeout_sec": (5, 120)}
LOOK_WHOLE_NUMBERS = ["frames", "max_side", "max_looks"]


def look_settings(config:dict)->tuple[dict | None, str]:
    from .mpower_setup import is_internal_address

    # 1) 켰는지
    look = config.get("tools", {}).get(MEDIA_TOOL, {}).get("look", {})
    if not isinstance(look, dict):
        raise ConfigError("[tools.media.look] 은 절이어야 함")
    is_enabled = look.get("enabled", False)
    if not isinstance(is_enabled, bool):
        raise ConfigError(f'[tools.media.look].enabled 는 true · false 여야 함:{is_enabled!r}')
    if not is_enabled:
        return None, "[tools.media.look].enabled = false"

    # 2) 값 검사
    settings:dict = {"enabled": True}
    for key, (low, high) in LOOK_RANGES.items():
        value = look.get(key, LOOK_DEFAULTS[key])
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if key in LOOK_WHOLE_NUMBERS:
            is_number = isinstance(value, int) and not isinstance(value, bool)
        if not is_number or not low <= value <= high:
            raise ConfigError(f'[tools.media.look].{key} 는 {low} ~ {high} 여야 함:{value!r}')
        settings[key] = value

    # 3) 쓸 수 있는 상태인지
    if av_settings(config) is None:
        return None, "동영상 찾기가 꺼져 있음 ([store.uni.media.av].enabled)"
    base_url = config["llm"]["base_url"]
    if not is_internal_address(url=base_url, internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        return None, "생성 모델이 이 컴퓨터나 사내에 있지 않아 장면을 보내지 않음"
    return settings, ""


# 꺼져 있으면 찾기 도구를 모델에 보이지 않음. 읽기 폴더는 [tools.read] 와 같게 (등급 확인 도구와 같은 방식)
def _prepare_media_tool(config:dict):
    tools = config.get("tools", {})
    enabled = tools.get("enabled")
    if not isinstance(enabled, list) or MEDIA_TOOL not in enabled:
        return
    media = media_settings(config)
    if media is None or "read" not in enabled:
        tools["enabled"] = [name for name in enabled if name != MEDIA_TOOL]
        return
    read = tools.get("read", {})
    tools[MEDIA_TOOL] = {**tools.get(MEDIA_TOOL, {}), "read_roots": read.get("read_roots"),
                         "max_file_mb": read.get("max_file_mb", 50), "extensions": media.get("extensions", [])}
    # [bong][2026-12-27] 쓸 수 없는 상태면 꺼진 것으로 바꿔 둠 => 블록은 enabled 만 봄 (DA-030). 까닭은 doctor 가 보여 줌
    look, reason = look_settings(config)
    if look is None:
        look = {"enabled": False, "off_reason": reason}
    tools[MEDIA_TOOL]["look"] = look


#----------------------------------------------------------------------
# [bong][2026-12-28] 서식 문서 항목 추출 도구의 설정 맞추기 (DA-031)
# - 모델이 이 컴퓨터나 사내에 있지 않으면 도구를 만들지 않음 (FR-010). 파일 읽기 도구(read)가 꺼져 있어도 뺌 => 까닭은 off_reason 에 두고 doctor 가 보여 줌
# - 읽기 폴더 · 형식 · 크기는 [tools.read], 저장 폴더는 [tools.create] 값을 베낌 => 관리자 정책이 폴더를 줄인 뒤에 불러야 함
# - [tools.create] 가 꺼졌거나 .xlsx 를 만들 수 없으면 저장 도구는 만들지 않음 (can_save)
#----------------------------------------------------------------------
EXTRACT_RANGES = {"max_files": (1, 200), "max_fields": (1, 50), "document_chars": (1000, 30000), "timeout_sec": (5, 600), "max_total_sec": (10, 3600)}


def _prepare_extract_tool(config:dict):
    from .mpower_setup import is_internal_address

    # 1) 켰는지
    tools = config.get("tools", {})
    enabled = tools.get("enabled")
    index = _extract_index_settings(config)             # [bong][2026-12-29] 꺼져 있어도 값이 틀렸으면 알림 (DA-035)
    if isinstance(tools.get("rag"), dict):
        tools["rag"].pop("field_filters", None)         # 검색 도구에 조건 인자를 줄지는 아래에서만 정함
    if not isinstance(enabled, list) or EXTRACT_TOOL not in enabled:
        return
    settings = {**tools.get(EXTRACT_TOOL, {}), "index": index}

    # 2) 값 검사
    for key, (low, high) in EXTRACT_RANGES.items():
        value = settings.get(key)
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if value is not None and (not is_number or not low <= value <= high):
            raise ConfigError(f'[tools.extract].{key} 는 {low} ~ {high} 여야 함:{value!r}')
    if settings.get("json_mode", "auto") not in ["auto", "schema", "prompt"]:
        raise ConfigError(f'[tools.extract].json_mode 는 auto · schema · prompt 가운데 하나여야 함:{settings["json_mode"]!r}')

    # 3) 쓸 수 있는 상태인지
    base_url = str(config.get("llm", {}).get("base_url", ""))
    off_reason:str = ""
    if not is_internal_address(url=base_url, internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        off_reason = "생성 모델이 이 컴퓨터나 사내에 있지 않음 (문서 글이 밖으로 나감)"
    elif "read" not in enabled:
        off_reason = "파일 읽기 도구(read)가 꺼져 있음"
    if off_reason != "":
        tools["enabled"] = [name for name in enabled if name != EXTRACT_TOOL]
        tools[EXTRACT_TOOL] = {**settings, "off_reason": off_reason}
        return

    # 4) 다른 절의 값 베끼기
    for key in ["read_roots", "extensions", "max_file_mb"]:
        if key in tools.get("read", {}):
            settings[key] = tools["read"][key]
    create = tools.get("create", {})
    settings["output_dir"] = create.get("output_dir")
    settings["can_save"] = "create" in enabled and ".xlsx" in create.get("extensions", [".xlsx"])
    tools[EXTRACT_TOOL] = settings
    if index["enabled"] and isinstance(tools.get("rag"), dict):
        tools["rag"]["field_filters"] = True            # [bong][2026-12-29] DA-035


#----------------------------------------------------------------------
# [bong][2027-01-02] 문서 전체 훑기 도구의 설정 맞추기 (DA-053)
# - 꺼져 있어도 값이 틀렸으면 알림. 켰는데 쓸 수 없으면 까닭을 off_reason 에 두고 뺌 => doctor 가 보여 줌
# - 읽기 폴더 · 형식 · 크기는 [tools.read] 값을 베낌 => 관리자 정책이 폴더를 줄인 뒤에 불러야 함
#----------------------------------------------------------------------
SURVEY_TOOL = "survey"
SURVEY_DEFAULTS = {"batch_chars": 4000, "workers": 2, "ask_over_sec": 30, "max_total_sec": 1800, "max_documents": 1000, "timeout_sec": 120, "chars_per_sec": 1000}
SURVEY_RANGES = {"batch_chars": (1000, 30000), "workers": (1, 8), "ask_over_sec": (0, 600), "max_total_sec": (10, 14400), "max_documents": (1, 10000),
                 "timeout_sec": (5, 600), "chars_per_sec": (10, 100000)}


def _prepare_survey_tool(config:dict):
    from .mpower_setup import is_internal_address

    tools = config.get("tools", {})
    enabled = tools.get("enabled")
    settings = tools.get(SURVEY_TOOL)
    if not isinstance(enabled, list) or settings is None:
        return
    if not isinstance(settings, dict):
        raise ConfigError("[tools.survey] 는 절이어야 함")

    # 1) 값 검사
    if not isinstance(settings.setdefault("enabled", False), bool):
        raise ConfigError(f'[tools.survey].enabled 는 true · false 여야 함:{settings["enabled"]!r}')
    if not isinstance(settings.setdefault("words_first", True), bool):       # US8
        raise ConfigError(f'[tools.survey].words_first 는 true · false 여야 함:{settings["words_first"]!r}')
    for key, (low, high) in SURVEY_RANGES.items():
        value = settings.setdefault(key, SURVEY_DEFAULTS[key])
        is_whole = isinstance(value, int) and not isinstance(value, bool)
        if not is_whole or not low <= value <= high:
            raise ConfigError(f'[tools.survey].{key} 는 {low} ~ {high} 사이의 정수여야 함:{value!r}')

    # 2) 쓸 수 있는 상태인지
    if SURVEY_TOOL not in enabled:
        return
    off_reason:str = ""
    base_url = str(config.get("llm", {}).get("base_url", ""))
    if not settings["enabled"]:
        off_reason = "[tools.survey].enabled = false"
    elif not is_internal_address(url=base_url, internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        off_reason = "생성 모델이 이 컴퓨터나 사내에 있지 않음 (문서 글이 밖으로 나감)"
    elif "read" not in enabled:
        off_reason = "파일 읽기 도구(read)가 꺼져 있음"
    if off_reason != "":
        tools["enabled"] = [name for name in enabled if name != SURVEY_TOOL]
        settings["off_reason"] = off_reason
        return

    # 3) 읽기 폴더 · 형식 · 크기 베끼기
    for key in ["read_roots", "extensions", "max_file_mb"]:
        if key in tools.get("read", {}):
            settings[key] = tools["read"][key]


#----------------------------------------------------------------------
# [bong][2027-01-01] 말로 그림 만들기 도구의 설정 맞추기 (DA-045)
# - 꺼져 있으면 도구를 모델에 보이지 않음. 켰는데 쓸 수 없는 컴퓨터면 까닭을 off_reason 에 두고 뺌 => doctor 가 보여 줌
# - 꺼져 있어도 값이 틀렸으면 알림. 모델은 저절로 받지 않음 (FR-008)
#----------------------------------------------------------------------
IMAGE_DEFAULTS = {"steps": 4, "max_images": 3, "min_free_gb": 10, "timeout_sec": 180}
IMAGE_RANGES = {"steps": (1, 50), "max_images": (1, 10), "min_free_gb": (7, 512), "timeout_sec": (10, 1800)}      # min_free_gb 의 아래 끝 = 그릴 때 실제로 쓰는 6.1GB 보다 큰 값
IMAGE_WHOLE_NUMBERS = ["steps", "max_images"]
IMAGE_MODEL_FOLDERS = ["transformer", "text_encoder", "tokenizer", "vae"]      # 변환한 모델 폴더에 있어야 하는 것


def _prepare_image_tool(config:dict):
    tools = config.get("tools", {})
    enabled = tools.get("enabled")
    settings = tools.get(IMAGE_TOOL)
    if not isinstance(enabled, list) or settings is None:
        return
    if not isinstance(settings, dict):
        raise ConfigError("[tools.image] 는 절이어야 함")

    # 1) 값 검사
    for key in ["enabled", "visible_mark", "check"]:
        value = settings.setdefault(key, key == "visible_mark")
        if not isinstance(value, bool):
            raise ConfigError(f'[tools.image].{key} 는 true · false 여야 함:{value!r}')
    for key, (low, high) in IMAGE_RANGES.items():
        value = settings.setdefault(key, IMAGE_DEFAULTS[key])
        kinds = int if key in IMAGE_WHOLE_NUMBERS else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
            raise ConfigError(f'[tools.image].{key} 는 {low} ~ {high} 여야 함:{value!r}')
    for key in ["python", "model_path"]:
        value = settings.get(key, "")
        if not isinstance(value, str):
            raise ConfigError(f'[tools.image].{key} 는 경로여야 함:{value!r}')
        settings[key] = os.path.expanduser(value.strip())

    # 2) 쓸 수 있는 상태인지
    if IMAGE_TOOL not in enabled:
        return
    off_reason = "[tools.image].enabled = false"
    if settings["enabled"]:
        off_reason = _image_off_reason(settings)
    if off_reason != "":
        tools["enabled"] = [name for name in enabled if name != IMAGE_TOOL]
        settings["off_reason"] = off_reason


# 켰는데 쓸 수 없는 까닭 ('' 이면 쓸 수 있음)
def _image_off_reason(settings:dict)->str:
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return "애플 실리콘 맥에서만 쓸 수 있음"
    guide = "bash scripts/setup_image_model.sh 를 한 번 실행하세요"
    if not os.path.isabs(settings["python"]) or not os.access(settings["python"], os.X_OK):
        return f'그리는 파이썬이 없음: {settings["python"]} — {guide}'
    has_model = os.path.isabs(settings["model_path"])
    for name in IMAGE_MODEL_FOLDERS:
        has_model = has_model and os.path.isdir(os.path.join(settings["model_path"], name))
    if not has_model:
        return f'모델 파일이 없음: {settings["model_path"]} — {guide}'
    return ""


#----------------------------------------------------------------------
# [bong][2027-01-02] 글을 음성 파일로 만들기 도구의 설정 맞추기 (DA-049)
# - 그림 도구와 같은 규칙 : 꺼져 있으면 모델에 보이지 않음. 켰는데 쓸 수 없는 컴퓨터면 까닭을 off_reason 에 두고 뺌
# - 되받아 적어 살펴보기(check)의 서버 주소와 ffmpeg 는 비어 있으면 [web.recording] 의 것을 씀
#----------------------------------------------------------------------
AUDIO_DEFAULTS = {"max_chars": 12_000, "min_free_gb": 14, "timeout_sec": 1500}
AUDIO_RANGES = {"max_chars": (100, 30_000), "min_free_gb": (13, 512), "timeout_sec": (30, 7200)}      # min_free_gb 의 아래 끝 = 만들 때 실제로 쓰는 12.1GB 보다 큰 값
FFMPEG_PLACES = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"]


def _prepare_audio_tool(config:dict):
    from da_tool_audio.reading import read_readings
    from .mpower_setup import is_internal_address

    tools = config.get("tools", {})
    enabled = tools.get("enabled")
    settings = tools.get(AUDIO_TOOL)
    if not isinstance(enabled, list) or settings is None:
        return
    if not isinstance(settings, dict):
        raise ConfigError("[tools.audio] 는 절이어야 함")

    # 1) 값 검사
    for key in ["enabled", "spoken_notice", "check"]:
        value = settings.setdefault(key, False)
        if not isinstance(value, bool):
            raise ConfigError(f'[tools.audio].{key} 는 true · false 여야 함:{value!r}')
    for key, (low, high) in AUDIO_RANGES.items():
        value = settings.setdefault(key, AUDIO_DEFAULTS[key])
        kinds = int if key == "max_chars" else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
            raise ConfigError(f'[tools.audio].{key} 는 {low} ~ {high} 여야 함:{value!r}')
    for key, default in [("python", ""), ("model_path", ""), ("ffmpeg", ""), ("readings", ""), ("voice_female", "sohee"), ("voice_male", "aiden")]:
        value = settings.setdefault(key, default)
        if not isinstance(value, str):
            raise ConfigError(f'[tools.audio].{key} 는 글이어야 함:{value!r}')
        is_path = not key.startswith("voice_")
        settings[key] = os.path.expanduser(value.strip()) if is_path else value.strip()
    recording = config.get("web", {}).get("recording", {})
    if settings["ffmpeg"] == "":
        settings["ffmpeg"] = str(recording.get("ffmpeg") or "") or find_ffmpeg()
    settings["model_path"] = _downloaded_model(settings["model_path"])

    # 2) 쓸 수 있는 상태인지
    if AUDIO_TOOL not in enabled:
        return
    off_reason = "[tools.audio].enabled = false"
    if settings["enabled"]:
        off_reason = _audio_off_reason(settings)
    if off_reason != "":
        tools["enabled"] = [name for name in enabled if name != AUDIO_TOOL]
        settings["off_reason"] = off_reason
        return

    # 3) 읽는 법 파일 (US5)
    if settings["readings"] != "":
        try:
            with open(settings["readings"], encoding="utf-8") as f:
                settings["reading_words"] = read_readings(f.read())
        except (OSError, ValueError) as e:
            raise ConfigError(f'[tools.audio].readings 를 읽을 수 없음:{settings["readings"]} ({e})') from None

    # 4) 살펴보기에 쓸 받아쓰기 서버 => 이 컴퓨터나 사내 주소일 때만
    if settings["check"]:
        url = str(recording.get("url") or "")
        if not is_internal_address(url=url, internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
            raise ConfigError("[tools.audio].check 를 켜려면 [web.recording].url 이 이 컴퓨터나 사내 주소여야 함")
        settings["stt_url"], settings["stt_model"] = url, str(recording.get("model") or "")


# 깔린 ffmpeg 찾기 -out: 경로 ('' = 없음)
def find_ffmpeg()->str:
    for path in [shutil.which("ffmpeg")] + FFMPEG_PLACES:
        if path and os.access(path, os.X_OK):
            return path
    return ""


#----------------------------------------------------------------------
# 받아 둔 모델의 실제 폴더 -in : '…/models--mlx-community--Qwen3-TTS-…' (허깅페이스가 받은 모양) -out: 그 안의 쓰는 판 폴더. 다른 모양이면 그대로
#----------------------------------------------------------------------
def _downloaded_model(path:str)->str:
    try:
        with open(os.path.join(path, "refs", "main"), encoding="utf-8") as f:
            return os.path.join(path, "snapshots", f.read().strip())
    except OSError:
        return path


# 켰는데 쓸 수 없는 까닭 ('' 이면 쓸 수 있음)
def _audio_off_reason(settings:dict)->str:
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return "애플 실리콘 맥에서만 쓸 수 있음"
    if not os.path.isabs(settings["python"]) or not os.access(settings["python"], os.X_OK):
        return f'mlx-audio 를 깐 파이썬이 없음: {settings["python"]}'
    if not os.path.isabs(settings["model_path"]) or not os.path.isfile(os.path.join(settings["model_path"], "config.json")):
        return f'음성 모델 폴더가 없음: {settings["model_path"]}'
    if not os.access(settings["ffmpeg"], os.X_OK):
        return "ffmpeg 가 없음 ([tools.audio].ffmpeg)"
    return ""


#----------------------------------------------------------------------
# [bong][2026-12-29] 뽑은 값을 색인에 저장 · 조건으로 찾기의 설정 [tools.extract.index] (DA-035)
# -out: {'enabled', 'max_matches', 'off_reason'} => 켰는데 쓸 수 없으면 enabled = False 이고 off_reason 에 까닭
#----------------------------------------------------------------------
def _extract_index_settings(config:dict)->dict:
    section = config.get("tools", {}).get(EXTRACT_TOOL, {}).get("index", {})
    if not isinstance(section, dict):
        raise ConfigError("[tools.extract.index] 는 절이어야 함")
    is_on = section.get("enabled", False)
    if not isinstance(is_on, bool):
        raise ConfigError(f'[tools.extract.index].enabled 는 true · false 여야 함:{is_on!r}')
    max_matches = section.get("max_matches", 200)
    if isinstance(max_matches, bool) or not isinstance(max_matches, int) or not 1 <= max_matches <= 1000:
        raise ConfigError(f'[tools.extract.index].max_matches 는 1 ~ 1000 여야 함:{max_matches!r}')
    off_reason = "" if is_on else "[tools.extract.index].enabled = false"
    # 색인을 서버에 두면 여러 컴퓨터가 함께 쓰는데 저장한 값은 이 컴퓨터의 파일에 있어 서로 어긋남 => 켜지 않음
    if is_on and store_backend(config) == "uni" and uni_store_settings(config)["type"] != "sqlite":
        is_on, off_reason = False, "UNI-INDEX 색인을 서버에 둠 (이 컴퓨터의 파일에 두었을 때만 됨)"
    return {"enabled": is_on, "max_matches": max_matches, "off_reason": off_reason}


#----------------------------------------------------------------------
# 설정 읽기
# -option : path = 설정 파일 (default=None → deepagent/config/config.toml)
# [bong][2026-12-23] -option : policy_path = 관리자 정책 파일 (default=None → 운영체제마다 고정된 곳). 시험만 넘긴다 (DA-014 FR-002)
# -out: config:dict (잘못되면 ConfigError)
#----------------------------------------------------------------------
def load_config(path:str | None=None, policy_path:str | None=None)->dict:
    if path is None:
        path = DEFAULT_CONFIG_PATH
    if not os.path.isfile(path):
        raise ConfigError(f'설정 파일 없음:{path}')

    # 1) 기본 설정 + 이 컴퓨터 설정 겹치기
    config = _read_toml(path)
    config_dir = os.path.dirname(os.path.abspath(path))
    local_path = os.path.join(config_dir, LOCAL_CONFIG_NAME)
    if os.path.isfile(local_path):
        config = _deep_merge(config, _read_toml(local_path))

    # [bong][2026-12-22] 평가할 모델 · 주소 덮기 (이 두 키만, DA-012)
    for env_name, key in [(EVAL_MODEL_ENV, "model"), (EVAL_BASE_URL_ENV, "base_url")]:
        if os.environ.get(env_name, "") != "":
            config.setdefault("llm", {})[key] = os.environ[env_name]

    # 2) 환경변수 풀기
    # [bong][2026-12-23] 등급 서버의 키는 환경변수로만 (DA-015 FR-007) => 설정 파일에 적힌 키가 남거나 복사되지 않게. 오류에 키를 보이지 않음
    grade_api_key = str(config.get("guard", {}).get("classify", {}).get("api_key", ""))
    if grade_api_key != "" and not grade_api_key.startswith(ENV_PREFIX):
        raise ConfigError('[guard.classify].api_key 는 파일에 바로 적지 않고 "env:환경변수이름" 으로 적어야 함')
    # [bong][2026-12-24] MCP 서버의 토큰은 풀지 않고 그대로 둠 (DA-017 US4) => mcp serve 만 푼다. 토큰이 없는 창에서도 ask 등이 되게
    mcp_token = config.get("mcp_server", {}).pop("token", None)
    config = _resolve_env(config)
    if mcp_token is not None:
        config["mcp_server"]["token"] = mcp_token

    #==============================================================
    # [bong][2026-12-23] 관리자 정책 (DA-014) => 사용자 값이 모두 정해진 뒤, 값 검사 · 경로 바꾸기 앞에서
    #==============================================================
    config.pop(POLICY_KEY, None)                        # 설정 파일에 적어 정책이 있는 척하지 못하게
    policy = read_policy(default_policy_path() if policy_path is None else policy_path)
    if policy is not None:
        config[POLICY_KEY] = apply_policy(config=config, policy=policy, known=known_values(_read_toml(DEFAULT_CONFIG_PATH)))
        _check_eval_address(config)

    from .care_setup import care_settings               # [bong][2027-01-02] 챙김 값 검사 (DA-050) => 꺼져 있어도 틀린 값은 시작할 때 알림
    care_settings(config)
    from .worklog_setup import worklog_settings         # [bong][2027-01-02] 작업 장부 값 검사 (DA-052)
    worklog_settings(config)
    from .research_setup import research_settings       # [bong][2027-01-02] 조사 보고 값 검사 (DA-051)
    research_settings(config)

    _prepare_grade_tool(config)
    _prepare_media_tool(config)                         # [bong][2026-12-24] UI-001 2단계
    _prepare_extract_tool(config)                       # [bong][2026-12-28] DA-031
    _prepare_audio_tool(config)                         # [bong][2027-01-02] DA-049
    _prepare_survey_tool(config)                        # [bong][2027-01-02] DA-053
    _prepare_image_tool(config)                         # [bong][2027-01-01] DA-045

    # 3) 꼭 있어야 하는 값 확인
    for section_name, key in REQUIRED_KEYS:
        value = config.get(section_name, {}).get(key)
        if value is None or value == "":
            raise ConfigError(f'설정 값 없음:[{section_name}].{key}')
    check_db_name(config["mongo"]["db"])
    store_backend(config)                               # [bong][2026-12-24] 저장 방식이 잘못 적혔으면 여기서 알림

    # 4) 상대경로 → 절대경로
    root = config_dir
    if os.path.basename(config_dir) == "config":
        root = os.path.dirname(config_dir)
    for section_path, key in PATH_KEYS:
        section = config
        for name in section_path:
            section = section.get(name, {})
        if section.get(key):
            section[key] = os.path.normpath(os.path.join(root, section[key]))
    if isinstance(config.get("hooks"), dict):           # [bong][2026-12-30] 훅의 작업 폴더 (DA-037)
        config["hooks"][HOOKS_FOLDER_KEY] = root
    for key in ["dirs", "form_dirs"]:                   # [bong][2026-12-23] 레시피 폴더는 목록 (DA-013). [bong][2026-12-31] form_dirs = 양식 폴더 (DA-044 US10)
        folders = config.get("recipes", {}).get(key)
        if isinstance(folders, list) and all(isinstance(folder, str) and folder != "" for folder in folders):
            config["recipes"][key] = [os.path.normpath(os.path.join(root, os.path.expanduser(folder))) for folder in folders]
    # [bong][2026-12-31] 그림 폴더 · 파워포인트 양식 (DA-009 US8 · US9) => 틀린 모양은 블록이 알림
    create = config["tools"].get("create", {})
    folders = create.get("picture_dirs")
    if isinstance(folders, list) and all(isinstance(folder, str) and folder.strip() != "" for folder in folders):
        create["picture_dirs"] = [os.path.normpath(os.path.join(root, os.path.expanduser(folder))) for folder in folders]
        # [bong][2027-01-01] 만든 그림을 발표자료에 넣을 수 있게 그림 폴더도 찾음 (DA-045 US4)
        if IMAGE_TOOL in config["tools"]["enabled"]:
            made_dir = str(config["tools"][IMAGE_TOOL].get("output_dir") or "").strip()
            made_dir = os.path.normpath(os.path.expanduser(made_dir)) if made_dir != "" else ""
            if os.path.isabs(made_dir) and made_dir not in create["picture_dirs"]:
                create["picture_dirs"].append(made_dir)
    design = create.get("pptx_design")
    if isinstance(design, str) and design.strip() != "":
        create["pptx_design"] = os.path.normpath(os.path.join(root, os.path.expanduser(design.strip())))
    elif isinstance(design, dict) and isinstance(design.get("file"), str) and design["file"].strip() != "":
        design["file"] = os.path.normpath(os.path.join(root, os.path.expanduser(design["file"].strip())))
    # [bong][2026-12-25] 한글 양식 파일 (DA-009 US4) => 상대경로는 다른 값처럼 저장소 폴더 기준, 틀린 모양은 블록이 알림
    templates = config["tools"].get("create", {}).get("templates", {})
    if isinstance(templates, dict):
        for setting in templates.values():
            if isinstance(setting, dict) and isinstance(setting.get("file"), str) and setting["file"].strip() != "":
                setting["file"] = os.path.normpath(os.path.join(root, os.path.expanduser(setting["file"].strip())))
    return config
