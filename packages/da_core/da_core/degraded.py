#----------------------------------------------------------------------
# 빠진 기능 이름 → 사용자에게 보일 글 (터미널 · 웹 채팅 · 웹 찾기가 함께 씀)
#
# 호출 예시
# degraded_text('embed')            # '검색 서버(임베딩)를 쓸 수 없어 …'
# is_degraded_line('[주의] 검색 서버(임베딩)를 …')     # True => 웹 화면은 접힌 목록이 아니라 바로 보임
#----------------------------------------------------------------------
__all__ = ["DEGRADED_TEXTS", "degraded_line", "degraded_text", "is_degraded_line"]

LINE_START = "[주의] "
DEGRADED_TEXTS = {"embed": "검색 서버(임베딩)를 쓸 수 없어 낱말이 같은 것만 찾았습니다. 사내망 연결을 확인하세요",
                  "rerank": "검색 서버(순서 매기기)를 쓸 수 없어 순서가 덜 정확합니다. 사내망 연결을 확인하세요",
                  "stale_vectors": "다시 색인해야 하는 문서가 있어 빠졌을 수 있습니다",
                  "media": "생김새로 찾기는 지금 안 됩니다 (매체 임베딩 서버를 쓸 수 없음)",
                  "transcribe": "받아쓰기 서버를 쓸 수 없어 말한 내용으로는 견주지 못했습니다",
                  "stale_media": "다시 색인해야 하는 그림 · 동영상이 있어 빠졌을 수 있습니다"}


# -in : name = 'embed' | '관련 판정' (표에 없으면 이름으로 만든 글)
def degraded_text(name:str)->str:
    return DEGRADED_TEXTS.get(name, f'지금 쓸 수 없는 기능: {name}')


def degraded_line(name:str)->str:
    return LINE_START + degraded_text(name)


def is_degraded_line(text:str)->bool:
    stripped = text.strip()
    return stripped.startswith(LINE_START) and stripped.removeprefix(LINE_START) in DEGRADED_TEXTS.values()
