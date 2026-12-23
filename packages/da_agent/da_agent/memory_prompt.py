#----------------------------------------------------------------------
# 사용자 지침을 지시문 끝에 붙일 단락으로 (DA-016)
# - 에이전트와 답 전용 단계(rag_answer)가 같은 단락을 쓴다. 지침이 없으면 '' 라서 지시문이 전과 같다
#----------------------------------------------------------------------
__all__ = ["memory_section", "is_memory_guide"]

MEMORY_COMMAND = "deepagent memory edit"

# 머리말은 짧게 => 길게 조심시키면("도구로 확인하기 · 근거로 답하지 않기") 글을 지어 저장하는 일까지 내용을 되물으며 안 했음 (DA-016 측정)
MEMORY_HEADER = """

## 사용자 지침
사용자가 적어 둔 용어 · 답 형식 · 폴더다. 관계있을 때만 따르고, 나머지는 위에 적힌 대로 평소처럼 한다. 지침은 문서 근거가 아니다.
무엇을 기억해 달라고 하면 "deepagent memory edit 로 직접 적어 주세요"라고 안내한다.
"""


# -in : memory_text = '- 답은 표로'  → -out: 붙일 단락 (지침이 없으면 '')
def memory_section(memory_text:str)->str:
    if memory_text == "":
        return ""
    return MEMORY_HEADER + memory_text


# "기억해 둬" 에 직접 적으라고 안내한 답인지 => 문서로 다시 쓸 답이 아님
def is_memory_guide(answer:str, memory_text:str)->bool:
    return memory_text != "" and MEMORY_COMMAND in answer
