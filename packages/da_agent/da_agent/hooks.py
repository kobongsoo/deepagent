#----------------------------------------------------------------------
# 도구 호출에 맞는 훅을 골라 차례로 돌리고 판정을 합치기 (DA-037)
# - 부르는 곳 : guard.py (모델 응답 직후에 미리, 빠진 호출은 도구가 돌기 직전에)
# - 훅에는 send_args 에 적힌 인자의 값만 간다. 나머지는 인자 이름만
#
# 호출 예시
# gate = HookGate(specs=specs, runner=HookRunner(folder='/…/deepagent'), max_arg_chars=20000, notify=print)
# result = await gate.decide(spec=tool_spec, args={'file_name': '메모.docx'}, agent='main', scope=scope, provenance={}, read_only=False, recipe='')
#----------------------------------------------------------------------
import json
import time
from typing import Callable

from da_core import HOOK_LINE_START, HookResult, HookSpec, RunScope, ToolSpec, approval_key, merge_verdicts

__all__ = ["HookGate", "hook_key", "hook_refused_text"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
INPUT_VERSION = 1                                       # 훅 입력 JSON 의 판 (칸을 빼거나 뜻을 바꾸면 올림)
TIMEOUTS_TO_WARN = 3                                    # 이만큼 이어서 시간을 넘기면 관리자에게 알리라고 함


# 판정을 적어 둘 열쇠 => 호출 번호만 쓰면, 번호를 다시 쓰는 서버에서 다른 인자의 앞 판정이 쓰일 수 있음
def hook_key(tool_call:dict)->str:
    return f'{tool_call.get("id")}|{approval_key(name=tool_call["name"], args=tool_call.get("args") or {})}'


# 모델에 돌려줄 글 -in : text = 'dlp_check: 주민번호 포함'
def hook_refused_text(text:str)->str:
    return (f'오류: 관리자가 정한 검사가 거부해 실행하지 않았습니다. 까닭 — {text}. '
            '같은 값으로 다시 시도하지 말고, 했다고 말하지 말고, 이 까닭을 사용자에게 알리세요.')


class HookGate:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : specs = 설정에 적힌 차례의 훅들, runner = HookRunner (run(spec, payload) → HookVerdict), max_arg_chars = 값 하나의 글자 수 상한
    #------------------------------------------------------------------
    def __init__(self, specs:list[HookSpec], runner, max_arg_chars:int, notify:Callable[[str], None]):
        assert runner is not None, f'runner is empty'
        self.specs = specs
        self.runner = runner
        self.max_arg_chars = max_arg_chars
        self.notify = notify
        self.timeouts:dict[str, int] = {}               # 훅 이름 → 이어서 시간을 넘긴 수

    def is_for(self, tool_name:str)->bool:
        return any(spec.is_for(tool_name) for spec in self.specs)

    #------------------------------------------------------------------
    # 도구 호출 하나 판정 => 거부가 나오면 뒤의 훅은 돌리지 않음
    # -in : spec = 도구 규격, args = 도구 인자, provenance = 인자 이름 → 출처 {'file_name': 'user'} (값 없음, DA-023)
    #------------------------------------------------------------------
    async def decide(self, spec:ToolSpec, args:dict, agent:str, scope:RunScope, provenance:dict, read_only:bool, recipe:str)->HookResult:
        verdicts:list = []
        start_time = time.monotonic()
        scope.long_running += 1                         # 기다린 시간은 질문의 시간 상한에서 뺌
        try:
            for hook in self.specs:
                if not hook.is_for(spec.name):
                    continue
                sent, truncated = self._pick_args(args=args, names=hook.send_args)
                payload = {"v": INPUT_VERSION, "event": "pre_tool", "tool": spec.name, "side_effect": spec.side_effect, "agent": agent,
                           "run_id": scope.run_id, "read_only": read_only, "recipe": recipe, "arg_names": sorted(args), "args": sent,
                           "truncated": truncated, "provenance": provenance}
                verdict = await self.runner.run(spec=hook, payload=payload)
                verdicts.append(verdict)
                self._count_timeouts(verdict)
                if merge_verdicts([verdict]).final == "deny":
                    break
        finally:
            scope.long_running -= 1
            scope.excluded_sec += time.monotonic() - start_time
        return merge_verdicts(verdicts)

    # 보낼 값 고르기 -out: ({'content': '…'}, ['content'] = 자른 인자 이름)
    def _pick_args(self, args:dict, names:list[str])->tuple[dict, list[str]]:
        sent:dict = {}
        truncated:list = []
        for name in names:
            if name not in args:
                continue
            value = args[name]
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            if len(text) > self.max_arg_chars:
                value = text[:self.max_arg_chars]
                truncated.append(name)
            sent[name] = value
        return sent, truncated

    # 이어서 시간을 넘기면 알림 (끄지는 않음)
    def _count_timeouts(self, verdict):
        if verdict.decision != "timeout":
            self.timeouts[verdict.name] = 0
            return
        self.timeouts[verdict.name] = self.timeouts.get(verdict.name, 0) + 1
        if self.timeouts[verdict.name] == TIMEOUTS_TO_WARN:
            self.notify(f'{HOOK_LINE_START}{verdict.name} 응답이 {TIMEOUTS_TO_WARN}번 이어서 없습니다 — 관리자에게 알리세요')
