#----------------------------------------------------------------------
# 녹음 파일 → 시각이 붙은 글 (DA-047 US1)
# - 1) 처리 프로그램(UNI-INDEX 의 uni_av_worker.py + ffmpeg)이 조용한 곳에서 28초씩 자르고  2) 조각마다 받아쓰기 서버에 물음
#   => 길게 보내면 모델이 문장을 건너뛸 때가 있어 짧게 자름. 조각 사이에 '말로 입력하기' 가 끼어들 수도 있음
# - 자른 조각은 끝 · 실패 · 멈춤 모두에서 지운다. 원래 파일은 부른 쪽(da_app.web.recordings)이 지움
#
# 호출 예시
# listener = Listener(settings=settings)        # [web.recording] 을 읽은 값
# transcript = await listener.listen(path='/임시/u_1.m4a', on_progress=lambda done_ms, total_ms: None)
#----------------------------------------------------------------------
import asyncio
import json
import os
import shutil
import tempfile
from typing import Callable

import httpx

from .hearing import MIN_LOGPROB, QUIET_LEVEL, halve_wav, is_thanks, measure_wav, text_of
from .spoken import write_numbers
from .transcript import Line, Transcript, clock_text

__all__ = ["ListenError", "Listener", "RECORDING_EXTENSIONS", "TEMP_PREFIX"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
RECORDING_EXTENSIONS = [".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".opus", ".wma", ".amr"]
TEMP_PREFIX = "deepagent-rec-"      # 임시 폴더 이름의 앞글자 => 웹을 켤 때 이 이름의 오래된 폴더만 치움
SPLIT_TIMEOUT_SEC = 600             # 자르는 시간 상한 (2시간 녹음이 1분 안쪽)
KILL_WAIT_SEC = 5
RETRY_WAIT_SEC = 2                  # 받아쓰기 서버가 답하지 않으면 이만큼 쉬고 한 번 더
SPEECH_LEVEL = 0.01                 # 이만큼 큰 소리가 있는데 글이 없으면 나눠서 다시 들어 봄 (평소 말소리는 0.02 이상)
MIN_HALVE_SEC = 12                  # 이보다 짧은 소리는 더 나누지 않음
MIN_GAP_MS = 60_000                 # 말소리 없는 곳이 이보다 길게 이어지면 화면에 알림
MAX_SAME_LINES = 3                  # 같은 글이 이보다 많이 이어지면 모델이 되풀이한 것 => 나머지는 버림


# 화면에 그대로 보일 까닭
class ListenError(Exception):
    pass


class Listener:

    # -in : settings = {'worker_python', 'worker', 'ffmpeg', 'url', 'model', 'language', 'max_min', 'piece_timeout_sec'}
    # -option : transport = 시험용 가짜 받아쓰기 서버 (httpx.MockTransport), retry_wait_sec = 다시 물을 때까지 쉬는 시간
    def __init__(self, settings:dict, transport=None, retry_wait_sec:float=RETRY_WAIT_SEC):
        self.settings = settings
        self.transport = transport
        self.retry_wait_sec = retry_wait_sec

    #------------------------------------------------------------------
    # 녹음 하나 받아쓰기
    # -in : path = 녹음 파일, on_progress(받아쓴 시각 ms, 전체 ms) = 진행 알림
    # -out: Transcript (쓸 수 없으면 ListenError. 반쪽만 받아쓴 글은 돌려주지 않음)
    #------------------------------------------------------------------
    async def listen(self, path:str, on_progress:Callable[[int, int], None])->Transcript:
        folder = tempfile.mkdtemp(prefix=TEMP_PREFIX)
        try:
            # 1) 자르기
            result = await self._split(path=path, folder=folder)
            pieces, duration_ms = result["audio"], int(result["duration_ms"])
            if result.get("kind") == "video":
                raise ListenError("동영상은 받지 않습니다. 소리만 따로 저장해 붙여 주세요")
            if duration_ms > self.settings["max_min"] * 60_000:
                raise ListenError(f'녹음이 너무 깁니다 ({duration_ms // 60_000}분, 상한 {self.settings["max_min"]:g}분). 나눠서 붙여 주세요')
            transcript = Transcript(duration_ms=duration_ms, warnings=[str(text) for text in result.get("warnings", [])])
            on_progress(0, duration_ms)

            # 2) 조각마다 받아쓰기
            # trust_env=False => 회사 프록시 설정이 있어도 소리가 그쪽으로 가지 않게
            async with httpx.AsyncClient(timeout=self.settings["piece_timeout_sec"], trust_env=False, transport=self.transport) as client:
                for number, piece in enumerate(pieces):
                    piece_path = os.path.join(folder, os.path.basename(piece["file"]))
                    transcript.lines += await self._hear_piece(client=client, path=piece_path, start_ms=int(piece["start_ms"]))
                    os.remove(piece_path)
                    done_ms = int(pieces[number + 1]["start_ms"]) if number + 1 < len(pieces) else duration_ms
                    on_progress(done_ms, duration_ms)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

        # 3) 다듬기
        transcript.lines = _drop_repeated(transcript.lines)
        if len(transcript.lines) == 0:
            raise ListenError("말소리를 알아듣지 못했습니다. 녹음에 말소리가 있는지 들어 봐 주세요")
        transcript.warnings += _silent_warnings(lines=transcript.lines, duration_ms=duration_ms)
        return transcript

    # 처리 프로그램 돌리기 -out: result.json 의 값
    async def _split(self, path:str, folder:str)->dict:
        command = [self.settings["worker_python"], self.settings["worker"], "--input", path, "--out-dir", folder, "--ffmpeg", self.settings["ffmpeg"]]
        try:
            process = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                                                           stderr=asyncio.subprocess.DEVNULL)
        except OSError as e:
            raise ListenError(f'녹음을 푸는 프로그램을 실행할 수 없습니다 ({e.strerror})') from None
        try:
            await asyncio.wait_for(process.wait(), timeout=SPLIT_TIMEOUT_SEC)
        except TimeoutError:
            raise ListenError("녹음을 푸는 데 너무 오래 걸려 그만두었습니다") from None
        finally:
            if process.returncode is None:                      # 시간 초과 · 멈춤 => 내가 띄운 것만 끝냄
                process.kill()
                try:
                    await asyncio.wait_for(process.wait(), timeout=KILL_WAIT_SEC)
                except TimeoutError:
                    pass
        try:
            with open(os.path.join(folder, "result.json"), encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, ValueError):
            raise ListenError("녹음 파일을 열 수 없습니다 (깨졌거나 녹음이 아닌 파일)") from None
        if result.get("error") or "audio" not in result:
            raise ListenError("녹음 파일을 열 수 없습니다 (깨졌거나 녹음이 아닌 파일)")
        return result

    #------------------------------------------------------------------
    # 조각 하나 받아쓰기 -out: [Line] (말소리가 없으면 [])
    #------------------------------------------------------------------
    async def _hear_piece(self, client:httpx.AsyncClient, path:str, start_ms:int)->list[Line]:
        data = await asyncio.to_thread(_read_bytes, path)
        return await self._hear_sound(client=client, data=data, start_ms=start_ms, is_again=False)

    #------------------------------------------------------------------
    # 소리 하나 받아쓰기 => 말소리가 있는데 글이 없으면 반으로 나눠 다시 들음
    # 왜 : 앞 11초가 조용하고 뒤에만 말이 있는 조각을 모델이 통째로 '다음 주에 계속 됩니다' 라고 지어내, 진짜 말 13초가 함께 버려졌음
    #      (2026-12-10 실제 회의 녹음에서 확인. 나눠 들으니 말이 돌아옴)
    # -in : is_again = 나눠서 다시 듣는 중인지
    #------------------------------------------------------------------
    async def _hear_sound(self, client:httpx.AsyncClient, data:bytes, start_ms:int, is_again:bool)->list[Line]:
        seconds, loudest, is_steady = await asyncio.to_thread(measure_wav, data)
        if loudest < QUIET_LEVEL:
            return []
        answer = await self._ask(client=client, data=data)
        text = text_of(answer, is_steady=is_steady)
        if is_again and is_thanks(text):                        # 조용한 반쪽에서 나온 인사말은 지어낸 것
            return []
        if text == "":
            if is_steady or loudest < SPEECH_LEVEL or seconds < MIN_HALVE_SEC:
                return []
            found:list = []
            for offset_sec, half in await asyncio.to_thread(halve_wav, data):
                found += await self._hear_sound(client=client, data=half, start_ms=start_ms + int(offset_sec * 1000), is_again=True)
            return found
        lines:list = []
        for segment in answer.get("segments") or []:            # 문장마다 시각이 있음
            words = write_numbers(" ".join(str(segment.get("text", "")).split()))
            if words == "":
                continue
            offset_sec = min(max(float(segment.get("start") or 0), 0), seconds)
            lines.append(Line(start_ms=start_ms + int(offset_sec * 1000), text=words, is_unsure=segment.get("avg_logprob", 0.0) < MIN_LOGPROB))
        if len(lines) == 0:                                     # 문장을 나눠 주지 않는 서버
            lines.append(Line(start_ms=start_ms, text=write_numbers(text)))
        return lines

    # 서버에 묻기 (연결이 안 되면 잠깐 쉬고 한 번 더) -out: 서버의 답
    async def _ask(self, client:httpx.AsyncClient, data:bytes)->dict:
        fields = {"model": self.settings["model"], "language": self.settings["language"], "response_format": "verbose_json"}
        reason = ""
        for attempt in range(2):
            if attempt > 0:
                await asyncio.sleep(self.retry_wait_sec)
            try:
                response = await client.post(self.settings["url"], data=fields, files={"file": ("piece.wav", data, "audio/wav")})
            except httpx.TimeoutException:
                reason = "받아쓰기가 너무 오래 걸려 그만두었습니다"
                continue
            except httpx.HTTPError:
                reason = "받아쓰기 서버가 꺼져 있습니다. 서버를 켠 뒤 다시 붙여 주세요"
                continue
            if response.status_code != 200:
                reason = f'받아쓰기 서버가 글로 바꾸지 못했습니다 (응답 {response.status_code})'
                continue
            try:
                answer = response.json()
            except ValueError:
                answer = None
            if isinstance(answer, dict):
                return answer
            reason = "받아쓰기 서버의 답을 읽을 수 없습니다"
        raise ListenError(reason)


def _read_bytes(path:str)->bytes:
    with open(path, "rb") as f:
        return f.read()


# 같은 글이 줄줄이 이어지는 것 줄이기 (모델이 한 말을 되풀이할 때가 있음)
def _drop_repeated(lines:list[Line])->list[Line]:
    kept:list = []
    same_count = 0
    for line in lines:
        is_same = len(kept) > 0 and kept[-1].text == line.text
        same_count = same_count + 1 if is_same else 1
        if same_count <= MAX_SAME_LINES:
            kept.append(line)
    return kept


# 말소리 없는 곳이 길게 이어진 시간대 알림 (FR-007)
def _silent_warnings(lines:list[Line], duration_ms:int)->list[str]:
    warnings:list = []
    starts = [line.start_ms for line in lines] + [duration_ms]
    before = 0
    for start_ms in starts:
        if start_ms - before >= MIN_GAP_MS:
            warnings.append(f'{clock_text(before)} ~ {clock_text(start_ms)} 에는 알아들은 말이 없습니다')
        before = start_ms
    return warnings
