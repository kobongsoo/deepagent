#----------------------------------------------------------------------
# 터미널의 recipe make 시험 (DA-044)
# - 실행 : .venv/bin/python -m pytest -q tests/test_recipe_make_cli.py
#----------------------------------------------------------------------
import asyncio

import da_app.recipe_make_cli as make_cli


# 단계마다 어느 이벤트 루프에서 돌았는지만 적는 가짜 흐름
class LoopMaker:
    loops:list = []

    def __init__(self, config, notify):
        self.stage, self.error, self.folder, self.opinion = "idle", "", "", ""
        self.questions = [{"id": "topics", "text": "주제?", "value": ""}]
        self.run_records:list = []

    async def start(self, text, outline):
        self.loops.append(asyncio.get_running_loop())
        self.stage = "asking"

    async def answer(self, answers):
        self.loops.append(asyncio.get_running_loop())
        self.stage = "review"

    async def test(self):
        self.loops.append(asyncio.get_running_loop())
        self.stage = "passed"


# 모델 연결은 처음 쓴 루프에 묶이므로 묻기 · 쓰기 · 시험이 모두 같은 루프에서 돌아야 함
def test_all_steps_share_one_loop(monkeypatch):
    LoopMaker.loops = []
    monkeypatch.setattr(make_cli, "RecipeMaker", LoopMaker)
    monkeypatch.setattr(make_cli, "check_maker_enabled", lambda config: None)
    monkeypatch.setattr(make_cli, "_show_draft", lambda maker: None)
    monkeypatch.setattr(make_cli, "_finish", lambda maker: 0)
    monkeypatch.setattr(make_cli, "_read_line", lambda prompt: "y")
    assert make_cli.run_make(config={}, text="출장 보고 초안 레시피", template="", recorder=None) == 0
    assert len(LoopMaker.loops) == 3 and len(set(map(id, LoopMaker.loops))) == 1
