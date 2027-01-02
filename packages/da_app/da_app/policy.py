#----------------------------------------------------------------------
# 관리자 잠금 정책 (DA-014) — 관리자가 둔 policy.toml 이 사용자 설정보다 우선한다
# - 정책 파일이 없으면 아무 일도 하지 않는다
# - 있는데 읽지 못하거나 틀린 곳이 있으면 실행을 거부한다 => 잠겼다고 믿는 값이 안 잠긴 채 도는 일을 막음
# - 정책은 좁히기만 한다 : allow 는 상한, deny 가 우선, [agent] 는 최댓값
# - 정책 파일의 위치는 운영체제마다 고정이다. 설정 · 환경변수 · 명령 인자로 바꿀 수 없다
#
# 호출 예시
# policy = read_policy(default_policy_path())                 # 없으면 None
# report = apply_policy(config=config, policy=policy, known=known_values(default_config))   # config 를 바로 고침
# print(report.locked, report.removed_tools)
#----------------------------------------------------------------------
import hashlib
import os
import stat
import sys
import tomllib
from dataclasses import asdict, dataclass, field, replace

from da_core import CONSTRAINED_TOOLS, ConfigError, canonical_path, constraint_text, is_same_or_under, nfc, parse_constraints

__all__ = ["POLICY_KEY", "STANDARD_BLOCKS", "PolicyReport", "PolicyFile", "default_policy_path", "read_policy", "known_values",
           "apply_policy", "policy_report", "locked_mark", "check_output_dir", "is_tool_blocked", "refuse_locked_argument",
           "policy_notices", "arg_constraints", "constraint_lines"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
POLICY_KEY = "_policy"                  # 설정(config)에서 잠금 보고를 두는 자리
POLICY_VERSION = 1
POLICY_FILE_NAME = "policy.toml"
MAC_POLICY_DIR = "/Library/Application Support/deepagent"
LINUX_POLICY_DIR = "/etc/deepagent"
SHA_SHOW_CHARS = 12                     # 화면에 보일 지문 길이
LOCKED_TEXT = "(관리자 정책으로 잠김)"

# 절마다 쓸 수 있는 키 ([fixed] 는 키가 자유라 따로 검사)
SECTION_KEYS = {"tools": ["allow", "deny"], "read_roots": ["within"], "output": ["within"],
                "agent": ["max_model_calls", "max_tool_calls", "time_budget_sec"], "eval": ["allow_external"]}
TOP_KEYS = ["version", "name", "fixed", "approval"] + list(SECTION_KEYS)       # [bong][2026-12-29] approval = 도구마다의 인자 제약 (DA-034)

# 기본 블록 이름 → 클래스 이름 => 금지한 블록을 다른 이름으로 등록해 켜는 일을 막는 데 씀 (config.toml 과 같은지 시험이 확인)
STANDARD_BLOCKS = {"rag": "RagToolBlock", "index": "IndexToolBlock", "shell": "ShellToolBlock", "read": "ReadToolBlock",
                   "create": "CreateToolBlock", "mpower": "MpowerToolBlock", "mpower_save": "MpowerSaveBlock",
                   "grade": "GradeToolBlock",          # [bong][2026-12-23] DA-018
                   "media": "MediaToolBlock",          # [bong][2026-12-24] UI-001 2단계
                   "extract": "ExtractToolBlock",      # [bong][2026-12-28] DA-031
                   "survey": "SurveyToolBlock",         # [bong][2027-01-02] DA-053
                   "audio": "AudioToolBlock",           # [bong][2027-01-02] DA-049
                   "image": "ImageToolBlock"}          # [bong][2027-01-01] DA-045
SECRET_WORDS = ["uri", "key", "secret", "password", "token"]     # 이런 말이 든 키의 값은 화면에 보이지 않음 (비밀번호가 들 수 있음)


# 읽은 정책 파일
@dataclass
class PolicyFile:
    path: str
    sha256: str
    data: dict
    warnings: list = field(default_factory=list)


# 잠금 보고 => doctor · tools · 시작 알림 · 실행 기록이 씀
@dataclass
class PolicyReport:
    path: str
    sha256: str
    name: str = ""
    locked: list = field(default_factory=list)          # 정책이 정한 것 ['mpower.allow_external_llm', 'tools.deny', …]
    fixed_keys: list = field(default_factory=list)      # 그중 값이 고정된 설정 키
    overridden: list = field(default_factory=list)      # 무시된 사용자 값 [{'key', 'user', 'policy'}]
    removed_tools: list = field(default_factory=list)   # 사용자가 켰지만 빠진 블록 [{'name', 'reason'}]
    removed_roots: list = field(default_factory=list)   # 빠진 읽기 폴더 [{'section', 'path'}]
    capped: list = field(default_factory=list)          # 줄인 상한 [{'key', 'user', 'policy'}]
    tools_allow: list | None = None                     # None 이면 상한 없음
    tools_deny: list = field(default_factory=list)
    output_within: list | None = None                   # 저장 폴더 상한 (실제 경로). None 이면 제한 없음
    eval_allow_external: bool | None = None
    arg_constraints: dict = field(default_factory=dict)     # [bong][2026-12-29] {'create_document': ArgConstraint} (DA-034)
    warnings: list = field(default_factory=list)

    def short_sha(self)->str:
        return self.sha256[:SHA_SHOW_CHARS]

    def as_dict(self)->dict:
        return asdict(self)


#######################################################################################################
# 파일 읽기
#######################################################################################################
#----------------------------------------------------------------------
# 이 운영체제의 정책 파일 위치
# => 윈도우의 %ProgramData% 는 사용자가 바꿀 수 있는 환경변수라 쓰지 않고, 운영체제에 직접 묻는다
#----------------------------------------------------------------------
def default_policy_path()->str:
    if sys.platform == "darwin":
        return os.path.join(MAC_POLICY_DIR, POLICY_FILE_NAME)
    if sys.platform == "win32":
        return os.path.join(_windows_program_data(), "deepagent", POLICY_FILE_NAME)
    return os.path.join(LINUX_POLICY_DIR, POLICY_FILE_NAME)


def _windows_program_data()->str:
    import ctypes

    COMMON_APP_DATA = 0x23                                  # CSIDL_COMMON_APPDATA (보통 C:\ProgramData)
    buffer = ctypes.create_unicode_buffer(260)
    result = ctypes.windll.shell32.SHGetFolderPathW(None, COMMON_APP_DATA, None, 0, buffer)
    if result != 0 or buffer.value == "":
        raise ConfigError("관리자 정책 파일의 위치를 알 수 없습니다 (ProgramData 폴더를 찾지 못함)")
    return buffer.value


def _refuse(path:str, reason:str)->ConfigError:
    return ConfigError(f'관리자 정책 파일을 읽지 못했습니다: {path} — {reason}. 관리자에게 알리세요')


#----------------------------------------------------------------------
# 정책 파일 읽기 => 모양까지 검사한다. 설정에 있는 키인지는 apply_policy 가 본다
# -in : path = '/Library/Application Support/deepagent/policy.toml'
# -out: PolicyFile | None = 파일이 없으면 None (있는데 못 읽거나 틀리면 ConfigError)
#----------------------------------------------------------------------
def read_policy(path:str)->PolicyFile | None:
    # 1) 읽기 => '없음'과 '있는데 못 읽음'을 나눔
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        if os.path.islink(path):                            # 가리키는 곳이 없는 링크
            raise _refuse(path, "링크가 가리키는 파일이 없음") from None
        return None
    except OSError as e:
        raise _refuse(path, f'파일을 열 수 없음 ({e.strerror or type(e).__name__})') from e

    # 2) 문법
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise _refuse(path, "UTF-8 글이 아님") from e
    except tomllib.TOMLDecodeError as e:
        raise _refuse(path, f'문법 오류 ({e})') from e

    # 3) 판 번호 · 모르는 키 · 값의 모양
    _check_shape(path=path, data=data)
    return PolicyFile(path=path, sha256=hashlib.sha256(raw).hexdigest(), data=data, warnings=_mode_warnings(path))


def _is_number(value)->bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_text_list(value)->bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() != "" for item in value)


def _check_shape(path:str, data:dict):
    if len(data) == 0:
        raise _refuse(path, "파일이 비어 있음")
    version = data.get("version")
    if type(version) is not int or version != POLICY_VERSION:       # true · 1.0 은 받지 않음
        raise _refuse(path, f'version 이 없거나 모르는 값임 (지금 값: {version!r}, 이 판은 {POLICY_VERSION})')
    for key in data:
        if key not in TOP_KEYS:
            raise _refuse(path, f'모르는 항목 {key!r}')
    if not isinstance(data.get("name", ""), str):
        raise _refuse(path, "name 은 글이어야 함")
    if not isinstance(data.get("fixed", {}), dict):
        raise _refuse(path, "[fixed] 는 절이어야 함")
    if not isinstance(data.get("approval", {}), dict):
        raise _refuse(path, "[approval] 은 절이어야 함")

    for section_name, allowed_keys in SECTION_KEYS.items():
        section = data.get(section_name, {})
        if not isinstance(section, dict):
            raise _refuse(path, f'[{section_name}] 는 절이어야 함')
        for key, value in section.items():
            if key not in allowed_keys:
                raise _refuse(path, f'[{section_name}] 에 모르는 키 {key!r}')
            if section_name == "agent":
                is_good = _is_number(value) and value >= 1      # nan 도 여기서 걸림
                hint = "1 이상의 숫자"
            elif section_name == "eval":
                is_good = isinstance(value, bool)
                hint = "true · false"
            else:
                is_good = _is_text_list(value)
                hint = '글 목록 (예: ["이름"])'
            if not is_good:
                raise _refuse(path, f'[{section_name}].{key} 는 {hint}여야 함')


#----------------------------------------------------------------------
# 일반 사용자가 정책을 고칠 수 있는지 (맥 · 리눅스) => 막지는 않고 알리기만 함 (서명은 2단계)
# => 파일이 관리자 것이어도 폴더에 쓸 수 있으면 파일을 바꿔치기할 수 있어 폴더도 본다
# => 윈도우는 1단계에서 보지 않음
#----------------------------------------------------------------------
def _mode_warnings(path:str)->list[str]:
    if sys.platform == "win32":
        return []
    warnings:list = []
    real_path = os.path.realpath(path)
    for kind, target in [("파일을", real_path), ("폴더를", os.path.dirname(real_path))]:
        info = os.stat(target)
        is_others_writable = (info.st_mode & 0o022) != 0
        if info.st_uid != 0 or is_others_writable:
            mode = format(stat.S_IMODE(info.st_mode), "04o")
            warnings.append(f'정책 {kind} 일반 사용자가 고칠 수 있습니다 (소유자 번호 {info.st_uid}, 권한 {mode}, 서명은 2단계)')
    return warnings


#######################################################################################################
# 설정에 적용
#######################################################################################################
#----------------------------------------------------------------------
# 설정에 있는 모든 '절.키' 와 기본값 => [fixed] 의 오타 · 타입 검사에 씀
# -in : config = 기본 설정(config.toml)
# -out: {'llm.model': 'qwen4…', 'tools.read.read_roots': […], …}
#----------------------------------------------------------------------
def known_values(config:dict, prefix:str="")->dict:
    values:dict = {}
    for key, value in config.items():
        full_key = f'{prefix}{key}'
        found = known_values(config=value, prefix=f'{full_key}.') if isinstance(value, dict) else {full_key: value}
        for found_key, found_value in found.items():
            if found_key in values:                         # "a.b" 와 a.b 두 모양으로 적으면 어느 쪽인지 알 수 없음
                raise ConfigError(f'같은 키를 두 번 적음:{found_key}')
            values[found_key] = found_value
    return values


# 기본값과 같은 종류의 값인지 (숫자끼리는 정수 · 소수를 섞어도 됨)
def _is_same_type(value, default)->bool:
    if _is_number(value) and _is_number(default):
        return value == value and value not in (float("inf"), float("-inf"))       # nan · inf 는 안 됨
    if isinstance(default, list):
        return isinstance(value, list) and all(isinstance(item, str) for item in value)     # 설정의 목록은 모두 글 목록
    return type(value) is type(default)


def _get_value(config:dict, full_key:str):
    section = config
    names = full_key.split(".")
    for name in names[:-1]:
        section = section.get(name) if isinstance(section, dict) else None
    return section.get(names[-1]) if isinstance(section, dict) else None


def _set_value(config:dict, full_key:str, value):
    section = config
    names = full_key.split(".")
    for name in names[:-1]:
        if not isinstance(section.get(name), dict):
            section[name] = {}
        section = section[name]
    section[names[-1]] = value


# 화면에 보일 값 (비밀번호가 들 수 있는 키는 가림)
def _shown(full_key:str, value):
    last_name = full_key.split(".")[-1].lower()
    if any(word in last_name for word in SECRET_WORDS):
        return "(가림)"
    return value


#----------------------------------------------------------------------
# 정책의 폴더 → 실제 경로
# => '~' 는 실행하는 사용자의 홈. HOME 환경변수를 바꿔 상한을 옮기지 못하게 운영체제의 사용자 목록에서 얻는다
#----------------------------------------------------------------------
def _policy_folder(path:str, text:str)->str:
    cleaned = text.strip()
    if sys.platform == "win32":
        expanded = os.path.expanduser(cleaned)
    elif cleaned == "~" or cleaned.startswith("~/"):
        import pwd                                          # 유닉스에만 있어 여기서 import
        expanded = pwd.getpwuid(os.getuid()).pw_dir + cleaned[1:]
    else:
        expanded = cleaned
    if not os.path.isabs(expanded):
        raise _refuse(path, f'폴더는 절대경로나 ~ 로 적어야 함 ({text!r})')
    return canonical_path(expanded)


def _is_within(folder:str, limits:list[str])->bool:
    real_folder = canonical_path(os.path.expanduser(folder.strip()))        # 링크 · '..' 를 푼 실제 경로로 비교
    return any(is_same_or_under(path=real_folder, parent=limit) for limit in limits)


#----------------------------------------------------------------------
# 정책을 설정에 적용 => config 를 바로 고친다
# -in : config = 겹치기가 끝난 설정, policy = read_policy 결과, known = known_values(기본 설정)
# -out: PolicyReport (정책이 이 판의 설정과 맞지 않으면 ConfigError)
#----------------------------------------------------------------------
def apply_policy(config:dict, policy:PolicyFile, known:dict)->PolicyReport:
    data = policy.data
    report = PolicyReport(path=policy.path, sha256=policy.sha256, name=data.get("name", ""), warnings=list(policy.warnings))

    # 1) 값 고정 — 가장 먼저 (tools.enabled 를 고정해도 아래에서 allow · deny 를 다시 거침)
    _apply_fixed(config=config, policy=policy, known=known, report=report)

    # 2) 읽기 폴더 → 도구 : 읽을 폴더가 하나도 안 남은 도구는 함께 끔
    empty_tools = _apply_read_roots(config=config, policy=policy, report=report)
    _apply_tools(config=config, policy=policy, report=report, empty_tools=empty_tools)

    # 3) 저장 폴더 · 호출 상한 · 평가
    _apply_output(config=config, policy=policy, report=report)
    _apply_agent(config=config, policy=policy, report=report)
    if "allow_external" in data.get("eval", {}):
        report.eval_allow_external = data["eval"]["allow_external"]
        report.locked.append("eval.allow_external")

    _apply_approval(config=config, policy=policy, report=report)       # [bong][2026-12-29] DA-034

    # 4) 잠근 것처럼 보이지만 돌아갈 길이 남은 정책은 알림
    is_sending_locked = _get_value(config, "mpower.allow_external_llm") is False and "mpower.allow_external_llm" in report.fixed_keys
    if (is_sending_locked or report.eval_allow_external is False) and "mpower.internal_hosts" not in report.fixed_keys:
        report.warnings.append("[mpower].internal_hosts 가 고정되지 않아, 사용자가 회사 밖 주소를 사내로 적을 수 있습니다")
    return report


def _apply_fixed(config:dict, policy:PolicyFile, known:dict, report:PolicyReport):
    fixed = known_values(policy.data.get("fixed", {}))      # 따옴표 없이 적은 mpower.allow… = false 도 같은 뜻으로 펼침
    for full_key, value in fixed.items():
        if full_key not in known:
            raise _refuse(policy.path, f'[fixed] 에 이 판의 설정에 없는 키 {full_key!r}')
        if not _is_same_type(value=value, default=known[full_key]):
            raise _refuse(policy.path, f'[fixed] {full_key} 의 값 종류가 다름 (적힌 값 {_shown(full_key, value)!r}, 기본 설정은 {type(known[full_key]).__name__})')
        if isinstance(value, str) and value.startswith("env:"):
            raise _refuse(policy.path, f'[fixed] {full_key} 에 환경변수(env:)는 쓸 수 없음 (사용자가 바꿀 수 있음)')
        user_value = _get_value(config=config, full_key=full_key)
        if user_value != value or type(user_value) is not type(value):
            report.overridden.append({"key": full_key, "user": _shown(full_key, user_value), "policy": _shown(full_key, value)})
        _set_value(config=config, full_key=full_key, value=value)
        report.fixed_keys.append(full_key)
        report.locked.append(full_key)


# [tools] 안의 도구 설정 절들 (이름, 설정)
def _tool_sections(config:dict)->list[tuple]:
    return [(name, section) for name, section in config.get("tools", {}).items() if isinstance(section, dict)]


#----------------------------------------------------------------------
# 읽기 폴더 상한 => read_roots 가 있는 모든 도구 절에 적용 (다른 이름으로 등록한 블록도)
# -out: empty_tools:list = 폴더가 모두 빠진 도구 이름
#----------------------------------------------------------------------
def _apply_read_roots(config:dict, policy:PolicyFile, report:PolicyReport)->list[str]:
    section = policy.data.get("read_roots", {})
    if "within" not in section:
        return []
    report.locked.append("read_roots.within")
    limits = [_policy_folder(path=policy.path, text=item) for item in section["within"]]
    empty_tools:list = []
    enabled = config.get("tools", {}).get("enabled", [])
    for name, tool_config in _tool_sections(config):
        read_roots = tool_config.get("read_roots")
        if not _is_text_list(read_roots):                   # 없거나 모양이 틀림 => 도구를 만들 때 지금처럼 거부됨
            continue
        kept:list = []
        for folder in read_roots:
            if _is_within(folder=folder, limits=limits):
                kept.append(folder)
            elif name in enabled:                           # 켜지 않은 도구의 폴더는 빼기만 하고 알리지 않음
                report.removed_roots.append({"section": f'tools.{name}', "path": folder})
        tool_config["read_roots"] = kept
        if len(read_roots) > 0 and len(kept) == 0:
            empty_tools.append(name)
    return empty_tools


#----------------------------------------------------------------------
# 이 이름으로 켜면 실제로 무엇이 켜지는지 => 자기 이름 + 같은 클래스를 쓰는 기본 블록
# -in : name = '내도구', tool_config = {'block': 'da_tool_mpower.save_block:MpowerSaveBlock'}
# -out: ['내도구', 'mpower_save']
#----------------------------------------------------------------------
def _effective_names(name:str, tool_config:dict)->list[str]:
    names = [name]
    class_name = str(tool_config.get("block", "")).split(":")[-1].strip()
    for standard_name, standard_class in STANDARD_BLOCKS.items():
        if class_name == standard_class and standard_name != name:
            names.append(standard_name)
    return names


def _is_blocked(names:list[str], allow:list[str] | None, deny:list[str])->bool:
    is_denied = any(name in deny for name in names)
    is_over_limit = allow is not None and any(name not in allow for name in names)
    return is_denied or is_over_limit


def _apply_tools(config:dict, policy:PolicyFile, report:PolicyReport, empty_tools:list[str]):
    section = policy.data.get("tools", {})
    report.tools_allow = section.get("allow")
    report.tools_deny = section.get("deny", [])
    for key in ["allow", "deny"]:
        if key in section:
            report.locked.append(f'tools.{key}')
    if len(section) == 0 and len(empty_tools) == 0:
        return

    # 금지 목록의 오타는 거부 (금지된 줄 아는데 안 막힘), 허용 목록의 오타는 더 좁아질 뿐이라 알리기만
    sections = dict(_tool_sections(config))
    known_names = set(STANDARD_BLOCKS) | set(sections)
    for name in report.tools_deny:
        if name not in known_names:
            raise _refuse(policy.path, f'[tools].deny 에 모르는 도구 이름 {name!r}')
    for name in report.tools_allow or []:
        if name not in known_names:
            report.warnings.append(f'[tools].allow 의 {name!r} 은(는) 이 컴퓨터에 없는 도구 이름입니다')

    enabled = config.get("tools", {}).get("enabled")
    if not isinstance(enabled, list) or not all(isinstance(name, str) for name in enabled):
        raise ConfigError("[tools].enabled 는 블록 이름 목록이어야 함")
    kept:list = []
    for name in enabled:
        names = _effective_names(name=name, tool_config=sections.get(name, {}))
        if _is_blocked(names=names, allow=report.tools_allow, deny=report.tools_deny):
            report.removed_tools.append({"name": name, "reason": "관리자가 끈 도구"})
        elif name in empty_tools:
            report.removed_tools.append({"name": name, "reason": "읽을 폴더가 모두 관리자가 정한 범위 밖"})
        else:
            kept.append(name)
    config["tools"]["enabled"] = kept


def _apply_output(config:dict, policy:PolicyFile, report:PolicyReport):
    section = policy.data.get("output", {})
    if "within" not in section:
        return
    report.locked.append("output.within")
    report.output_within = [_policy_folder(path=policy.path, text=item) for item in section["within"]]
    sections = dict(_tool_sections(config))
    for name in config.get("tools", {}).get("enabled", []):         # 켜지 않은 저장 도구 때문에 멈추지는 않음
        #==============================================================
        # [bong][2027-01-01] 그림 도구는 목록에 늘 적혀 있고 [tools.image].enabled 로 켬 (DA-045) => 꺼 둔 것 때문에 멈추지 않게
        # => 이 이름은 config.py 가 enabled 를 보고 도구에서 빼므로, 건너뛰어도 밖에 저장할 길이 생기지 않음
        #==============================================================
        if name in ["image", "audio"] and sections.get(name, {}).get("enabled") is not True:
            continue
        output_dir = sections.get(name, {}).get("output_dir")
        # [bong][2027-01-01] 기본으로 켜져 있어, 사용자가 켠 적이 없어도 걸림 => 멈추지 않고 그 도구만 뺌. [bong][2027-01-02] 음성도 같음 (DA-049) (밖에 저장할 길은 없음)
        if name in ["image", "audio"] and isinstance(output_dir, str) and not _is_within(folder=output_dir, limits=report.output_within):
            config["tools"]["enabled"] = [kept for kept in config["tools"]["enabled"] if kept != name]
            report.removed_tools.append({"name": name, "reason": "저장 폴더가 관리자가 정한 범위 밖"})
            continue
        if isinstance(output_dir, str) and output_dir.strip() != "":
            check_output_dir(report=report, output_dir=output_dir, label=f'[tools.{name}].output_dir')


#----------------------------------------------------------------------
# 저장 폴더가 정책 안인지 (밖이면 ConfigError) => 예약의 결과 폴더는 예약을 등록 · 실행할 때 부른다
# -in : report = PolicyReport | None, output_dir = '~/Documents/deepagent', label = '[schedule].output_dir'
#----------------------------------------------------------------------
def check_output_dir(report:PolicyReport | None, output_dir:str, label:str):
    if report is None or report.output_within is None:
        return
    if not _is_within(folder=output_dir, limits=report.output_within):
        raise ConfigError(f'{label} 이(가) 관리자가 정한 저장 폴더 밖입니다: {output_dir} (쓸 수 있는 곳: {", ".join(report.output_within)})')


# 호출 상한 => 작은 쪽
def _apply_agent(config:dict, policy:PolicyFile, report:PolicyReport):
    for key, limit in policy.data.get("agent", {}).items():
        full_key = f'agent.{key}'
        report.locked.append(full_key)
        user_value = _get_value(config=config, full_key=full_key)
        try:
            user_number = float(user_value) if user_value is not None else None     # "30" 처럼 글로 적어도 쓰이는 값이라 숫자로 봄
        except (TypeError, ValueError):
            raise ConfigError(f'[agent].{key} 는 숫자여야 함:{user_value!r}') from None
        if user_number is not None and user_number <= limit:        # nan 은 여기서 거짓 => 정책 값으로
            continue
        if user_value is not None:
            report.capped.append({"key": full_key, "user": user_value, "policy": limit})
        _set_value(config=config, full_key=full_key, value=limit)


#----------------------------------------------------------------------
# [bong][2026-12-29] 저장 도구의 인자 제약 (DA-034) => 판정은 에이전트가 함. 여기서는 읽어 보고에 담기만
#----------------------------------------------------------------------
def _apply_approval(config:dict, policy:PolicyFile, report:PolicyReport):
    section = policy.data.get("approval", {})
    for tool in section:
        if _is_read_tool(config=config, tool=tool):
            raise _refuse(policy.path, f'[approval.{tool}] — 읽기 도구에는 제약을 둘 수 없음')
    try:
        report.arg_constraints = parse_constraints(section)
    except ValueError as e:
        raise _refuse(policy.path, str(e)) from None
    for tool in report.arg_constraints:
        report.locked.append(f'approval.{tool}')


# 알려진 읽기 도구인지 => 제약을 걸 수 있는 도구가 아닐 때만 블록을 불러와 봄 (맞는 정책이면 시간이 들지 않음)
def _is_read_tool(config:dict, tool:str)->bool:
    from .registry import block_infos

    if tool in CONSTRAINED_TOOLS:
        return False
    try:
        infos = block_infos(config.get("tools", {}))
    except Exception:                                       # 블록을 불러오지 못하면 '모르는 이름' 으로 거부됨
        return False
    return any(spec.name == tool and spec.side_effect == "read" for info in infos.values() for spec in info.tools)


#######################################################################################################
# 다른 곳에서 물어보는 것
#######################################################################################################
# 설정에 붙은 잠금 보고 -out: PolicyReport | None (정책 없음)
def policy_report(config:dict)->PolicyReport | None:
    report = config.get(POLICY_KEY)
    return report if isinstance(report, PolicyReport) else None


# 거절 글 끝에 붙일 말 (그 설정이 고정돼 있을 때만) -out: ' (관리자 정책으로 잠김)' | ''
def locked_mark(config:dict, full_key:str)->str:
    report = policy_report(config)
    is_locked = report is not None and full_key in report.fixed_keys
    return f' {LOCKED_TEXT}' if is_locked else ""


# 정책이 막은 도구인지 (사용자가 켰는지와 상관없이)
def is_tool_blocked(config:dict, name:str)->bool:
    report = policy_report(config)
    if report is None:
        return False
    return _is_blocked(names=[name], allow=report.tools_allow, deny=report.tools_deny)


#----------------------------------------------------------------------
# [bong][2026-12-29] 에이전트에 넘길 인자 제약 (DA-034) => 도구가 붙이는 기본 확장자를 채움
# -out: {'create_document': ArgConstraint} (정책이 없으면 {})
#----------------------------------------------------------------------
def arg_constraints(config:dict)->dict:
    report = policy_report(config)
    if report is None:
        return {}
    default_extensions = {"mpower_save": ".docx", "save_extracted": ".xlsx", "create_document": ".md"}
    enabled = config.get("tools", {}).get("enabled", [])
    for name, tool_config in _tool_sections(config):        # create_document 는 설정의 첫 형식 (다른 이름으로 등록한 블록도)
        extensions = tool_config.get("extensions")
        is_create = name in enabled and "create" in _effective_names(name=name, tool_config=tool_config)
        if is_create and _is_text_list(extensions) and len(extensions) > 0:
            default_extensions["create_document"] = extensions[0].lower()
    template_extensions:dict = {}                           # [bong][2026-12-31] 양식마다의 형식 (DA-044)
    for name, tool_config in _tool_sections(config):
        templates = tool_config.get("templates")
        if name not in enabled or not isinstance(templates, dict):
            continue
        for template_name, setting in templates.items():
            if isinstance(setting, dict) and isinstance(setting.get("file"), str):
                template_extensions[nfc(template_name.strip())] = os.path.splitext(setting["file"].strip())[1].lower()
    result:dict = {}
    for tool, constraint in report.arg_constraints.items():
        result[tool] = replace(constraint, default_extension=default_extensions[tool], template_extensions=template_extensions)
    return result


# 도구의 제약 한 줄 -out: '제약: 확장자 .hwpx, 20,000자까지 (관리자 정책으로 잠김)' ({} 면 빈 dict)
def constraint_lines(config:dict)->dict[str, str]:
    report = policy_report(config)
    if report is None:
        return {}
    return {tool: f'제약: {constraint_text(constraint)} {LOCKED_TEXT}' for tool, constraint in report.arg_constraints.items()}


#----------------------------------------------------------------------
# 고정된 값을 명령 인자로 바꾸려 하면 거부 => 인자는 설정을 읽은 뒤에 덮으므로 따로 막아야 함
# -in : full_key = 'mongo.db', argument = '--db'
#----------------------------------------------------------------------
def refuse_locked_argument(config:dict, full_key:str, argument:str):
    if locked_mark(config=config, full_key=full_key) != "":
        raise ConfigError(f'{argument} 로 바꿀 수 없습니다: 설정 {full_key} 은(는) 관리자 정책으로 잠겨 있습니다')


# chat · web 을 시작할 때 알릴 글
def policy_notices(config:dict)->list[str]:
    report = policy_report(config)
    if report is None:
        return []
    notices:list = []
    for item in report.removed_tools:
        notices.append(f'{item["name"]} 도구는 관리자 정책으로 꺼져 있습니다 ({item["reason"]})')
    for item in report.removed_roots:
        notices.append(f'[{item["section"]}] 의 읽기 폴더 {item["path"]} 은(는) 관리자가 정한 범위 밖이라 뺐습니다')
    return notices
