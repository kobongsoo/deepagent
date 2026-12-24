#----------------------------------------------------------------------
# 문서 파서 연결 — DocParser 포트 구현
# - 설치 : uv pip install --python .venv/bin/python -e ../Struct-DocParse-OCR-rust/bindings/python
# - 파서를 켜고 · 판을 확인하고 · 시간이 넘으면 멈추는 일은 파서 프로젝트의 struct_docparse_safe 가 한다
#   => 여기서는 결과를 deepagent 의 자료형으로, 오류를 PortError 로 바꾸고, 색인용 지문만 만든다
# [bong][2026-12-19] 파서를 직접 다루던 코드를 파서 프로젝트로 옮김 (DA-007)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# parser = StructDocParser(lib_path='…/libstruct_docparse.dylib', min_version='0.7.0',
#                          chunk_options={'tokenizer': '…/tokenizer.json', 'tokens': 256})
# parsed = await parser.parse('/docs/출장안내.hwp')
#--------------------------------------------------------------------------------
import hashlib
import json
import os

from struct_docparse_safe import CODE_PACKAGE, DocParseError, SafeDocParser

from da_core import FileText, ParsedChunk, ParsedDoc, PortError, nfc

__all__ = ["StructDocParser"]


# 파서 패키지의 오류 → 포트의 오류
def _port_error(error:DocParseError)->PortError:
    if error.code == CODE_PACKAGE:              # 파일 없음 · 판이 낮음 · 시간 상한처럼 파서를 부르는 쪽의 오류
        return PortError("parser", error.msg)
    return PortError("parser", f'파싱 실패(코드 {error.code}): {error}')


class StructDocParser:

    #------------------------------------------------------------------
    # 클래스 초기화 => DLL 은 처음 쓸 때 연다 (질문만 할 때는 필요 없으므로)
    # -in : lib_path = DLL 경로 (macOS .dylib · Linux .so · Windows .dll)
    # -in : min_version = '0.7.0' 이보다 낮으면 거부
    # -in : chunk_options = [parser.chunk] 절 그대로 (tokenizer 는 절대경로)
    # -option : worker_command = 글 뽑기 프로세스를 띄우는 명령 (default=None → 지금 파이썬으로)
    #------------------------------------------------------------------
    def __init__(self, lib_path:str, min_version:str, chunk_options:dict, worker_command:list[str] | None=None):
        self.chunk_options = dict(chunk_options)
        self.parser = SafeDocParser(lib_path=lib_path, min_version=min_version, options={"chunk": self.chunk_options},
                                    worker_command=worker_command)

    # 파서 판 ('0.7.0 blocks=11 …')
    def version(self)->str:
        try:
            return self.parser.version()
        except DocParseError as e:
            raise _port_error(e) from e

    #------------------------------------------------------------------
    # 파싱 결과를 바꾸는 값들의 지문 => 파서 판이나 청킹 옵션이 바뀌면 달라진다
    # => 토크나이저는 컴퓨터마다 경로가 다르므로 파일 이름만 넣는다
    # => 만드는 법을 바꾸면 색인한 문서가 모두 다시 색인되므로 고치지 않는다
    #------------------------------------------------------------------
    def fingerprint(self)->str:
        options = dict(self.chunk_options)
        options["tokenizer"] = os.path.basename(str(options.get("tokenizer", "")))
        text = self.version() + json.dumps(options, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    #------------------------------------------------------------------
    # 문서 하나 파싱 + 청킹
    # -in : path = '/docs/출장안내.hwp'
    # -out: ParsedDoc (실패하면 PortError('parser', 이유))
    #------------------------------------------------------------------
    async def parse(self, path:str)->ParsedDoc:
        assert path, f'path is empty'
        # [bong][2026-12-24] 맥의 폴더 훑기는 한글 이름을 자모로 풀어(NFD) 준다 => 합치지(NFC) 않으면 청크마다 붙는
        # [문서 > 절] 줄이 토큰을 더 써서 잘게 잘리고 검색도 나빠진다. 파일을 여는 경로는 받은 그대로 쓴다
        file_name = os.path.basename(path)
        title = nfc(os.path.splitext(file_name)[0])             # 제목 = 확장자 뺀 파일 이름
        try:
            result = await self.parser.parse(path, title=title)
        except DocParseError as e:
            raise _port_error(e) from e

        # 파서 결과 dict → 계약 모양
        chunks:list = []
        for row in result.get("chunks") or []:
            chunk = ParsedChunk(no=row["no"], section_id=row.get("section_id"), path=row.get("path") or [],
                                page_from=row.get("page_from"), page_to=row.get("page_to"),
                                tokens=row.get("tokens") or 0, text=row["text"], body_hash=row.get("body_hash") or "")
            chunks.append(chunk)
        warnings = [str(warning) for warning in result.get("warnings") or []]      # 경고를 글자로
        return ParsedDoc(title=title, format=str(result.get("format") or ""), markdown=result.get("markdown") or "",
                         chunks=chunks, warnings=warnings)

    #------------------------------------------------------------------
    # [bong][2026-12-19] 글만 뽑기 (DA-004) => 위 parse 와 차이점은 청크를 만들지 않고, 시간이 넘으면 정말로 멈추는 것
    # -in : path = 실제 파일 경로, timeout_sec = 60, max_ocr_pages = 10 (스캔 쪽을 글자 인식할 최대 수)
    # -out: FileText (실패 · 시간 초과면 PortError('parser', 이유))
    #------------------------------------------------------------------
    async def read_text(self, path:str, timeout_sec:float, max_ocr_pages:int)->FileText:
        try:
            result = await self.parser.read_text(path, timeout_sec=timeout_sec, max_ocr_pages=max_ocr_pages)
        except DocParseError as e:
            raise _port_error(e) from e
        return FileText(text=result["text"], warnings=result["warnings"])

    # 파서 닫기 (파싱 중이면 끝날 때까지 기다림)
    def close(self):
        self.parser.close()
