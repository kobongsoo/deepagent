#----------------------------------------------------------------------
# 만들어지는 답을 터미널에 이어 찍기 (DA-019)
# - 터미널에서 사람이 볼 때만 쓴다 (--json · 파이프 · 파일로 넘긴 출력은 지금처럼 끝난 뒤 한 번에)
# - 이미 찍은 글이 답이 아니게 되면 지우지 않고 알린다 => 줄 수를 세어 지우면 창 크기 · 스크롤에 따라 엉뚱한 줄이 지워질 수 있음
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# printer = AnswerPrinter(output=sys.stdout)
# result = runner.run(agent.ask(question='숙박비 한도는?', stream=printer.stream))
# _print_answer(result=result, as_json=False, printer=printer)
#--------------------------------------------------------------------------------
from da_agent import AnswerStream

__all__ = ["AnswerPrinter", "DROPPED_NOTICE", "STOPPED_NOTICE"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DROPPED_NOTICE = "[위 글은 답이 아닙니다 — 이어서 답을 찾습니다]"
STOPPED_NOTICE = "[위 글은 쓰다 만 것이라 답으로 남지 않습니다]"


class AnswerPrinter:

    # -in : output = 글을 찍을 곳 => 도는 동안 sys.stdout 이 stderr 로 바뀌므로 미리 받아 둠
    def __init__(self, output):
        self.output = output
        self.stream = AnswerStream(emit=self._emit)

    # AnswerStream 이 부름 -in : kind = 'delta' | 'reset', text = 이어 쓸 글
    def _emit(self, kind:str, text:str):
        if kind == "delta":
            self._write(text)
        else:
            self._write(f'\n{DROPPED_NOTICE}\n\n')

    def _write(self, text:str):
        self.output.write(text)
        self.output.flush()                             # 줄이 끝나지 않아도 바로 보이게

    # 답을 다 찍었는지 -out: bool (아니면 부르는 쪽이 답을 찍음)
    def finish(self, answer:str)->bool:
        if answer == "" or self.stream.shown != answer:
            return False
        self._write("\n")
        return True

    # 답하는 중에 멈춤 => 찍은 글이 있으면 답이 아니라고 알림
    def stopped(self):
        if self.stream.shown != "":
            self._write(f'\n{STOPPED_NOTICE}\n')
