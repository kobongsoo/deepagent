#----------------------------------------------------------------------
# 훑기 블록에 줄 것 묶기 (DA-053) — 읽을 목록 · 문서 열기 · 권한 · 속도 · 대량 열람 · 차례
# - 파일 찾기는 항목 뽑기(DA-031)와 같은 규칙 : [tools.read] 의 폴더 · 형식 · 크기
# - 목록은 검색 순위가 아니라 폴더를 그대로 세어 만든다. 못 여는 파일도 이름과 까닭을 남긴다 => 빠진 것을 알 수 있게
# - 색인한 문서이고 파일이 그대로면 색인의 글을 쓴다 (다시 푸는 시간을 줄임). 바뀌었거나 색인하지 않았으면 파일을 연다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# desk = AppSurveyDesk(settings=config['tools']['survey'], notify=print, parser=parser, doc_search=retriever, store=store, groups=['all'], turn_lock=asyncio.Lock())
# await desk.fill(survey=survey, max_documents=1000)
# await desk.load(survey.docs[0])
#--------------------------------------------------------------------------------
import asyncio
import contextlib
import hashlib
import json
import os
import re
import statistics
from typing import Callable

from da_core import PortError, current_scope, make_file_id, nfc
from da_retrieve.block import can_view
from da_tool_survey import Survey, SurveyDoc

from .extract_desk import FOLDER_WORDS, AppExtractDesk

__all__ = ["AppSurveyDesk"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DOC_ID = re.compile(r"^\[?(d_[0-9a-f]+)\]?$")
MPOWER_ID = re.compile(r"^\[?m_")
HEAD_LINE = re.compile(r"^\[[^\]\n]*\]\n")            # 파서가 조각 앞에 붙인 '[문서 > 절]' 줄 => 문서에 적힌 글이 아님
MAX_DOCUMENT_CHARS = 2_000_000                        # 문서 하나에서 가져올 글자 수
KEPT_SPEEDS = 5                                       # 어림에 쓸 지난 속도 수
KEPT_MARKS = 50                                       # 읽은 적 있는 묶음의 지문 수


class AppSurveyDesk(AppExtractDesk):

    #------------------------------------------------------------------
    # -in : store = 색인 저장소 (list_documents), groups = 보기 범위, turn_lock = 한 번에 하나만 돌게 하는 잠금 (대화가 달라도 같은 것)
    # -option : file_scanner = 바로 읽기와 같은 안전 검사 (None = 끔)
    #------------------------------------------------------------------
    def __init__(self, settings:dict, notify:Callable[[str], None], parser, doc_search, store, groups:list[str], turn_lock:asyncio.Lock, file_scanner=None):
        super().__init__(settings=settings, notify=lambda text: None)      # 없는 폴더는 바로 읽기 블록이 이미 알림
        self.notify = notify
        self.parser, self.doc_search, self.store, self.groups = parser, doc_search, store, groups
        self.turn_lock = turn_lock
        self.file_scanner = file_scanner
        self.timeout_sec = float(settings.get("timeout_sec", 120))
        self.rows:dict[str, dict] = {}                # 색인한 문서들 {d_…: 문서 행}
        self.volume = None                            # 대량 열람 확인 (DA-036, 에이전트를 만든 뒤 join 으로 받음)
        self.slots = None                             # 모델 동시 호출 자리

    # 에이전트를 만든 뒤에야 생기는 것 받기
    def join(self, volume, slots):
        self.volume, self.slots = volume, slots

    #==============================================================
    # 읽을 목록
    #==============================================================
    async def fill(self, survey:Survey, max_documents:int):
        try:
            self.rows = await self.store.list_documents()
        except PortError:                             # 색인 서버가 꺼져 있어도 폴더의 파일은 읽을 수 있음
            self.rows = {}
        await asyncio.to_thread(self._fill, survey, max_documents)

    def _fill(self, survey:Survey, max_documents:int):
        # 1) 쉼표가 든 이름일 수도 있어 통째로 먼저
        parts = [survey.target]
        if "," in survey.target and len(self._find(survey.target, Survey(target="", looking_for=""), max_documents)[0]) == 0:
            parts = [part.strip() for part in survey.target.split(",") if part.strip() != ""]
        # 2) 하나씩 => 같은 문서는 한 번만
        known:set = set()
        errors:list = []
        for part in parts:
            docs, error = self._find(part, survey, max_documents)
            if error != "":
                errors.append(error)
            for doc in docs:
                if doc.source not in known:
                    known.add(doc.source)
                    survey.docs.append(doc)
        if len(survey.docs) > max_documents:
            survey.error = f'문서가 {max_documents:,}건을 넘어 한 번에 읽을 수 없습니다. 폴더를 나누어 부탁하라고 사용자에게 알리세요.'
        elif len(survey.docs) == 0 and len(errors) > 0:
            survey.error = " / ".join(errors)
        else:
            survey.notices += errors

    #------------------------------------------------------------------
    # 말한 것 하나 → 문서들 -out: (docs, error)
    #------------------------------------------------------------------
    def _find(self, text:str, survey:Survey, max_documents:int)->tuple[list[SurveyDoc], str]:
        cleaned = text.strip().strip("\"'`“”‘’")
        # 1) 문서 번호
        matched = DOC_ID.match(cleaned)
        if matched is not None:
            row = self.rows.get(matched.group(1), {})
            return [SurveyDoc(source=matched.group(1), title=nfc(row.get("title") or matched.group(1)))], ""
        if MPOWER_ID.match(cleaned) is not None:
            return [], "문서중앙화(m_) 문서는 아직 훑을 수 없습니다"
        # 2) 파일 하나
        located = self.finder.locate(cleaned)
        if located.path != "":
            return [_file_doc(located.canonical)], ""
        if len(located.candidates) > 0:
            return [], f'이름이 같은 파일이 {len(located.candidates)}개입니다. 어느 것인지 사용자에게 물어보세요: {", ".join(located.candidates[:5])}'
        # 3) 폴더
        for name in [cleaned, FOLDER_WORDS.sub("", cleaned)]:
            folders = self._find_folders(name)
            if len(folders) > 1:
                return [], f'이름이 같은 폴더가 {len(folders)}개입니다. 어느 것인지 사용자에게 물어보세요: {", ".join(nfc(folder) for folder in folders[:5])}'
            if len(folders) == 1:
                return self._walk(folder=folders[0], survey=survey, max_documents=max_documents), ""
        # 4) 읽기 범위에는 없고 색인에만 있는 폴더
        docs, error = self._indexed_folder(name=FOLDER_WORDS.sub("", cleaned), survey=survey)
        return docs, error if len(docs) > 0 or error != "" else located.error

    #------------------------------------------------------------------
    # 폴더를 끝까지 세기 => 열 수 없는 문서도 까닭과 함께 목록에 넣음. 문서가 아닌 파일은 수만
    #------------------------------------------------------------------
    def _walk(self, folder:str, survey:Survey, max_documents:int)->list[SurveyDoc]:
        docs:dict = {}
        for base, folder_names, file_names in os.walk(folder):
            folder_names[:] = sorted(name for name in folder_names if not name.startswith("."))
            for name in sorted(file_names):
                if name.startswith(".") or name.startswith("~$"):      # '~$' = 오피스가 여는 동안 만드는 파일
                    continue
                if os.path.splitext(name)[1].lower() not in self.finder.extensions:
                    survey.skipped_files += 1
                    continue
                located = self.finder.locate(os.path.join(base, name))
                if located.path != "":
                    docs.setdefault(located.canonical, _file_doc(located.canonical))
                else:
                    path = os.path.join(base, name)
                    docs.setdefault(path, SurveyDoc(source=path, title=nfc(os.path.splitext(name)[0]), is_failed=True, reason=_short_error(located.error)))
                if len(docs) > max_documents:
                    return list(docs.values())
        return list(docs.values())

    def _indexed_folder(self, name:str, survey:Survey)->tuple[list[SurveyDoc], str]:
        wanted = nfc(name).casefold().strip("/")
        if wanted == "":
            return [], ""
        found:dict = {}                                 # 폴더 경로 → 문서들
        for doc_id, row in self.rows.items():
            is_shown = can_view(acl_groups=row.get("acl_groups"), groups=self.groups)
            path = nfc(str(row.get("path") or ""))
            folders = os.path.dirname(path).split("/")
            whole = os.path.dirname(path).casefold().strip("/")
            matched = ""
            if "/" in wanted:
                if (whole + "/").startswith(wanted + "/"):
                    matched = wanted
            else:
                names = [folder.casefold() for folder in folders]
                if wanted in names:
                    matched = "/".join(folders[:names.index(wanted) + 1])
            if matched == "":
                continue
            if row.get("kind", "document") != "document":
                survey.skipped_files += 1
                continue
            found.setdefault(matched, []).append((path, SurveyDoc(source=doc_id, title=nfc(row.get("title") or doc_id), is_hidden=not is_shown)))
        found = {folder: rows for folder, rows in found.items() if any(not doc.is_hidden for _, doc in rows)}       # 볼 수 있는 것이 없는 폴더는 있는지도 알리지 않음
        if len(found) > 1:
            return [], f'이름이 같은 폴더가 {len(found)}개입니다. 어느 것인지 사용자에게 물어보세요: {", ".join(sorted(found)[:5])}'
        docs = [doc for rows in found.values() for _, doc in sorted(rows, key=lambda row: row[0])]
        return docs, ""

    #==============================================================
    # 문서 열기
    #==============================================================
    #------------------------------------------------------------------
    # 문서 하나 열기 => 실패해도 예외 대신 까닭을 적음. 이미 연 문서면 그대로
    #------------------------------------------------------------------
    async def load(self, doc:SurveyDoc):
        if doc.text is not None or doc.is_failed or doc.is_hidden:
            return
        try:
            if doc.source.startswith("d_"):
                await self._load_indexed(doc=doc, doc_id=doc.source)
            else:
                await self._load_file(doc)
            if not doc.is_hidden and doc.text.strip() == "":
                raise PortError("survey", "문서에 글이 없음 (그림뿐인 문서일 수 있음)")
        except PortError as e:
            doc.text, doc.is_failed, doc.reason = None, True, _short_error(e.message)
        except OSError as e:
            doc.text, doc.is_failed, doc.reason = None, True, e.strerror or "열 수 없음"

    async def _load_file(self, doc:SurveyDoc):
        # 1) 색인할 때의 권한과 안전 검사 (바로 읽기와 같음)
        content_hash = await asyncio.to_thread(self.content_hash, doc.source)
        state = await self.doc_search.check_file(path=doc.source, content_hash=content_hash, groups=self.groups)
        if state.state == "forbidden":
            doc.is_hidden = True
            return
        if state.state == "error":
            raise PortError("survey", "문서 권한을 확인할 수 없음")
        if self.file_scanner is not None:
            verdict = await self.file_scanner.scan(path=doc.source, content_hash=content_hash)
            if verdict.result == "blocked":
                raise PortError("survey", f'안전 검사에 걸려 읽지 않음 ({verdict.reason()})')
        # 2) 색인의 글이 지금 파일과 같으면 그것을
        if state.state == "same" and self.rows.get(state.doc_id, {}).get("content_hash") == content_hash:
            await self._load_indexed(doc=doc, doc_id=state.doc_id)
            return
        # 3) 파일 열기
        try:
            parsed = await asyncio.wait_for(self.parser.parse(doc.source), timeout=self.timeout_sec)
        except TimeoutError as e:
            raise PortError("survey", f'문서를 여는 데 {self.timeout_sec:g}초를 넘음') from e
        doc.doc_id = make_file_id(doc.source)
        doc.text = parsed.markdown
        if doc.text.strip() == "":
            doc.text = "\n".join(HEAD_LINE.sub("", chunk.text) for chunk in parsed.chunks)
        doc.pages = [(chunk.page_from, chunk.text) for chunk in parsed.chunks if chunk.page_from is not None]
        doc.reason = _partial_reason(parsed.warnings)

    async def _load_indexed(self, doc:SurveyDoc, doc_id:str):
        document = await self.doc_search.get_document(doc_id=doc_id, groups=self.groups, max_chars=MAX_DOCUMENT_CHARS)
        if document.state in ["forbidden", "not_found"]:       # 있는지 없는지도 가려 말하지 않음
            doc.is_hidden = True
            return
        if document.state == "error":
            raise PortError("survey", "색인 문서를 열 수 없음")
        doc.doc_id, doc.title, doc.text = doc_id, nfc(document.title or doc.title), document.text
        warnings = self.rows.get(doc_id, {}).get("warnings") or []
        doc.reason = _partial_reason(json.loads(warnings) if isinstance(warnings, str) else warnings)
        if document.next_offset is not None:
            doc.reason = f'앞의 {MAX_DOCUMENT_CHARS:,}자까지만 읽음'

    #==============================================================
    # 차례와 양보
    #==============================================================
    @contextlib.asynccontextmanager
    async def turn(self):
        if self.turn_lock.locked():
            self.notify("[훑기] 앞에서 훑는 것이 끝나기를 기다리는 중…")
        async with self.turn_lock:
            yield

    # 다른 질문이 모델을 쓰거나 기다리는 중인지 (이 도구가 도는 동안 이 질문의 에이전트는 모델을 쓰지 않음)
    def is_busy(self)->bool:
        from da_agent import ModelSlots                 # 에이전트 꾸러미는 무거워 쓸 때만 import
        return isinstance(self.slots, ModelSlots) and self.slots.in_use() > 0

    #==============================================================
    # 속도 => 지난 몇 번의 가운데 값. 같은 글을 다시 읽으면 모델 서버가 기억해 몇 배 빠르므로 처음 읽은 때만 적음
    #==============================================================
    def _speed_path(self)->str:
        return os.path.expanduser(str(self.settings.get("speed_file") or ""))

    def _read_speeds(self)->dict:
        try:
            with open(self._speed_path(), encoding="utf-8") as f:
                data = json.load(f)
            return {"speeds": [float(speed) for speed in data["speeds"] if float(speed) > 0], "marks": [str(mark) for mark in data["marks"]]}
        except (OSError, ValueError, KeyError, TypeError):
            return {"speeds": [], "marks": []}

    # 1초에 읽는 글자 수
    def speed(self)->float:
        speeds = self._read_speeds()["speeds"]
        return statistics.median(speeds) if len(speeds) > 0 else float(self.settings.get("chars_per_sec", 1000))

    def note_speed(self, speed:float, docs:list[SurveyDoc]):
        if self._speed_path() == "" or speed <= 0:
            return
        data = self._read_speeds()
        mark = hashlib.sha256("".join(doc.text for doc in docs).encode("utf-8")).hexdigest()[:16]
        if mark in data["marks"]:
            return
        data = {"speeds": (data["speeds"] + [round(speed, 1)])[-KEPT_SPEEDS:], "marks": (data["marks"] + [mark])[-KEPT_MARKS:]}
        try:
            os.makedirs(os.path.dirname(self._speed_path()), mode=0o700, exist_ok=True)
            with open(self._speed_path(), "w", encoding="utf-8") as f:
                json.dump(data, f)
        except OSError:                               # 적지 못해도 어림이 조금 틀릴 뿐
            pass

    #==============================================================
    # 대량 열람 (DA-036)
    #==============================================================
    # 물어야 하면 그 글 (꺼져 있거나 문턱 안이면 '')
    def volume_line(self, docs:list[SurveyDoc])->str:
        if self.volume is None:
            return ""
        from da_agent import volume_question
        note = self.volume.plan(keys=[doc.source for doc in docs], scope=current_scope())
        return volume_question(note=note) if note is not None else ""

    # 모델이 읽은 문서를 셈
    def count_reads(self, docs:list[SurveyDoc]):
        if self.volume is None:
            return
        results = [self.volume.finish(key=doc.source, scope=current_scope(), is_ok=True) for doc in docs]
        if not all(results):
            self.notify("[열람 확인] 오늘 연 문서 수를 적지 못했습니다")


def _file_doc(path:str)->SurveyDoc:
    return SurveyDoc(source=path, title=nfc(os.path.splitext(os.path.basename(path))[0]))


# 파서가 알린 것 가운데 글을 다 읽지 못했다는 것만 (스캔 쪽)
def _partial_reason(warnings:list)->str:
    return next((_short_error(str(warning)) for warning in warnings if "OCR" in str(warning)), "")


# 표에 들어갈 한 줄 => 모델에 하는 말('— 사용자에게 …')은 뗌
def _short_error(text:str)->str:
    if "추출기 없음" in text:                           # 파서의 말 '파싱 실패(코드 -3): [-3] 사용 가능한 추출기 없음(감지=binary)'
        return "파일이 깨졌거나 내용이 형식과 다름"
    return " ".join(text.split("—")[0].split())[:80] or "열 수 없음"
