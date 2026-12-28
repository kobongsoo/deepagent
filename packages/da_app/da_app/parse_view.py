#----------------------------------------------------------------------
# 파싱 결과를 '보기 모양'(ParseView)으로 바꾸기 (DA-032) — deepagent parse 와 웹 [파싱 보기]가 함께 씀
# - 파서가 문서를 어떻게 읽고 어디서 잘랐는지 보여 주기만 한다. 색인 · 모델 서버를 부르지 않는다
# - 파서가 주지 않는 값(표 칸 위치 · 글자 인식 점수)은 짐작하지 않는다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# parser = make_doc_parser(config)
# parsed = await parser.parse('/문서/규정집.hwp')
# view = make_view(parsed=parsed, parser_version=parser.version(), chunk_fingerprint=parser.fingerprint())
# print("\n".join(format_view(view=view, file_name='규정집.hwp')))
#--------------------------------------------------------------------------------
import hashlib
import json
import os

from da_adapters import StructDocParser
from da_core import ParsedDoc, nfc, remove_hidden_characters

from .config import store_backend

__all__ = ["make_doc_parser", "has_table_line", "index_hash_now", "make_view", "cut_view", "format_view"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
UNI_ANALYZER_VERSION = "bigram1"        # UNI-INDEX rust/src/analyzer.rs 의 VERSION (색인 지문에 들어감)


# 색인과 같은 설정으로 파서 만들기 (App 을 만들지 않으므로 서버 · DB 가 없어도 됨)
def make_doc_parser(config:dict)->StructDocParser:
    parser = config["parser"]
    return StructDocParser(lib_path=parser["lib_path"], min_version=parser["min_version"], chunk_options=parser.get("chunk", {}))


#----------------------------------------------------------------------
# 표가 들었는지 => 파서가 표 표시를 주지 않아 Markdown 표 줄('| … |')이 있는지로 봄
# -in : text = '[여비 > 별표1]\n| 지역 | 금액 |\n|---|---|'
#----------------------------------------------------------------------
def has_table_line(text:str)->bool:
    for line in text.split("\n"):
        stripped = line.strip()
        is_table_line = len(stripped) > 2 and stripped.startswith("|") and stripped.endswith("|")
        if is_table_line:
            return True
    return False


#----------------------------------------------------------------------
# 지금 설정으로 색인하면 문서에 붙을 '색인 방법 지문'
# => 색인할 때 적힌 값과 다르면, 지금 다시 읽은 결과가 검색이 쓰는 청크와 다를 수 있다
# => 저장 방식마다 만드는 식이 달라 둘 다 적어 둠 (da_index 의 _index_hash · UNI-INDEX 의 index_hash). 시험이 실제 색인과 견줌
# -in : groups = 그 문서를 색인할 때 붙인 그룹들 (MongoDB 방식에서만 지문에 들어감)
#----------------------------------------------------------------------
def index_hash_now(parser, config:dict, groups:list[str])->str:
    embed = config["embed"]
    if store_backend(config) == "uni":
        options = dict(config["parser"].get("chunk", {}))
        options["tokenizer"] = os.path.basename(str(options.get("tokenizer", "")))      # 컴퓨터마다 경로가 달라 파일 이름만
        options_text = json.dumps(options, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        parts = [parser.version() + options_text, embed["model"], str(embed["dim"]), UNI_ANALYZER_VERSION]
    else:
        parts = [parser.fingerprint(), embed["model"], str(embed["dim"]), ",".join(sorted(groups))]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


#----------------------------------------------------------------------
# 파싱 결과 → 보기 모양
# -option : hash_now · hash_then = 색인 방법 지문 (지금 · 색인 당시). 둘 가운데 하나라도 모르면 견주지 않음
# -out: {'title', 'format', 'parser_version', 'chunk_fingerprint', 'index_hash_now', 'index_hash_then', 'same_as_index': True|False|None,
#        'warnings': [...], 'chunk_count', 'chunks': [{'no', 'path', 'page_from', 'page_to', 'tokens', 'has_table', 'text'}]}
#----------------------------------------------------------------------
def make_view(parsed:ParsedDoc, parser_version:str, chunk_fingerprint:str, hash_now:str | None=None, hash_then:str | None=None)->dict:
    same_as_index = None                                    # None = 비교할 수 없음
    if hash_now and hash_then:
        same_as_index = hash_now == hash_then
    chunks:list = []
    for chunk in parsed.chunks:
        chunks.append({"no": chunk.no, "path": [nfc(name) for name in chunk.path], "page_from": chunk.page_from, "page_to": chunk.page_to,
                       "tokens": chunk.tokens, "has_table": has_table_line(chunk.text), "text": chunk.text})
    return {"title": nfc(parsed.title), "format": parsed.format, "parser_version": parser_version, "chunk_fingerprint": chunk_fingerprint,
            "index_hash_now": hash_now, "index_hash_then": hash_then, "same_as_index": same_as_index,
            "warnings": list(parsed.warnings), "chunk_count": len(chunks), "chunks": chunks}


# 청크 일부만 담은 보기 -in : offset = 50, limit = 50 (0 이면 끝까지)
def cut_view(view:dict, offset:int, limit:int)->dict:
    end = len(view["chunks"]) if limit == 0 else offset + limit
    return {**view, "chunks": view["chunks"][offset:end]}


# 쪽 글 -out: '3쪽' | '3~4쪽' | '' (PDF 가 아니면 파서가 쪽을 주지 않음)
def _page_text(chunk:dict)->str:
    if chunk["page_from"] is None:
        return ""
    if chunk["page_to"] is None or chunk["page_to"] == chunk["page_from"]:
        return f'{chunk["page_from"]}쪽'
    return f'{chunk["page_from"]}~{chunk["page_to"]}쪽'


#----------------------------------------------------------------------
# 사람이 읽는 출력 => 문서 글에 숨은 제어 문자가 터미널을 바꾸지 못하게 줄마다 지움
# -in : view = make_view 결과 (cut_view 로 줄인 것도 됨), file_name = '규정집.hwp'
# -out: lines:list
#----------------------------------------------------------------------
def format_view(view:dict, file_name:str)->list[str]:
    # 1) 문서 머리
    version = view["parser_version"].split(" ")[0]          # '0.7.0 blocks=11 …' → '0.7.0'
    head = f'{file_name} · {view["format"]} · 청크 {view["chunk_count"]}개 · 경고 {len(view["warnings"])} (파서 {version}, 청킹 지문 {view["chunk_fingerprint"]})'
    lines = [remove_hidden_characters(head)]
    for warning in view["warnings"]:
        lines.append(remove_hidden_characters(f'  ! {warning}'))
    has_pages = any(chunk["page_from"] is not None for chunk in view["chunks"])
    if not has_pages:
        lines.append("  쪽 정보 없음")

    # 2) 청크마다
    for chunk in view["chunks"]:
        parts = [f'청크 {chunk["no"]}']
        if len(chunk["path"]) > 0:
            parts.append(" > ".join(chunk["path"]))
        if _page_text(chunk) != "":
            parts.append(_page_text(chunk))
        parts.append(f'{chunk["tokens"]}토큰')
        if chunk["has_table"]:
            parts.append("표")
        lines.append("")
        lines.append(remove_hidden_characters(f'── {" · ".join(parts)} ──'.replace("\n", " ")))
        for text_line in chunk["text"].split("\n"):
            lines.append(remove_hidden_characters(text_line))

    # 3) 덜 보인 것
    if len(view["chunks"]) < view["chunk_count"]:
        lines.append(f'\n(청크 {view["chunk_count"]}개 가운데 {len(view["chunks"])}개만 보임. --limit 0 이면 모두)')
    return lines
