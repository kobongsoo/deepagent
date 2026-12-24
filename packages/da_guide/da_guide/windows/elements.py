#----------------------------------------------------------------------
# 단추 목록 — 윈도우 접근성 정보(UI 자동화)를 읽기만 한다 (FR-005)
# - 화면 낭독기가 읽는 이름 · 종류 · 자리 · 상태. 누르기(Invoke) · 값 넣기 기능은 부르지 않는다
# - 비밀번호 칸은 값을 읽지 않고 자리만 (FR-003)
#
# 호출 예시
# elements, texts, is_cut = ElementReader().read(handle=0x1234, window_box=(0, 0, 1280, 800))
#----------------------------------------------------------------------
import time

import comtypes                                         # pip install comtypes==1.5.0
import comtypes.client

from ..types import ScreenElement, ScreenText

__all__ = ["ElementReader"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_ELEMENTS = 150                  # 모델에 줄 단추 수
MAX_TEXTS = 600                     # 같은 줄의 글을 찾는 데 쓸 글 수
MAX_VALUE = 40                      # 입력칸에 든 글을 몇 자까지 볼지
FIRST_TRIES = 4                     # 크롬 등은 처음 물을 때 목록을 만들기 시작해 잠깐 비어 있음
RETRY_SEC = 0.4
FEW_ELEMENTS = 12                   # 이보다 적으면 아직 덜 만들어졌을 수 있어 다시 봄
# 종류 번호 (UIA_…ControlTypeId) → 목록에 적을 이름
ROLES = {50000: "단추", 50031: "단추", 50002: "체크 상자", 50013: "고르기 단추", 50003: "고르기 칸", 50004: "입력칸", 50005: "링크", 50011: "메뉴",
         50019: "탭", 50007: "목록", 50024: "목록", 50029: "줄"}
TEXT_TYPE = 50020
ROW_TYPE = 50029
PROPERTY_CONTROL_TYPE = 30003
PROPERTY_IS_OFFSCREEN = 30022
# 한 번에 읽어 올 것 : 자리 · 종류 · 이름 · 켜짐 · 비밀번호 · 값 · 읽기 전용 · 체크 · 선택 · 초점 받음
CACHED = (30001, 30003, 30005, 30009, 30010, 30019, 30045, 30046, 30086, 30079)
SCOPE_DESCENDANTS = 4
TOGGLE_TEXTS = {0: "꺼짐", 1: "켜짐"}


class ElementReader:

    def __init__(self):
        comtypes.CoInitialize()
        module = comtypes.client.GetModule("UIAutomationCore.dll")
        self.client = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=module.IUIAutomation)

        # 1) 찾을 것 : 화면에 보이는, 위 종류의 것만
        condition = None
        for control_type in list(ROLES) + [TEXT_TYPE]:
            one = self.client.CreatePropertyCondition(PROPERTY_CONTROL_TYPE, control_type)
            condition = one if condition is None else self.client.CreateOrCondition(condition, one)
        is_shown = self.client.CreatePropertyCondition(PROPERTY_IS_OFFSCREEN, False)
        self.condition = self.client.CreateAndCondition(is_shown, condition)

        # 2) 값을 한꺼번에 받게 함 => 하나씩 물으면 단추 수만큼 프로그램을 오가 느림
        self.request = self.client.CreateCacheRequest()
        for property_id in CACHED:
            self.request.AddProperty(property_id)
        self.seen_handles:set = set()

    #------------------------------------------------------------------
    # 창의 단추와 글
    # -out: elements:list, texts:list, is_cut:bool = 단추가 많아 앞부분만 담았는지 (읽을 수 없으면 모두 빔)
    #------------------------------------------------------------------
    def read(self, handle:int, window_box:tuple)->tuple[list, list, bool]:
        tries = 1 if handle in self.seen_handles else FIRST_TRIES
        self.seen_handles.add(handle)
        result = ([], [], False)
        for attempt in range(tries):
            if attempt > 0:
                time.sleep(RETRY_SEC)
            try:
                root = self.client.ElementFromHandle(handle)
                found = root.FindAllBuildCache(SCOPE_DESCENDANTS, self.condition, self.request)
            except (comtypes.COMError, ValueError):     # 관리자 권한 프로그램 · 방금 닫힌 창
                continue
            result = self._collect(found=found, window_box=window_box)
            if len(result[0]) >= FEW_ELEMENTS:
                break
        return result

    def _collect(self, found, window_box:tuple)->tuple[list, list, bool]:
        elements:list = []
        texts:list = []
        seen:set = set()                                # 크롬은 같은 링크를 두 번 알려 줌
        is_cut = False
        for index in range(found.Length):
            item = found.GetElement(index)
            rect = item.CachedBoundingRectangle
            # 1) 창 밖으로 나간 부분은 자르고, 남는 것이 없으면 뺌
            box = (max(rect.left, window_box[0]) - window_box[0], max(rect.top, window_box[1]) - window_box[1],
                   min(rect.right, window_box[2]) - window_box[0], min(rect.bottom, window_box[3]) - window_box[1])
            if box[2] - box[0] < 3 or box[3] - box[1] < 3:
                continue
            name = (item.CachedName or "").strip()
            control_type = item.CachedControlType
            # 브라우저의 표는 칸마다 '줄' 로 나옴 => 초점을 받지 못하는 것은 누를 것이 아니라 글로 봄
            is_plain_cell = control_type == ROW_TYPE and not item.GetCachedPropertyValue(30009)
            if control_type == TEXT_TYPE or is_plain_cell:
                if name != "" and len(texts) < MAX_TEXTS:
                    texts.append(ScreenText(text=name, box=box))
                continue
            key = (control_type, name, box)
            if key in seen or not item.CachedIsEnabled:
                continue
            seen.add(key)
            if len(elements) >= MAX_ELEMENTS:
                is_cut = True
                break
            is_secret = bool(item.CachedIsPassword)
            # 고칠 수 없는 입력칸은 글로 봄 => 탐색기의 '수정한 날짜' 칸처럼 줄마다 있어 단추 목록을 채워 버림
            is_read_only = control_type == 50004 and not is_secret and item.GetCachedPropertyValue(30046) is True
            if is_read_only:
                value = str(item.GetCachedPropertyValue(30045) or "").strip()
                if value != "" and len(texts) < MAX_TEXTS:
                    texts.append(ScreenText(text=value, box=box))
                continue
            state = "" if is_secret else self._state(item=item, control_type=control_type)
            elements.append(ScreenElement(role="비밀번호 칸" if is_secret else ROLES[control_type], name=name, box=box, state=state, is_secret=is_secret))
        return elements, texts, is_cut

    # 켜짐 · 선택됨 · 입력칸의 값 (그 기능이 없는 것은 윈도우가 기본값을 줌 => 종류를 보고 물음)
    def _state(self, item, control_type:int)->str:
        if control_type == 50002:
            return TOGGLE_TEXTS.get(item.GetCachedPropertyValue(30086), "")
        if control_type in [50013, 50019, 50007, 50024]:
            return "선택됨" if item.GetCachedPropertyValue(30079) is True else ""
        if control_type in [50004, 50003]:
            value = str(item.GetCachedPropertyValue(30045) or "").strip()
            if value == "":
                return "비어 있음" if control_type == 50004 else ""
            return "값: " + value[:MAX_VALUE]
        return ""
