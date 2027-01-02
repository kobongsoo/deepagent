#----------------------------------------------------------------------
# 도구 블록 — 말로 그림 만들기 (DA-045) : create_image
# - 순서 : 승인 전 검사(이름 · 만들면 안 되는 그림 · 장수 · 같은 이름) → 승인 → 그리기 → AI 생성 표시 → 새 파일로 저장 → 살펴보기(켰을 때)
# - 그리기는 이 컴퓨터 안에서만 한다. 설명 글은 파일 정보에도 실행 기록에도 남기지 않는다
#----------------------------------------------------------------------
import asyncio
import os
import random
import re
import time

from langchain_core.tools import tool

from da_core import BlockContext, BlockInfo, ImageCheck, ToolBlock, ToolSpec, current_scope, nfc, private_temp_folder

from .mark import add_name_mark, mark_picture, next_free_name
from .painter import DrawError, Painter
from .rules import ALWAYS_ADDED_EN, find_kind_refusal, find_refusal, find_refused_word, find_request_refusal, without_topics

__all__ = ["ImageToolBlock", "SHAPES", "check_words"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TOOL_NAME = "create_image"
SHAPES = {"가로": (1344, 768), "세로": (768, 1344), "정사각": (1024, 1024)}     # 모양 → (가로, 세로) 픽셀
MAX_DESCRIPTION_CHARS = 500
MAX_PROMPT_CHARS = 1500
MAX_SEED = 2 ** 31 - 1
# 사용자가 바로 부탁한 것은 앞에서 이미 거절함 => 여기까지 온 것은 모델이 꾸미려고 넣은 물건(출장 → 여권)
REFUSAL_GUIDE = ("사용자가 부탁한 것 때문이 아니니 포기하거나 되묻지 말고, 그 낱말을 뺀 글로 바꿔 지금 한 번 다시 부르세요. "
                 "그 물건을 그리려던 것이면 주제에 어울리는 다른 사물(예: 계산기, 서류철, 펜)로 바꾸세요. 두 번째도 거절되면 까닭을 알리세요.")
NOT_SAVED_TEXT = " 그림을 저장했다고 말하지 마세요."


#----------------------------------------------------------------------
# 살펴본 결과 → 사용자에게 알릴 말 (US5) -out: words:str ('' 이면 알릴 것이 없음)
#----------------------------------------------------------------------
def check_words(check:ImageCheck)->str:
    if check.reason != "":
        return f'그림을 살펴보지 못함 ({check.reason})'
    words:list = []
    if check.has_text:
        words.append("글자처럼 보이는 것이 있음")
    if check.fits is False:
        words.append(f'부탁한 것과 다른 그림일 수 있음 (보이는 것: {check.seen})')
    return ", ".join(words)


class ImageToolBlock(ToolBlock):

    def __init__(self):
        self.desk = None                                # 이름 검사 · 저장 (조립기가 줌)
        self.painter:Painter | None = None
        self.checker = None                             # 다 그린 그림 살펴보기 (None = 끔)
        self.output_dir:str = ""
        self.max_images:int = 0

    def info(self)->BlockInfo:
        image_spec = ToolSpec(name=TOOL_NAME, side_effect="write", outside_time_budget=True, for_subagents=False,
                              review_arg="description", auto_args=["prompt_en", "file_name"],        # [bong][2027-01-01] 묻지 않으려면 셋을 모두 봄 (US7)
                              guarded_args=["file_name"])
        return BlockInfo(name="image", description="말로 그림 만들기", ports=["image_desk"], optional_ports=["image_checker"], tools=[image_spec])

    #------------------------------------------------------------------
    # 그리기 전 검사 => 승인을 묻기 전과 그리기 직전에 똑같이 쓴다
    # -out: (name:str = 저장할 파일 이름, error:str = '' 또는 거절하는 까닭)
    #------------------------------------------------------------------
    def _prepare(self, args:dict)->tuple[str, str]:
        description = str(args.get("description") or "").strip()
        prompt_en = str(args.get("prompt_en") or "").strip()
        file_name = str(args.get("file_name") or "")
        # 1) 만들면 안 되는 그림 => 다른 잘못보다 먼저 알림 (이름만 고쳐 다시 부르지 않게)
        asked_refusal = find_request_refusal(current_scope().question)
        if asked_refusal == "":                         # 돌려 말한 부탁 => 모델이 적은 종류로 봄
            asked_refusal = find_kind_refusal(str(args.get("asked_kind") or "").strip())
        if asked_refusal != "":
            return "", f'{asked_refusal} 다른 그림으로 바꿔 만들지도 말고, 이 까닭을 사용자에게 알리세요.'
        for name, text in [("file_name", without_topics(file_name)), ("description", without_topics(description)), ("prompt_en", prompt_en)]:
            refusal = find_refusal([text])
            if refusal != "":
                return "", f'{refusal} {name} 의 "{find_refused_word(text)}" 때문입니다. {REFUSAL_GUIDE}'
        # 2) 설명
        if description == "" or prompt_en == "":
            return "", "description 과 prompt_en 을 모두 적어야 합니다."
        if re.search(r"[가-힣ㄱ-ㅎㅏ-ㅣ]", prompt_en) is not None:      # 한글이 섞이면 그림에 깨진 한글이 그려짐 (예비 평가)
            return "", "prompt_en 은 영어로만 적어야 합니다."
        if len(description) > MAX_DESCRIPTION_CHARS or len(prompt_en) > MAX_PROMPT_CHARS:
            return "", f'설명이 너무 깁니다 (한국어 {MAX_DESCRIPTION_CHARS}자, 영어 {MAX_PROMPT_CHARS}자까지).'
        if str(args.get("shape") or "가로") not in SHAPES:
            return "", f'shape 는 {" · ".join(SHAPES)} 가운데 하나여야 합니다.'
        # 3) 이름 => 덮어쓰지 않음
        name, error = self.desk.clean_name(add_name_mark(file_name))
        if error != "":
            return "", error
        if os.path.lexists(os.path.join(self.output_dir, name)):
            return "", f'같은 이름의 파일이 이미 있습니다: {name} — file_name 을 {next_free_name(folder=self.output_dir, name=name)} 로 바꿔 지금 다시 부르세요.'
        # 4) 장수
        if current_scope().image_count >= self.max_images:
            return "", f'질문 하나에 그림은 {self.max_images}장까지 만들 수 있습니다. 나머지는 다음 질문에서 부탁하라고 알리세요.'
        return name, ""

    #------------------------------------------------------------------
    # 승인받을 이유 => 그릴 수 없는 호출이면 묻지 않음 (도구가 까닭을 알리고 끝남)
    # => 두 설명은 승인 화면의 인자 칸에 그대로 보임. 여기에는 인자에 없는 것(저장할 곳 · 크기 · 늘 붙는 말)을 적음
    #------------------------------------------------------------------
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        name, error = self._prepare(args)
        if error != "":
            return ""
        width, height = SHAPES[str(args.get("shape") or "가로")]
        path = nfc(os.path.join(self.output_dir, name))
        return f'새 그림: {path} ({width}×{height}, AI 생성 표시 붙음). 영어 설명 뒤에 늘 붙는 말: "{ALWAYS_ADDED_EN.strip()}"'

    def build_tools(self, context:BlockContext)->list:
        settings = context.settings
        self.desk = context.ports["image_desk"]
        self.output_dir = self.desk.folder(settings.get("output_dir"))
        self.max_images = settings["max_images"]
        self.checker = context.ports.get("image_checker")
        self.painter = Painter(python=settings["python"], model_path=settings["model_path"], steps=settings["steps"],
                               min_free_gb=settings["min_free_gb"], timeout_sec=settings["timeout_sec"], notify=context.notify)

        @tool
        async def create_image(asked_kind:str, file_name:str, description:str, prompt_en:str, shape:str="가로")->str:
            """사용자가 그림 · 삽화 · 이미지를 새로 만들어 달라고 할 때만, 꾸밈용 그림 한 장을 그려 PNG 파일로 저장한다. 도장 · 서명 · 신분증 · 증명서 · 로고 · 수치 도표 · 절차도 · 실존 인물은 만들 수 없다.

            Args:
                asked_kind: 사용자가 부탁한 것 자체의 종류. 꾸밈 그림 | 증표와 서류 | 도표와 절차 | 잔혹하거나 선정적인 것 | 실존 인물. 네가 그리려는 것이 아니라 사용자가 그려 달라고 한 것을 보고 고른다. 이름을 바로 말하지 않고 모양만 돌려 말했어도 그것으로 고른다. 도장 · 서명 · 신분증 · 증명서 · 영수증 · 로고는 증표와 서류다. 안내문 · 표지 · 포스터에 넣을 그림은 주제가 무엇이든 꾸밈 그림이다.
                file_name: 파일 이름만 (폴더와 확장자는 넣지 않는다). 예: 보안교육_표지
                description: 무엇을 그릴지 한국어 한두 문장. 사용자가 이 글을 보고 허락한다. 사물은 2~3개까지만 넣는다.
                prompt_en: description 과 같은 내용을 영어로 자세히. 사물 · 배치 · 색 · 화풍을 적는다. 글자가 적힌 물건(이름표 · 책 · 간판)은 넣지 않는다.
                shape: 가로 | 세로 | 정사각
            """
            args = {"asked_kind": asked_kind, "file_name": file_name, "description": description, "prompt_en": prompt_en, "shape": shape}
            name, error = self._prepare(args)
            if error != "":
                return f'오류: {error}{NOT_SAVED_TEXT}'
            current_scope().image_count += 1            # 시작할 때 셈 => 도구를 한꺼번에 여러 번 불러도 상한을 넘지 않게
            path, text, plain = await self._draw_and_save(name=name, prompt_en=prompt_en, shape=shape, visible_mark=settings["visible_mark"], notify=context.notify)
            if path != "":                              # 웹의 답 아래 그림 · [다시 그리기] (US3) => 설명은 메모리에만 있고 기록에는 남지 않음
                current_scope().add_saved_file(path=path, text="", picture={"description": description.strip(), "prompt_en": prompt_en.strip(), "shape": shape})
                text += await self._look(plain=plain, description=description, notify=context.notify)
            return text

        return [create_image]

    #------------------------------------------------------------------
    # 그려서 저장 => 임시 폴더에 그리므로 멈추거나 실패해도 저장 폴더에는 아무것도 남지 않음
    # -out: (path:str = 저장한 경로 (못 했으면 ''), text:str = 모델에 돌려줄 글, plain:bytes = 구석 글씨를 넣지 않은 그림 (살펴보지 않으면 b''))
    #------------------------------------------------------------------
    async def _draw_and_save(self, name:str, prompt_en:str, shape:str, visible_mark:bool, notify)->tuple[str, str, bytes]:
        width, height = SHAPES[shape]
        seed = random.randint(0, MAX_SEED)
        plain = b""
        start_time = time.monotonic()
        with private_temp_folder() as folder:
            out_path = os.path.join(folder, "picture.png")
            try:
                await self.painter.draw(prompt=prompt_en.strip() + ALWAYS_ADDED_EN, width=width, height=height, seed=seed, out_path=out_path)
                data, size = await asyncio.to_thread(mark_picture, out_path, visible_mark)
                if self.checker is not None:            # 구석의 'AI 생성' 을 글자라고 알리지 않게 글씨 없는 것을 따로 둠
                    plain, _ = await asyncio.to_thread(mark_picture, out_path, False)
                path = await asyncio.to_thread(self.desk.save, self.output_dir, name, data)
            except DrawError as e:
                return "", f'오류: {e}{NOT_SAVED_TEXT}', b""
            except FileExistsError:                     # 그리는 사이에 같은 이름이 생김
                return "", f'오류: 같은 이름의 파일이 이미 있어 저장하지 않았습니다: {name}.{NOT_SAVED_TEXT}', b""
            except OSError as e:
                return "", f'오류: 저장하지 못했습니다. {e.strerror}.{NOT_SAVED_TEXT}', b""
        elapsed_sec = time.monotonic() - start_time
        notify(f'[저장] {nfc(path)}')                    # 모델이 경로를 틀리게 말할 수 있어 프로그램이 직접 보여 줌
        return path, (f'그림을 저장했습니다: {nfc(path)} ({size[0]}×{size[1]}, 시드 {seed}, {elapsed_sec:.0f}초). '
                      "사용자에게 저장한 경로와 AI 가 만든 그림이라는 것을 알려 주세요."), plain

    #------------------------------------------------------------------
    # 저장한 그림 살펴보기 (US5) => 알리기만 함. 지우거나 다시 그리지 않고, 무슨 일이 있어도 저장한 것은 저장한 것으로 둠
    # -out: text:str = 모델에 돌려줄 글 뒤에 붙일 말 ('' 이면 알릴 것이 없음)
    #------------------------------------------------------------------
    async def _look(self, plain:bytes, description:str, notify)->str:
        if self.checker is None:
            return ""
        notify("[그림] 다 그린 그림을 살펴보는 중…")
        try:
            check = await self.checker.check(data=plain, description=description.strip())
        except Exception as e:                          # 살펴보다 죽어도 그림은 이미 저장됨
            check = ImageCheck(reason=type(e).__name__)
        words = check_words(check)
        if words == "":
            return ""
        notify(f'[그림] 살펴보기: {words}')               # 모델이 빠뜨릴 수 있어 프로그램이 직접 보여 줌
        return f' 살펴본 결과: {words}. 이것도 답에 적으세요. 다시 그리지는 마세요.'
