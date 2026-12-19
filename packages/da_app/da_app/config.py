#----------------------------------------------------------------------
# 설정 읽기 — config/config.toml + config.local.toml
# - 상대경로는 deepagent 폴더(설정 파일이 있는 config/ 의 위) 기준
# - "env:이름" 은 환경변수 값으로 바꾼다
#----------------------------------------------------------------------
import os
import tomllib

from da_core import ConfigError

__all__ = ["load_config", "check_db_name", "DEFAULT_CONFIG_PATH"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "config.toml")
LOCAL_CONFIG_NAME = "config.local.toml"
ENV_PREFIX = "env:"
FORBIDDEN_DB_PREFIX = "agentic_rag"         # AgenticRAG 운영 DB 를 실수로 덮어쓰지 않게 막는 이름

# 절대경로로 바꿀 값 (절 경로, 키)
PATH_KEYS = [(["parser"], "lib_path"), (["parser", "chunk"], "tokenizer"),
             (["trace"], "dir")]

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
# 설정 읽기
# -option : path = 설정 파일 (default=None → deepagent/config/config.toml)
# -out: config:dict (잘못되면 ConfigError)
#----------------------------------------------------------------------
def load_config(path:str | None=None)->dict:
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

    # 2) 환경변수 풀기
    config = _resolve_env(config)

    # 3) 꼭 있어야 하는 값 확인
    for section_name, key in REQUIRED_KEYS:
        value = config.get(section_name, {}).get(key)
        if value is None or value == "":
            raise ConfigError(f'설정 값 없음:[{section_name}].{key}')
    check_db_name(config["mongo"]["db"])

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
    return config
