#----------------------------------------------------------------------
# 도구 블록 — 글을 음성 파일로 만들기 (DA-049) : create_audio
# - 순서 : 읽을 글 가져오기(프로그램) → 읽는 말로 바꾸기 → 승인 → 문단마다 소리 만들기 → (켰으면) 되받아 적어 살펴보기 → 이어 붙여 새 파일로
# - 글과 소리는 이 컴퓨터 밖으로 나가지 않는다. 글 내용은 파일 정보에도 실행 기록에도 남기지 않는다
#----------------------------------------------------------------------
import asyncio
import os
import time

from langchain_core.tools import tool

from da_core import BlockContext, BlockInfo, PortError, ToolBlock, ToolSpec, current_scope, nfc, private_temp_folder

from .check import HearError, find_problem
from .join import add_name_mark, join_pieces, make_m4a, next_free_name
from .script import MADE_RATIO, Script, make_script
from .speaker import LOAD_SEC, SpeakError, Speaker, piece_path, time_words

__all__ = ["AudioToolBlock", "SPEEDS"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TOOL_NAME = "create_audio"
VOICES = ["여자", "남자"]
SPEEDS = {"느리게": 0.9, "보통": 1.0, "빠르게": 1.15}
OPENING = "AI 음성입니다."
LENGTH_GAP = 0.15                           # 부탁한 길이와 이만큼 넘게 다르면 대본을 고쳐 쓰게 함 (어림이 틀릴 몫을 빼고 ±20% 안에 들게)
MAX_LENGTH_TRIES = 2                        # 고쳐 쓰게 하는 횟수 => 그 뒤에는 그대로 승인을 물음 (승인 화면에 길이가 보임)
MAX_LENGTH_SEC = 3600
MAX_LISTED = 5                              # 답에 적는 '들어 볼 곳' 의 수
NOT_SAVED_TEXT = " 음성을 저장했다고 말하지 마세요."


class AudioToolBlock(ToolBlock):

    def __init__(self):
        self.desk = None                                # 이름 검사 · 저장 · 자료 번호로 글 가져오기 (조립기가 줌)
        self.speaker:Speaker | None = None
        self.hearer = None                              # 되받아 적어 살펴보기 (None = 끔)
        self.settings:dict = {}
        self.groups:list = []
        self.output_dir:str = ""
        self.readings:dict = {}

    def info(self)->BlockInfo:
        spec = ToolSpec(name=TOOL_NAME, side_effect="write", outside_time_budget=True, for_subagents=False, review_arg="script", guarded_args=["file_name"])
        return BlockInfo(name="audio", description="글을 음성 파일로 만들기", ports=["audio_desk"], optional_ports=["audio_hearer"], tools=[spec])

    #------------------------------------------------------------------
    # 승인을 묻기 전에 읽을 글 가져오기 => 승인 화면과 등급 검사가 글 전체를 볼 수 있게 (FR-002 · FR-004 · FR-010)
    # -in : args = 도구 인자 -out: 등급을 볼 글 (가져온 글이 없으면 None => 인자의 script 를 봄)
    #------------------------------------------------------------------
    async def prepare_call(self, tool_name:str, args:dict)->str | None:
        source = self._source(args)
        if source == "":
            return None
        texts = current_scope().source_texts
        if source not in texts:
            try:
                texts[source] = await self.desk.read_source(source=source, groups=self.groups)
            except PortError as e:
                texts[source] = ("", "", e.message)
        return texts[source][1]

    # [bong][2027-01-02] 가릴 수 있게 자료의 글을 대본 자리에 담음. 길이는 이미 봤고, 가리면 조금 달라지므로 다시 재지 않음
    def text_args(self, args:dict, text:str | None)->dict:
        made = {**args, "length_sec": 0}
        if text is not None:
            made.update(script=text, source="")
        return made

    def _source(self, args:dict)->str:
        return str(args.get("source") or "").strip().strip("[]")

    #------------------------------------------------------------------
    # 만들기 전 검사 => 승인을 묻기 전과 만들기 직전에 똑같이 쓴다
    # -out: (name:str = 저장할 이름, script = 대본, title:str = 자료 이름, error:str = '' 또는 거절하는 까닭)
    #------------------------------------------------------------------
    def _prepare(self, args:dict)->tuple[str, Script | None, str, str]:
        source, text, title = self._source(args), str(args.get("script") or "").strip(), ""
        # 1) 읽을 글
        if (source == "") == (text == ""):
            return "", None, "", "script(읽을 대본)와 source(자료 번호) 가운데 하나만 넣어야 합니다."
        if source != "":
            title, text, error = current_scope().source_texts.get(source, ("", "", "자료를 읽지 못했습니다."))
            if error != "":
                return "", None, "", error
        if str(args.get("voice") or "여자") not in VOICES:
            return "", None, "", f'voice 는 {" · ".join(VOICES)} 가운데 하나여야 합니다.'
        if str(args.get("speed") or "보통") not in SPEEDS:
            return "", None, "", f'speed 는 {" · ".join(SPEEDS)} 가운데 하나여야 합니다.'
        # 2) 길이 · 한국어인지
        max_chars = self.settings["max_chars"]
        if len(text) > max_chars:
            return "", None, "", (f'글이 {len(text):,}자라 너무 깁니다 ({max_chars:,}자까지). 만들지 말고, 요약해서 만들지 나눠서 만들지 사용자에게 물으세요.')
        letters = [letter for letter in text if letter.isalpha()]
        korean = [letter for letter in letters if "가" <= letter <= "힣"]
        if len(letters) == 0 or len(korean) * 2 < len(letters):
            return "", None, "", "한국어 글만 음성으로 만들 수 있습니다. 까닭을 사용자에게 알리세요."
        opening = OPENING if self.settings["spoken_notice"] else ""
        script = make_script(text=text, readings=self.readings, opening=opening)
        if len(script.pieces) == 0:
            return "", None, "", "읽을 글이 없습니다."
        # 3) 부탁한 길이
        error = self._length_error(args=args, text=text, script=script)
        if error != "":
            return "", None, "", error
        # 4) 이름 => 같은 이름이 있으면 번호를 붙임
        name, error = self.desk.clean_name(add_name_mark(str(args.get("file_name") or "")))
        if error != "":
            return "", None, "", error
        # 5) 한 질문에 하나
        if current_scope().audio_count >= 1:
            return "", None, "", "질문 하나에 음성은 하나만 만들 수 있습니다. 나머지는 다음 질문에서 부탁하라고 알리세요."
        return next_free_name(folder=self.output_dir, name=name), script, title, ""

    #------------------------------------------------------------------
    # 대본이 부탁한 길이와 다른지 => 모델은 자기가 쓴 글의 길이를 재지 못하므로 프로그램이 잼 (SC-005)
    # -in : args['length_sec'] = 60 (0 = 길이를 말하지 않음), text = 대본
    # -out: error:str = '' | 몇 자로 고쳐 쓰라는 말. 같은 대본이면 몇 번을 물어도 답이 같음
    #------------------------------------------------------------------
    def _length_error(self, args:dict, text:str, script:Script)->str:
        try:
            wanted = int(args.get("length_sec") or 0)
        except (TypeError, ValueError):
            return "length_sec 는 초로 적은 수여야 합니다."
        if wanted == 0 or self._source(args) != "":
            return ""
        if not 0 < wanted <= MAX_LENGTH_SEC:
            return f'length_sec 는 1 ~ {MAX_LENGTH_SEC} 이어야 합니다.'
        seconds = script.seconds() / SPEEDS[str(args.get("speed") or "보통")]
        if abs(seconds - wanted) <= wanted * LENGTH_GAP:
            return ""
        refused = current_scope().audio_refused
        if text not in refused:
            if len(refused) >= MAX_LENGTH_TRIES:
                return ""
            refused.append(text)
        chars = round(len(text) * wanted / seconds, -1)
        order = "덜 중요한 내용을 빼고" if seconds > wanted else "자료에 있는 내용을 더 넣어"
        ending = "" if seconds > wanted else " 자료에 더 넣을 내용이 없으면 지어내지 말고 length_sec 를 빼고 다시 부르세요."
        return f'대본이 {len(text):,}자, 약 {round(seconds)}초라 부탁한 {wanted}초와 다릅니다. {order} 약 {chars:,}자로 고쳐 써서 다시 부르세요.{ending}'

    #------------------------------------------------------------------
    # 승인받을 이유 => 읽을 글을 바꾼 뒤의 모양 그대로 보임 (FR-004). 만들 수 없는 호출이면 묻지 않음
    #------------------------------------------------------------------
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        name, script, title, error = self._prepare(args)
        if error != "":
            return ""
        speed = str(args.get("speed") or "보통")
        sound_sec = script.seconds() / SPEEDS[speed]
        spoken = script.spoken()
        lines = [f'새 음성: {nfc(os.path.join(self.output_dir, name))}',
                 f'길이 약 {time_words(sound_sec)} · 만드는 데 약 {time_words(script.seconds() * MADE_RATIO + LOAD_SEC)} · {args.get("voice") or "여자"} 목소리 · {speed} · AI 음성 표시 붙음']
        if title != "":
            lines.append(f'읽을 자료: {title}')
        lines += [f'알림: {note}' for note in script.notes]
        return "\n".join(lines) + f'\n\n읽을 글 ({len(spoken):,}자) — 숫자는 읽는 말로 바꾸었습니다\n{spoken}'

    def build_tools(self, context:BlockContext)->list:
        settings = context.settings
        self.settings = settings
        self.groups = context.groups
        self.desk = context.ports["audio_desk"]
        self.hearer = context.ports.get("audio_hearer")
        self.output_dir = self.desk.folder(settings.get("output_dir"))
        self.readings = settings.get("reading_words", {})
        self.speaker = Speaker(python=settings["python"], model_path=settings["model_path"], min_free_gb=settings["min_free_gb"],
                               timeout_sec=settings["timeout_sec"], notify=context.notify)

        @tool
        async def create_audio(file_name:str, script:str="", source:str="", voice:str="여자", speed:str="보통", length_sec:int=0)->str:
            """사용자가 글 · 문서 · 보고서를 음성 파일로 만들어 달라거나 소리로 읽어 달라고 할 때, 한국어로 읽은 음성 파일(m4a)을 저장한다. 문서를 그대로 읽을 때는 source, 요약해서 읽을 때는 script 를 쓴다.

            Args:
                file_name: 파일 이름만 (폴더와 확장자는 넣지 않는다). 예: 안전점검_보고서
                script: 요약이나 새로 쓴 글을 읽을 때, 소리 내어 읽을 대본 전체. source 와 함께 넣지 않는다. 짧은 존댓말 문장으로 쓰고 표 · 번호 목록 · 괄호는 쓰지 않는다. 숫자는 아라비아 숫자 그대로 쓴다.
                source: 문서를 처음부터 끝까지 그대로 읽을 때, 그 문서의 번호 하나. 요약해서 읽을 때는 비운다. 붙인 파일은 f_…, 회사 문서는 d_…. 글은 프로그램이 가져오므로 옮겨 적지 않는다.
                voice: 여자 | 남자
                speed: 느리게 | 보통 | 빠르게
                length_sec: 요약할 때 사용자가 말한 길이(초). 1분 30초면 90. 말하지 않았으면 120. 그대로 읽을 때는 0.
            """
            args = {"file_name": file_name, "script": script, "source": source, "voice": voice, "speed": speed, "length_sec": length_sec}
            await self.prepare_call(tool_name=TOOL_NAME, args=args)
            name, made_script, _, error = self._prepare(args)
            if error != "":
                return f'오류: {error}{NOT_SAVED_TEXT}'
            current_scope().audio_count += 1
            return await self._make(name=name, script=made_script, voice=settings["voice_male"] if voice == "남자" else settings["voice_female"],
                                    tempo=SPEEDS[speed], notify=context.notify)

        return [create_audio]

    #------------------------------------------------------------------
    # 만들어 저장 => 임시 폴더에서 만들므로 멈추거나 실패해도 저장 폴더에는 아무것도 남지 않음
    # -out: text:str = 모델에 돌려줄 글
    #------------------------------------------------------------------
    async def _make(self, name:str, script:Script, voice:str, tempo:float, notify)->str:
        start_time = time.monotonic()
        with private_temp_folder() as folder:
            try:
                # 1) 문단마다 소리 만들기
                pieces = {number: piece.spoken for number, piece in enumerate(script.pieces)}
                result = await self.speaker.speak(pieces=pieces, voice=voice, seconds=script.seconds(), folder=folder)
                # 2) 살펴보고 다른 문단만 한 번 다시
                problems, check_note = await self._check(script=script, voice=voice, folder=folder, notify=notify)
                for number in result.get("odd", []):
                    problems.setdefault(number, "길이가 글과 맞지 않음")
                # 3) 이어 붙여 저장
                notify("[음성] 파일로 만드는 중…")
                wav_path, out_path = os.path.join(folder, "all.wav"), os.path.join(folder, "all.m4a")
                starts, seconds = await asyncio.to_thread(join_pieces, [piece_path(folder, number) for number in pieces], wav_path, tempo)
                await make_m4a(ffmpeg=self.settings["ffmpeg"], wav_path=wav_path, out_path=out_path, tempo=tempo)
                path = await asyncio.to_thread(self._save, name, out_path)
            except SpeakError as e:
                return f'오류: {e}{NOT_SAVED_TEXT}'
            except OSError as e:
                return f'오류: 저장하지 못했습니다. {e.strerror}.{NOT_SAVED_TEXT}'
        # 4) 알리기
        current_scope().add_saved_file(path=path, text="", audio={"seconds": round(seconds, 1)})
        notify(f'[저장] {nfc(path)}')                    # 모델이 경로를 틀리게 말할 수 있어 프로그램이 직접 보여 줌
        text = (f'음성을 저장했습니다: {nfc(path)} (길이 {time_words(seconds)}, 만드는 데 {time_words(time.monotonic() - start_time)}). '
                "사용자에게 저장한 경로와 길이, AI 가 만든 음성이라는 것을 알려 주세요.")
        places = [f'{_clock(starts[number])} 쯤 ({problems[number]})' for number in sorted(problems)]
        if len(places) > 0:
            words = ", ".join(places[:MAX_LISTED]) + (f' 밖에 {len(places) - MAX_LISTED}곳' if len(places) > MAX_LISTED else "")
            notify(f'[음성] 들어 볼 곳: {words}')
            text += f' 잘못 읽었을 수 있어 들어 봐야 할 곳: {words}. 이것도 답에 적으세요.'
        return text + check_note

    # 저장 => 만드는 사이에 같은 이름이 생겼으면 다음 번호로
    def _save(self, name:str, out_path:str)->str:
        with open(out_path, "rb") as f:
            data = f.read()
        while True:
            try:
                return self.desk.save(self.output_dir, name, data)
            except FileExistsError:
                name = next_free_name(folder=self.output_dir, name=name)

    #------------------------------------------------------------------
    # 되받아 적어 살펴보기 (US3) => 다른 문단은 한 번 다시 만들고, 그래도 다르면 어디인지 알림
    # -out: (problems:dict = {조각 번호: 다른 점}, note:str = 모델에 돌려줄 글 뒤에 붙일 말)
    #------------------------------------------------------------------
    async def _check(self, script:Script, voice:str, folder:str, notify)->tuple[dict, str]:
        if self.hearer is None:
            return {}, ' 만든 소리를 확인하지는 않았으니, 쓰기 전에 들어 보라고 알리세요.'
        try:
            # 1) 모두 들어 봄
            problems:dict = {}
            total = len(script.pieces)
            for number, piece in enumerate(script.pieces):
                notify(f'[음성] 만든 소리를 살펴보는 중… ({number + 1}/{total} 문단)')
                problem = find_problem(piece=piece, heard=await self.hearer.hear(piece_path(folder, number)))
                if problem != "":
                    problems[number] = problem
            if len(problems) == 0:
                return {}, ""
            # 2) 다른 문단만 다시 만들어, 나아졌으면 바꿈
            again_folder = os.path.join(folder, "again")
            os.mkdir(again_folder)
            again = {number: script.pieces[number].spoken for number in problems}
            seconds = Script(pieces=[script.pieces[number] for number in problems]).seconds()
            await self.speaker.speak(pieces=again, voice=voice, seconds=seconds, folder=again_folder, seed=1)
            for number in list(problems):
                new_path = piece_path(again_folder, number)
                problem = find_problem(piece=script.pieces[number], heard=await self.hearer.hear(new_path))
                if problem == "":
                    os.replace(new_path, piece_path(folder, number))
                    del problems[number]
            return problems, ""
        except (HearError, SpeakError) as e:
            notify(f'[음성] 만든 소리를 살펴보지 못함: {e}')
            return {}, f' 만든 소리를 살펴보지 못했습니다 ({e}). 쓰기 전에 들어 보라고 알리세요.'


# 75.2 → '1:15'
def _clock(seconds:float)->str:
    return f'{int(seconds) // 60}:{int(seconds) % 60:02d}'
