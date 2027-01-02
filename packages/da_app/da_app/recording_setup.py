#----------------------------------------------------------------------
# 회의 녹음으로 문서 만들기 (DA-047) — [web.recording] 읽기 · 질문 앞에 메모 만들기
# - 기본은 켜짐 [bong][2027-01-02]. ffmpeg · 처리기가 없으면 이 기능만 빠진다. 끄면 녹음도 녹취록도 지금의 파일 붙이기와 똑같이 다룬다
# - 소리와 글은 이 컴퓨터나 사내 주소의 서버로만 보낸다 (FR-003)
#
# 호출 예시
# settings = recording_settings(config)                         # 꺼져 있으면 None
# desk = make_note_desk(config=config, settings=settings, slots=agent.model_slots)
# files = await desk.prepare(files=files, question='회의록 만들어줘', has_recipe=True, notify=print)
#----------------------------------------------------------------------
import os
import re
from dataclasses import replace
from typing import Callable

from da_adapters import LlmNoteReader
from da_agent.attachment import MAX_USED_CHARS, MAX_USED_CHARS_MANY, Attachment, split_text
from da_agent.rag_answer import asks_saving
from da_core import ConfigError
from da_recording import NoteMaker, make_sheet

from .config import find_ffmpeg
from .mpower_setup import is_internal_address

__all__ = ["NoteDesk", "make_note_desk", "recording_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SECTION = "web.recording"
TEXT_KEYS = {"worker_python": None, "worker": None, "ffmpeg": "", "url": None, "model": None, "language": "ko"}      # None = 꼭 있어야 함
NUMBER_KEYS = {"max_min": (180, 5, 300), "max_mb": (500, 10, 2000), "piece_timeout_sec": (120, 10, 600),
               "notes_timeout_sec": (1200, 30, 3600), "part_chars": (6000, 1000, 8000)}                                  # 기본 · 가장 작은 값 · 가장 큰 값
MIN_ROOM_CHARS = 2000               # 녹음이 여럿일 때 짧은 녹음에도 주는 메모 자리
WHOLE_WORDS = re.compile(r"요약|정리|회의록|보고서|전체|빠짐없이|모두|모든")      # 문서가 아니어도 처음부터 끝까지 읽어야 하는 부탁


#----------------------------------------------------------------------
# [web.recording] 절 읽기
# -out: settings:dict | None (꺼져 있으면 None, 잘못된 값이면 ConfigError)
#----------------------------------------------------------------------
def recording_settings(config:dict)->dict | None:
    section = config.get("web", {}).get("recording", {})
    is_enabled = section.get("enabled", False)
    if not isinstance(is_enabled, bool):
        raise ConfigError(f'[{SECTION}].enabled 는 true · false 여야 합니다 (지금 값: {is_enabled})')
    if not is_enabled:
        return None

    # 1) 글로 적는 값
    settings:dict = {}
    for key, default in TEXT_KEYS.items():
        value = section.get(key, "" if default is None else default)
        if not isinstance(value, str) or (value == "" and default is None):
            raise ConfigError(f'설정 값 없음:[{SECTION}].{key}')
        settings[key] = value
    # [bong][2027-01-02] 비어 있으면 깔린 ffmpeg 를 찾음. 못 찾으면 빈 글로 두고 missing_program 이 까닭을 알림 (기본으로 켜져 있어 여기서 멈추면 웹이 안 뜸)
    if settings["ffmpeg"] == "":
        settings["ffmpeg"] = find_ffmpeg()

    # 2) 수
    for key, (default, low, high) in NUMBER_KEYS.items():
        value = section.get(key, default)
        is_good = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
        if not is_good:
            raise ConfigError(f'[{SECTION}].{key} 는 {low} ~ {high} 사이여야 합니다 (지금 값: {value})')
        settings[key] = value

    # 3) 소리는 이 컴퓨터나 사내로만
    internal_hosts = config.get("mpower", {}).get("internal_hosts", [])
    if not is_internal_address(url=settings["url"], internal_hosts=internal_hosts):
        raise ConfigError(f'[{SECTION}].url 은 이 컴퓨터나 사내 주소여야 합니다 (녹음을 회사 밖으로 보내지 않음). 사내 서버의 이름이면 [mpower].internal_hosts 에 적어 주세요')
    return settings


#----------------------------------------------------------------------
# 쓸 수 있는 상태인지 (doctor 와 웹 시작이 봄) -out: 모자란 것 글 ('' = 괜찮음)
#----------------------------------------------------------------------
def missing_program(settings:dict)->str:
    if settings["ffmpeg"] == "":                       # [bong][2027-01-02]
        return "ffmpeg 가 깔려 있지 않음"
    if not os.access(settings["ffmpeg"], os.X_OK):
        return f'ffmpeg 를 실행할 수 없음: {settings["ffmpeg"]}'
    if not os.access(settings["worker_python"], os.X_OK):
        return f'처리기를 돌릴 파이썬이 없음: {settings["worker_python"]}'
    if not os.path.isfile(settings["worker"]):
        return f'처리기가 없음: {settings["worker"]}'
    return ""


#######################################################################################################
# 질문을 모델에 넘기기 전에 긴 녹음을 끝까지 읽기
#######################################################################################################
class NoteDesk:

    def __init__(self, maker:NoteMaker):
        self.maker = maker

    #------------------------------------------------------------------
    # 메모가 필요한 녹음에 메모를 붙인 파일들 돌려주기
    # => 원래 파일은 바꾸지 않고 사본에 붙임 : 다음 질문이 '예산이 얼마였어?' 면 다시 가까운 부분을 찾아 답함
    # -in : files = [Attachment], question = 사용자가 적은 말, has_recipe = 레시피로 돌리는지, notify = 진행 알림
    # -out: [Attachment] (녹음을 절반 넘게 못 읽으면 PortError)
    #------------------------------------------------------------------
    async def prepare(self, files:list[Attachment], question:str, has_recipe:bool, notify:Callable[[str], None])->list[Attachment]:
        wants_whole = has_recipe or asks_saving(question) or WHOLE_WORDS.search(question) is not None
        if not wants_whole:
            return files
        room = MAX_USED_CHARS if len(files) == 1 else MAX_USED_CHARS_MANY // len(files)
        counts = [self.maker.count_parts(file.recording) if file.recording is not None and file.total_chars() > room else 0 for file in files]
        all_count = sum(counts)                         # 0 인 파일은 메모가 필요 없음
        long_count = sum(count > 0 for count in counts)
        prepared:list = []
        before_count = 0
        for file, count in zip(files, counts):
            if count == 0:
                prepared.append(file)
                continue
            # 메모가 길면 문서도 그만큼 길어져 한 번에 다 쓰지 못함 (2시간 32분 회의, 메모 11,000자 → 글 9,000자) => 모두 합쳐 녹음 하나일 때와 같게
            # 긴 녹음이 여럿이면 길이대로 자리를 나눔 => 한 회의를 끊어 녹음했을 때 긴 쪽의 결정이 들어가게
            own_room = room if long_count == 1 else max(MAX_USED_CHARS * count // all_count, MIN_ROOM_CHARS)
            prepared.append(await self._with_notes(file=file, room=own_room, notify=notify, before_count=before_count, all_count=all_count))
            before_count += count
        return prepared

    async def _with_notes(self, file:Attachment, room:int, notify:Callable[[str], None], before_count:int, all_count:int)->Attachment:
        parts = await self.maker.read_all(transcript=file.recording, notify=notify, before_count=before_count, all_count=all_count)
        sheet = make_sheet(parts=parts, room_chars=room)
        if sheet.text == "":                            # 뽑을 것이 없는 녹음 (잡담뿐) => 지금처럼 글의 일부를 씀
            return replace(file, missed=sheet.missed)
        if sheet.is_cut:
            notify(f"[알림] '{file.name}' 에서 나온 내용이 많아 논의를 줄였습니다. 결정 · 할 일 · 숫자는 모두 넣었습니다")
        return replace(file, notes=split_text(sheet.text), missed=sheet.missed)


# -in : settings = recording_settings 결과. -option : slots = 채팅과 함께 쓰는 모델 자리
def make_note_desk(config:dict, settings:dict, slots=None)->NoteDesk:
    llm = config["llm"]
    reader = LlmNoteReader(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""))
    return NoteDesk(maker=NoteMaker(reader=reader, slots=slots, part_chars=settings["part_chars"], timeout_sec=settings["notes_timeout_sec"]))
