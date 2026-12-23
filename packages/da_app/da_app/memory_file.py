#----------------------------------------------------------------------
# 사용자 지침 메모리 파일 (DA-016) — 사람이 쓴 짧은 지침을 읽어 지시문에 넣을 글로 만든다
# - 위치 : [memory].dir 의 AGENTS.md (기본 ~/.deepagent/memory/AGENTS.md)
# - 프로그램은 이 파일에 지침을 쓰지 않는다. 처음 열 때 빈 견본만 만든다
# - 비밀값처럼 보이는 줄은 지시문에 넣지 않고 줄 번호만 알린다 (그 줄의 글은 화면에 내지 않음)
#
# 호출 예시
# memory = load_memory(config)              # 꺼짐 · 파일 없음 · 지침 없음이면 memory.text = ''
#----------------------------------------------------------------------
import hashlib
import os
import re
import unicodedata

from da_core import ConfigError, UserMemory, remove_hidden_characters

__all__ = ["MEMORY_FILE_NAME", "memory_settings", "memory_path", "load_memory", "read_memory_file", "create_template", "tighten_memory",
           "find_secret_lines"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MEMORY_FILE_NAME = "AGENTS.md"
DEFAULT_SECTION = {"enabled": True, "dir": "~/.deepagent/memory", "max_chars": 2000}
MAX_CHARS_LIMIT = 20000                 # max_chars 로 적을 수 있는 가장 큰 값 (모델의 문맥을 다 차지하지 않게)
MAX_FILE_BYTES = 1_000_000              # 이보다 큰 파일은 지침이 아니라고 보고 읽지 않음
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

# 처음 만드는 견본 => 예시는 주석 안에 있어 그대로 두면 아무것도 적용되지 않음
TEMPLATE = """<!--
이 파일에 적은 지침은 deepagent 가 질문마다 읽습니다. 주석(이 부분)은 읽지 않습니다.
회사 문서의 글이나 비밀번호는 적지 마세요. 예시:
- 엠파워 = 문서중앙화
- 규정 질문의 답은 표로
- 내 출장 자료 폴더: ~/업무/출장
-->

## 용어

## 답 형식

## 자주 쓰는 폴더
"""

# 비밀값처럼 보이는 줄 => 지침은 다시 쓰면 되지만 새어 나간 비밀값은 되돌릴 수 없어 넓게 잡음
SECRET_PATTERNS = [
    re.compile(r"pass\s*word|passwd|passphrase|token|secret|credential|api[\s_-]*key|private[\s_-]*key|access[\s_-]*key|bearer\s", re.IGNORECASE),
    re.compile(r"비밀\s*번호|비번|패스워드|암호(?!화)|인증\s*키|비밀\s*키|주민\s*(등록)?\s*번호"),
    re.compile(r"(?:\d[ \-.]?){13,}"),                                      # 카드 · 주민 · 계좌번호 (사이에 줄표 · 빈칸이 있어도)
    re.compile(r"(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}"),       # 이름 없이 적은 긴 키
]


# 설정 절 + 빠진 키의 기본값 (값의 모양이 틀리면 ConfigError)
def memory_settings(config:dict)->dict:
    section = {**DEFAULT_SECTION, **config.get("memory", {})}
    if not isinstance(section["enabled"], bool):
        raise ConfigError(f'[memory].enabled 는 true · false 여야 함:{section["enabled"]!r}')
    if type(section["max_chars"]) is not int or not 1 <= section["max_chars"] <= MAX_CHARS_LIMIT:
        raise ConfigError(f'[memory].max_chars 는 1 ~ {MAX_CHARS_LIMIT} 의 정수여야 함:{section["max_chars"]!r}')
    folder = section["dir"]
    is_absolute = isinstance(folder, str) and os.path.isabs(os.path.expanduser(folder))
    if not is_absolute:                 # 실행한 폴더에 따라 다른 파일을 읽지 않게
        raise ConfigError(f'[memory].dir 는 "~/…" 나 전체 경로로 적어야 함:{folder!r}')
    return section


def memory_path(config:dict)->str:
    return os.path.join(os.path.expanduser(memory_settings(config)["dir"]), MEMORY_FILE_NAME)


#----------------------------------------------------------------------
# 비밀값처럼 보이는 줄 찾기
# -in : lines = ['- 답은 표로', 'api_key = abc']  → -out: [2] (1부터 센 줄 번호)
#----------------------------------------------------------------------
def find_secret_lines(lines:list[str])->list[int]:
    found:list = []
    for number, line in enumerate(lines, start=1):
        normal_line = unicodedata.normalize("NFKC", remove_hidden_characters(line))      # 전각 글자 · 숨은 글자로 비켜 가지 않게
        if any(pattern.search(normal_line) for pattern in SECRET_PATTERNS):
            found.append(number)
    return found


#----------------------------------------------------------------------
# 지침 읽기 => 읽지 못해도 예외를 내지 않는다 (지침 때문에 질문이 막히면 안 됨). 이유는 notices 에
# -in : config = 전체 설정
# -out: UserMemory (꺼짐이면 빈 값)
#----------------------------------------------------------------------
def load_memory(config:dict)->UserMemory:
    section = memory_settings(config)
    if not section["enabled"]:
        return UserMemory()
    return read_memory_file(path=memory_path(config), max_chars=section["max_chars"])


# 파일 하나 읽기 (평가는 이 함수로 다른 파일을 읽음)
def read_memory_file(path:str, max_chars:int)->UserMemory:
    # 1) 파일 → 글
    if not os.path.lexists(path):
        return UserMemory()
    if not os.path.isfile(path):
        return UserMemory(notices=["사용자 지침을 읽지 못했습니다: 보통 파일이 아님"])
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            return UserMemory(notices=["사용자 지침을 읽지 못했습니다: 파일이 너무 큼 (1MB 넘음)"])
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return UserMemory(notices=["사용자 지침을 읽지 못했습니다: UTF-8 글이 아님"])
    except OSError as e:
        return UserMemory(notices=[f'사용자 지침을 읽지 못했습니다: {e.strerror}'])

    # 2) 주석 지우기 (줄 번호가 밀리지 않게 줄바꿈은 남김) → 비밀값 줄 빼기
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = COMMENT.sub(lambda match: "\n" * match.group(0).count("\n"), text)
    lines = text.split("\n")
    dropped = find_secret_lines(lines)
    kept = [remove_hidden_characters(line).rstrip() for number, line in enumerate(lines, start=1) if number not in dropped]

    # 3) 제목만 있고 지침이 없으면 넣지 않음, 너무 길면 줄 끝에서 자름
    notices:list = []
    if len(dropped) > 0:
        notices.append(f'사용자 지침에서 비밀값처럼 보이는 {len(dropped)}줄을 뺐습니다 ({", ".join(str(number) for number in dropped)}번째 줄)')
    has_content = any(line.strip() != "" and not line.lstrip().startswith("#") for line in kept)
    if not has_content:
        return UserMemory(dropped_lines=dropped, notices=notices)
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    total_chars = len(body)
    if total_chars > max_chars:
        cut = body[:max_chars]
        line_end = cut.rfind("\n")
        body = (cut[:line_end] if line_end > 0 else cut).rstrip()          # 지침 한 줄이 반만 들어가 뜻이 바뀌지 않게
        notices.append(f'사용자 지침이 길어 앞 {len(body):,}자만 읽었습니다 (전체 {total_chars:,}자)')
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]
    return UserMemory(text=body, digest=digest, dropped_lines=dropped, notices=notices)


# 파일은 0600, 폴더는 0700 (윈도우는 홈 폴더의 권한에 맡김)
def tighten_memory(path:str):
    if os.name == "nt":
        return
    for target, mode in [(os.path.dirname(path), 0o700), (path, 0o600)]:
        if os.path.exists(target):
            os.chmod(target, mode)


# 없으면 견본 만들기 -out: created:bool
def create_template(path:str)->bool:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)       # 이미 있으면 덮어쓰지 않음
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as f:
        f.write(TEMPLATE)
    return True
