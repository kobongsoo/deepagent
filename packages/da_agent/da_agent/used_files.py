#----------------------------------------------------------------------
# 붙인 파일이 여럿일 때 만든 문서에 모두 들어갔는지 (DA-010 US7)
# - 로컬 모델은 주제가 다른 파일 둘을 붙이면 하나만 골라 쓰고, 빠뜨렸다고 말하지 않았다
# - 그래서 쓰기 전에 모두 쓰라고 알리고, 저장하기 전에 프로그램이 글자를 견주어 빠진 파일을 찾는다 (모델에 묻지 않음)
# - 글자를 견주는 것이라 내용이 '충분히' 들어갔는지는 모른다. 통째로 빠진 것만 찾는다
#
# 호출 예시
# missing = missing_files(scope=scope, text=args["content"])        # ['공문.pdf']
# lines = missing_file_lines(scope=scope, args=args)                # 승인 카드에 보일 줄
#----------------------------------------------------------------------
import re

from langchain_core.messages import HumanMessage, ToolMessage

from .evidence_mark import neutralize

__all__ = ["MANY_FILES_MAX_TOKENS", "has_many_files", "missing_file_lines", "missing_files", "with_files_notice"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MANY_FILES_MAX_TOKENS = 4000          # 파일이 여럿일 때 한 번에 쓰는 글의 상한 (보통 2,000) => 두 파일을 다 넣은 글이 2,000에서 끊겨 저장되지 않았음
SAME_CHARS = 6                        # 이만큼 이어진 글자가 같으면 그 파일에서 온 것으로 봄 (빈칸 · 기호는 빼고)
MIN_PLACES = 2                        # 그런 자리가 이보다 적으면 빠진 것으로 봄 => 우연히 한 번 같은 일이 있음
# 사용자가 골라 쓰라고 한 말 => 빠진 것이 잘못이 아님. '10만 원' · '다만' · '하지만' 은 아님
CHOOSING_WORDS = re.compile(r"(?<![\d다지백천])만(?=\s|으로|을|가지고|[,.]|$)|빼고|제외|말고|하나를|(?:첫|두|세)\s*번째")

FILES_NOTICE = ("(시스템 안내: 사용자가 파일 {count}개를 붙였다: {names}. 문서를 만들 때는 모든 파일의 내용을 넣는다. 파일끼리 주제가 달라도 하나를 고르지 말고, "
                "'## 항목' 을 파일마다 나누어 쓴다. 제목과 파일 이름은 모두를 아우르게 짓는다. 파일마다 중요한 내용만 추려 전체를 3,000자 안으로 쓴다. "
                "사용자가 일부만 쓰라고 했거나 템플릿의 칸에 맞지 않는 파일이면 쓰지 않되, 마지막 답에 어느 파일을 쓰지 않았는지 알린다.)")
REWRITE_NOTICE = ("(시스템 안내) 방금 저장하려던 글에는 붙인 파일 가운데 {names} 의 내용이 없어 저장하지 않았다. 앞에 쓴 내용은 그대로 두고 "
                  "{names} 의 내용을 다룬 항목을 더해 같은 도구를 지금 다시 호출하라. 전체는 3,000자 안으로 쓴다. 지어내지 말고 파일에 있는 내용만 쓴다.")


# 파일이 여럿이고, 사용자가 일부만 고르라고 하지 않았는지
def has_many_files(scope)->bool:
    return len(scope.attachments) > 1 and CHOOSING_WORDS.search(scope.question) is None


# 파일 이름들 → "'가.pdf' · '나.pdf'"
def file_names(names:list)->str:
    return " · ".join(f"'{name}'" for name in names)


#----------------------------------------------------------------------
# 모든 파일을 쓰라는 안내를 마지막 메시지 뒤에 붙임 (대화 기록에는 남지 않음)
# -in : messages = 모델에 보낼 메시지들 -out: messages:list
#----------------------------------------------------------------------
def with_files_notice(messages:list, scope)->list:
    if len(messages) == 0 or not isinstance(messages[-1], (HumanMessage, ToolMessage)) or not isinstance(messages[-1].content, str):
        return messages
    notice = FILES_NOTICE.format(count=len(scope.attachments), names=file_names([neutralize(attachment.name) for attachment in scope.attachments]))
    last = messages[-1].model_copy(update={"content": f'{messages[-1].content}\n\n{notice}'})
    return list(messages[:-1]) + [last]


# 견주기 좋게 글자와 숫자만 남김 '문서 보안, 400,000원' → '문서보안400000원'
def _letters(text:str)->str:
    return re.sub(r"[\W_]", "", text.lower())


# 이어진 SAME_CHARS 글자들 모두 '고객정보전송' → {'고객정보전송'}
def _parts(text:str)->set:
    return {text[index:index + SAME_CHARS] for index in range(len(text) - SAME_CHARS + 1)}


#----------------------------------------------------------------------
# 글에 내용이 없는 파일들
# => 그 파일에만 있는 글자가 글에 몇 군데 나오는지 셈. 다른 파일에도 있는 말(주민등록번호 · 신청서)과 파일 이름은 세지 않음
# -in : scope = 이 질문의 장부 (모델이 실제로 본 글 attached_hits 를 씀), text = 저장할 글
# -out: names:list = ['공문.pdf'] (판단할 수 없는 파일은 넣지 않음)
#----------------------------------------------------------------------
def missing_files(scope, text:str)->list[str]:
    if not has_many_files(scope):
        return []
    written = _letters(text)
    parts_by_file:dict = {}                     # 파일마다 글의 조각들
    for attachment in scope.attachments:
        seen = "\n".join(hit.text for hit in scope.attached_hits if hit.doc_id == attachment.file_id)
        parts_by_file[attachment.file_id] = _parts(_letters(seen))

    names:list = []
    for attachment in scope.attachments:
        # 1) 이 파일에만 있는 글자들
        own = parts_by_file[attachment.file_id] - _parts(_letters(attachment.name))
        for other_id, other_parts in parts_by_file.items():
            if other_id != attachment.file_id:
                own = own - other_parts
        # 녹음은 말을 글로 고쳐 쓰고, 너무 짧은 파일은 견줄 글자가 없음 => 빠졌다고 하지 않음
        is_recording = attachment.recording is not None or len(attachment.notes) > 0
        if is_recording or len(own) < SAME_CHARS * MIN_PLACES:
            continue

        # 2) 글에 나오는 자리를 셈 (이어진 곳은 한 자리로)
        places = 0
        index = 0
        while index <= len(written) - SAME_CHARS:
            if written[index:index + SAME_CHARS] in own:
                places += 1
                index += SAME_CHARS
            else:
                index += 1
        if places < MIN_PLACES:
            names.append(attachment.name)
    return names


#----------------------------------------------------------------------
# 승인 카드에 보일 줄 => 모델이 아니라 프로그램이 적음
# -in : args = 저장 도구의 인자 -out: lines:list (빠진 파일이 없으면 [])
#----------------------------------------------------------------------
def missing_file_lines(scope, args:dict)->list[str]:
    content = args.get("content")
    if not isinstance(content, str):
        return []
    return [f"[주의] 붙인 파일 '{name}' 의 내용이 이 글에 없는 것 같습니다. 필요하면 거절하고 다시 부탁해 주세요." for name in missing_files(scope=scope, text=content)]
