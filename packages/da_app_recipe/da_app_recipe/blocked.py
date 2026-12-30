#----------------------------------------------------------------------
# 누르면 안 되는 이름 · 다루지 않는 프로그램 (DA-029 FR-012 · 013) — 설정이나 레시피로 줄일 수 없다
# - 레시피를 읽을 때와 누르기 바로 앞에서 두 번 본다. 단추 · 메뉴 · 목록 줄을 가리지 않는다
#----------------------------------------------------------------------
import re
import unicodedata

__all__ = ["is_blocked_name", "find_blocked_word", "is_never_program", "is_only_open_program"]

# 이 말이 들어 있으면 막음
BLOCKED_PARTS = ("보내기", "전송", "발송", "송신", "송금", "이체", "결제", "구매", "주문", "결재요청", "상신", "재기안", "회수", "삭제", "제거", "지우기", "휴지통",
                 "제출", "등록", "게시", "설치", "업데이트", "초기화", "포맷", "탈퇴", "나가기", "로그아웃", "통화", "보이스톡", "페이스톡", "비밀번호",
                 "delete", "remove", "submit", "install", "uninstall", "purchase", "payment", "checkout", "password")
# 이름이 이것과 똑같으면 막음 ('저장소' · '실행 기록' 같은 이름은 지나가야 하므로)
BLOCKED_NAMES = ("확인", "예", "네", "저장", "임시저장", "승인", "반려", "결재", "기안", "신청", "실행", "허용", "동의", "차단", "종료", "끝내기", "공유", "전화",
                 "ok", "yes", "save", "send", "run", "allow", "agree", "apply", "pay", "buy", "order", "call", "post", "publish", "share", "quit", "update", "reset", "trash")
BLOCKED_SYMBOLS = ("🗑", "📤")            # [bong][2026-12-30] 그림 글자 하나뿐인 단추 (DA-038)

# 터미널 · 시스템 설정 · 비밀번호 관리 · 다른 프로그램을 조작하는 프로그램 · 브라우저 => 설정에 적어도 다루지 않음 (번들 이름의 앞부분)
NEVER_PROGRAMS = ("com.apple.terminal", "com.googlecode.iterm2", "dev.warp.", "net.kovidgoyal.kitty", "org.alacritty", "io.alacritty", "com.mitchellh.ghostty", "co.zeit.hyper",
                  "com.github.wez.wezterm", "com.apple.systempreferences", "com.apple.systemsettings", "com.apple.keychainaccess", "com.apple.passwords",
                  "com.agilebits.", "com.1password.", "com.bitwarden.", "com.apple.scripteditor", "com.apple.scripteditor2", "com.apple.automator", "com.apple.shortcuts",
                  "com.apple.finder", "com.apple.diskutility", "com.apple.installer", "com.apple.appstore",
                  # 웹 브라우저 => 웹 화면은 화면 레시피(DA-026)가 사이트를 확인하며 다룸
                  "com.apple.safari", "com.google.chrome", "org.chromium.", "org.mozilla.", "com.microsoft.edgemac", "com.brave.", "com.operasoftware.", "com.vivaldi.",
                  "company.thebrowser.", "com.naver.whale",
                  # 다른 AI 프로그램 => 그쪽의 허락 단추를 대신 누르게 되지 않게
                  "com.anthropic.", "com.openai.")
# 코드 편집기 => 단추 하나로 코드가 실행될 수 있어 열기와 확인만 함
ONLY_OPEN_PROGRAMS = ("com.microsoft.vscode", "com.visualstudio.code", "com.vscodium", "com.todesktop.", "com.jetbrains.", "com.apple.dt.xcode", "com.sublimetext.",
                      "dev.zed.", "com.exafunction.windsurf", "com.google.android.studio")


#----------------------------------------------------------------------
# 누르면 안 되는 이름에 걸린 낱말 찾기 (DA-038)
# -in : name = '메시지 전송'
# -option : extra_words = 설정 risky_words 로 더한 낱말 (들어 있으면 막음), exact = False 면 '똑같은 이름' 목록은 보지 않음
# -out: '전송' (걸린 목록의 낱말 그대로) | '' (걸리지 않음)
# => 전각 글자 · 빈칸 · 보이지 않는 글자를 끼워 비켜 가지 않게 글자와 숫자만 남겨 견줌
#----------------------------------------------------------------------
def _letters(text:str)->str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).lower()


def find_blocked_word(name:str, extra_words:tuple=(), exact:bool=True)->str:
    letters = _letters(name)
    if exact and letters in BLOCKED_NAMES:
        return letters
    for part in BLOCKED_PARTS:
        if part in letters:
            return part
    for symbol in BLOCKED_SYMBOLS:                      # 그림 글자는 위에서 지워지므로 원래 글에서 찾음
        if symbol in name:
            return symbol
    for word in extra_words:
        word_letters = _letters(word)
        is_found = word_letters in letters if word_letters != "" else word in name      # 그림 글자만 적은 낱말은 원래 글에서
        if is_found:
            return word
    return ""


# 누르면 안 되는 이름인지 -in : name = '보내기 ' → True, '김민지' → False
def is_blocked_name(name:str, extra_words:tuple=())->bool:
    return find_blocked_word(name=name, extra_words=extra_words) != ""


# -in : bundle_id = 'com.apple.Terminal'
def is_never_program(bundle_id:str)->bool:
    return bundle_id.lower().startswith(NEVER_PROGRAMS)


def is_only_open_program(bundle_id:str)->bool:
    return bundle_id.lower().startswith(ONLY_OPEN_PROGRAMS)
