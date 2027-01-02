#----------------------------------------------------------------------
# 음성 도구에 줄 기능 묶기 (DA-049 FR-001 · FR-002 · FR-005)
# - 저장 규칙(이름 검사 · 정한 폴더 바로 아래에만 · 덮어쓰지 않음)은 문서 만들기와 똑같다
# - 자료 번호로 글 전체를 가져온다 => 모델이 긴 글을 옮겨 적다 끊기거나 바꾸지 않게. 회사 문서는 검색과 같은 권한으로만 열림
#----------------------------------------------------------------------
from da_core import ConfigError, current_scope
from da_tool_document.write_file import clean_file_name, resolve_output_dir, save_new_file

__all__ = ["AppAudioDesk"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
AUDIO_EXTENSIONS = [".m4a"]
PART_CHARS = 8000                       # 회사 문서를 한 번에 가져오는 글자 수
MAX_PARTS = 50                          # 이보다 길면 그만 => 도구가 너무 길다고 알림


class AppAudioDesk:

    # -in : doc_search = 회사 문서 검색 포트 (None 이면 붙인 파일만)
    def __init__(self, doc_search=None):
        self.doc_search = doc_search

    # -in : name = '안전점검_AI음성.m4a' -out: (name:str, error:str = '' 또는 거절하는 까닭)
    def clean_name(self, name:str)->tuple[str, str]:
        return clean_file_name(file_name=name, extensions=AUDIO_EXTENSIONS)

    # -in : output_dir = '~/Documents/deepagent/음성' -out: 실제 경로 (너무 넓거나 잘못된 값이면 ConfigError)
    def folder(self, output_dir)->str:
        try:
            return resolve_output_dir(output_dir)
        except ConfigError as e:
            raise ConfigError(str(e).replace("[tools.create]", "[tools.audio]")) from None

    # 새 파일로 저장 -out: path:str (같은 이름이 있으면 FileExistsError)
    def save(self, folder:str, name:str, data:bytes)->str:
        return save_new_file(output_dir=folder, name=name, data=data)

    #------------------------------------------------------------------
    # 자료 번호 → 글 전체
    # -in : source = 'f_…' (붙인 파일) | 'd_…' (회사 문서), groups = 볼 수 있는 그룹
    # -out: (title:str, text:str, error:str = '' 또는 모델에 알릴 까닭)
    #------------------------------------------------------------------
    async def read_source(self, source:str, groups:list[str])->tuple[str, str, str]:
        # 1) 이 질문에 붙인 파일
        for attachment in current_scope().attachments:
            if attachment.file_id == source:
                return attachment.name, attachment.whole_text(), ""
        if source.startswith("f_"):
            return "", "", "이 질문에 붙인 파일이 아닙니다. 파일을 다시 붙여 달라고 사용자에게 알리세요."
        # 2) 회사 문서 => 나눠서 끝까지
        if self.doc_search is None or not source.startswith("d_"):
            return "", "", "source 에는 f_ 나 d_ 로 시작하는 자료 번호를 넣어야 합니다."
        parts:list = []
        offset, title = 0, ""
        for _ in range(MAX_PARTS):
            document = await self.doc_search.get_document(doc_id=source, groups=groups, offset=offset, max_chars=PART_CHARS)
            if document.state != "ok":
                return "", "", str(document.error)
            title = document.title
            parts.append(document.text)
            if document.next_offset is None:
                break
            offset = document.next_offset
        return title, "".join(parts), ""
