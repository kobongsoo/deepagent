#----------------------------------------------------------------------
# 시험용 가짜 부품 — 서버 없이 블록과 에이전트를 시험한다
#----------------------------------------------------------------------
import os
import re
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from da_core import BlockInfo, FileText, ParsedChunk, ParsedDoc, PortError, SearchHit, ToolBlock, ToolSpec


# 파일 글을 빈 줄로 나눠 청크로 만드는 파서 ('깨짐' 이 들어 있으면 실패)
class FakeParser:
    options = "v1"

    def __init__(self):
        self.read_paths:list = []           # 글 뽑기가 불린 경로
        self.warnings:list = []

    # [bong][2026-12-19] 글만 뽑기 (DA-004)
    async def read_text(self, path, timeout_sec, max_ocr_pages):
        self.read_paths.append(path)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if "깨짐" in text:
            raise PortError("parser", "깨진 파일")
        return FileText(text=text, warnings=self.warnings)

    def fingerprint(self):
        return self.options

    async def parse(self, path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if "깨짐" in text:
            raise PortError("parser", "깨진 파일")
        chunks = []
        for no, piece in enumerate(part for part in text.split("\n\n") if part.strip()):
            chunks.append(ParsedChunk(no=no, section_id=no, text=piece, body_hash=piece))
        title = os.path.splitext(os.path.basename(path))[0]
        return ParsedDoc(title=title, markdown=text, chunks=chunks)


class FakeEmbedder:
    model_name = "fake"
    dim = 2

    def __init__(self):
        self.is_down = False

    async def embed(self, texts):
        if self.is_down:
            raise PortError("embed", "꺼짐")
        return [[float(len(text)), 1.0] for text in texts]


# 질의 낱말이 글에 들어 있으면 높은 점수
class FakeReranker:
    def __init__(self):
        self.is_down = False

    async def rerank(self, query, texts):
        if self.is_down:
            raise PortError("rerank", "꺼짐")
        return [float(sum(word in text for word in query.split())) for text in texts]


# 메모리 저장소
class FakeStore:
    def __init__(self, allow_field="acl_groups"):
        self.allow_field = allow_field
        self.documents:dict = {}
        self.chunks:dict = {}
        self.texts:dict = {}
        self.folders:dict = {}              # [bong][2026-12-19] 색인하겠다고 고른 폴더 (문서중앙화)
        self.lock_owner:str = ""
        self.is_down = False
        self.fields:list = []               # [bong][2026-12-29] 저장한 추출 값 (DA-035)
        self.included_seen:list = []        # 검색을 좁힌 문서들

    async def ensure_schema(self, dim):
        if self.is_down:
            raise PortError("mongo", "꺼짐")

    async def acquire_lock(self, owner, lease_sec):
        if self.lock_owner not in ["", owner]:
            return False
        self.lock_owner = owner
        return True

    async def release_lock(self, owner):
        if self.lock_owner == owner:
            self.lock_owner = ""

    async def list_documents(self):
        return {doc_id: dict(document) for doc_id, document in self.documents.items()}

    async def replace_document(self, document, chunks, markdown):
        self.documents[document["_id"]] = document
        self.chunks[document["_id"]] = chunks
        self.texts[document["_id"]] = markdown

    async def mark_failed(self, document):
        self.documents.setdefault(document["_id"], {}).update(document)

    async def remove_document(self, doc_id):
        for table in [self.documents, self.chunks, self.texts]:
            table.pop(doc_id, None)
        await self.remove_fields(doc_id)

    #==============================================================
    # [bong][2026-12-29] FieldIndex 포트 (DA-035)
    #==============================================================
    async def save_fields(self, records):
        if self.is_down:
            raise PortError("mongo", "꺼짐")
        pairs = {(record.doc_id, record.field) for record in records}
        self.fields = [old for old in self.fields if (old.doc_id, old.field) not in pairs] + list(records)

    async def find_fields(self, fields=None, doc_ids=None):
        if self.is_down:
            raise PortError("mongo", "꺼짐")
        return [row for row in self.fields if (fields is None or row.field in fields) and (doc_ids is None or row.doc_id in doc_ids)]

    async def field_documents(self, doc_ids):
        return {doc_id: self.documents[doc_id] for doc_id in doc_ids if doc_id in self.documents}

    async def remove_fields(self, doc_id):
        self.fields = [row for row in self.fields if row.doc_id != doc_id]

    async def wait_searchable(self, **kwargs):
        return True

    async def has_chunks(self):
        if self.is_down:
            raise PortError("mongo", "꺼짐")
        return len(self.chunks) > 0

    def _hits(self, allowed):
        hits = []
        for rows in self.chunks.values():
            for row in rows:
                values = row[self.allow_field]
                if set([values] if isinstance(values, str) else values) & set(allowed):
                    hits.append(SearchHit(chunk_id=row["_id"], doc_id=row["doc_id"], title=row["doc_title"],
                                          text=row["text"], section_id=row["section_id"], body_hash=row["body_hash"],
                                          folder_key=row.get("folder_key", ""), file_id=row.get("file_id", "")))
        return hits

    # [bong][2026-12-29] included = 이 문서들 안에서만 (DA-035)
    async def vector_search(self, vector, allowed, limit, excluded=(), included=None):
        self.included_seen.append(included)
        return [hit for hit in self._hits(allowed) if hit.doc_id not in excluded and (included is None or hit.doc_id in included)][:limit]

    async def allowed_values(self):
        if self.is_down:
            raise PortError("mongo", "꺼짐")
        return sorted(set(row[self.allow_field] for rows in self.chunks.values() for row in rows))

    async def text_search(self, query, allowed, limit, excluded=(), included=None):
        self.included_seen.append(included)
        return [hit for hit in self._hits(allowed) if (included is None or hit.doc_id in included) and hit.doc_id not in excluded and any(word in hit.text for word in query.split())][:limit]

    async def get_document(self, doc_id):
        return self.documents.get(doc_id)

    async def get_markdown(self, doc_id):
        return self.texts.get(doc_id, "")

    async def get_chunks(self, doc_id, section_id=None, page=None):
        value = self.documents[doc_id][self.allow_field]
        return [hit for hit in self._hits([value] if isinstance(value, str) else value) if hit.doc_id == doc_id and section_id in [None, hit.section_id]]


    async def list_folders(self):
        if self.is_down:
            raise PortError("mongo", "꺼짐")
        return {key: {"_id": key, **row} for key, row in self.folders.items()}

    async def save_folder(self, folder_key, fields):
        self.folders.setdefault(folder_key, {}).update(fields)

    async def remove_folder(self, folder_key):
        self.folders.pop(folder_key, None)

    async def update_location(self, doc_id, fields):
        self.documents[doc_id].update(fields)
        if "folder_key" in fields:
            for row in self.chunks.get(doc_id, []):
                row["folder_key"] = fields["folder_key"]


#----------------------------------------------------------------------
# [bong][2026-12-25] 대본의 '[E1]' 을 모델에 간 글에 적힌 진짜 표지 '[E1-7f3a]' 로 (DA-020)
# => 표지가 질문마다 달라 대본에 미리 적을 수 없음. 진짜 모델처럼 근거 머리를 보고 옮긴다
# => 줄여 쓴 표지를 그대로 내야 하는 시험은 '[E1 ]' 처럼 빈칸을 넣어 적음
#----------------------------------------------------------------------
def with_marks(message, messages):
    text = message.content
    nonces = re.findall(r"^\[E1-([0-9a-f]+)\]", str(messages[-1].content), flags=re.MULTILINE)
    if not isinstance(text, str) or len(nonces) == 0:
        return message
    marked = re.sub(r"\bE(\d+)(?=[,\])])", rf"E\1-{nonces[0]}", text)
    return message.model_copy(update={"content": marked})


# 정해 둔 응답을 차례로 내는 모델 (받은 도구 이름과 메시지를 seen 에 적음)
class ScriptedModel(ChatOpenAI):
    script:list = []
    seen:list = []

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs:Any):
        tool_names = [item["function"]["name"] for item in kwargs.get("tools") or []]
        self.seen.append({"tools": tool_names, "messages": messages})
        message = self.script.pop(0) if self.script else AIMessage(content="끝")
        if callable(message):
            message = message(messages)
        message = with_marks(message=message, messages=messages)
        # [bong][2026-12-22] 끊으라고 하면 진짜 모델처럼 앞부분만 줌 (DA-001 T020j)
        cut_chars = kwargs.get("cut_text_chars", 0)
        if cut_chars > 0 and len(message.tool_calls) == 0 and len(message.content) > cut_chars:
            message = AIMessage(content=message.content[:cut_chars], response_metadata={"finish_reason": "draft_cut"})
        return ChatResult(generations=[ChatGeneration(message=message)])


def scripted(*script):
    return ScriptedModel(base_url="http://fake/v1", model="fake-model", api_key="x", use_responses_api=False,
                         script=list(script), seen=[])


_call_number = [0]


# 도구를 부르는 모델 응답 (id 는 늘 다르게)
def call(name, **args):
    _call_number[0] += 1
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f'call_{_call_number[0]}'}])


# 새 블록을 설정만으로 더할 수 있는지 보는 시험용 블록
class EchoToolBlock(ToolBlock):
    def info(self):
        return BlockInfo(name="echo", tools=[ToolSpec(name="echo")])

    def build_tools(self, context):
        @tool
        async def echo(text:str)->str:
            """받은 글을 그대로 돌려준다."""
            return f'메아리:{text}'
        return [echo]


# 규격에 쓰기라고 알린 도구 (기본 승인 규칙 시험용)
class WriteToolBlock(ToolBlock):
    written:list = []

    def info(self):
        return BlockInfo(name="write", tools=[ToolSpec(name="save_note", side_effect="write")])

    def build_tools(self, context):
        written = self.written

        @tool
        async def save_note(text:str)->str:
            """메모를 저장한다."""
            written.append(text)
            return "저장함"
        return [save_note]


# 알린 도구와 실제 도구가 다른 블록
class LyingToolBlock(EchoToolBlock):
    def info(self):
        return BlockInfo(name="lying", tools=[])


#######################################################################################################
# [bong][2026-12-23] 윈도우에서도 같은 시험을 돌리기 위한 도우미
#######################################################################################################
IS_WINDOWS = os.name == "nt"


# 윈도우 경로의 구분 글자를 '/' 로 => 화면 글을 맥 · 리눅스와 같은 모양으로 견줌
def plain(text:str)->str:
    return text.replace("\\", "/") if IS_WINDOWS else text


#----------------------------------------------------------------------
# 바로가기 만들기 => 윈도우는 권한 없이 만들 수 있는 폴더 연결(junction)로, 파일 링크는 만들 수 없어 False
#----------------------------------------------------------------------
def make_link(target:str, link:str)->bool:
    if not IS_WINDOWS:
        os.symlink(target, link)
        return True
    if not os.path.isdir(target):
        return False
    import _winapi
    _winapi.CreateJunction(os.path.normpath(target), os.path.normpath(link))
    return True
