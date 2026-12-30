#----------------------------------------------------------------------
# 도구 호출 훅 예시 (DA-037) — 주민등록번호 모양이 있으면 거부, '대외비' 가 있으면 사람에게 물어봄, 나머지는 허용
# - 설치 : 없음 (파이썬 표준 라이브러리만)
# - 걸기 : config.toml 의 [hooks] 설명을 본다. 값을 보려면 send_args 에 그 인자를 적어야 한다
# - 손으로 돌려 보기 :
#   echo '{"tool": "create_document", "args": {"content": "번호 900101-1234567"}}' | python3 config/hooks/example_dlp_check.py
# - 회사 검사 서버에 물어보게 하려면 check() 안만 바꾸면 된다
#----------------------------------------------------------------------
import json
import re
import sys

RESIDENT_NUMBER = re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8]\d{6}(?!\d)")      # 900101-1234567


# 글 하나 검사 -out: (판정, 까닭)
def check(text:str)->tuple[str, str]:
    if RESIDENT_NUMBER.search(text) is not None:
        return "deny", "주민번호 포함"                  # 찾은 번호는 적지 않는다 (까닭은 화면에 보인다)
    if "대외비" in text:
        return "ask", "대외비 낱말이 있음 — 확인 필요"
    return "allow", ""


def main():
    request = json.loads(sys.stdin.read())
    text = "\n".join(str(value) for value in request.get("args", {}).values())
    decision, reason = check(text)
    if decision == "allow" and len(request.get("truncated", [])) > 0:
        decision, reason = "ask", "글이 길어 끝까지 검사하지 못함"
    print(json.dumps({"decision": decision, "reason": reason}, ensure_ascii=False))


if __name__ == "__main__":
    main()
