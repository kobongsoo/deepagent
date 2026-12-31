#----------------------------------------------------------------------
# 레시피 만들기 시험에 함께 쓰는 가짜들 (DA-044) — 모델 · 시험 실행을 바꿔 끼움
#----------------------------------------------------------------------
import json
import os

from langchain_core.messages import AIMessage

from da_app.recipes.maker.criteria import OutputFile, TrialRun
from da_core import AgentResult, ToolCallRecord

IDEA = {"name": "출장결과보고초안", "description": "출장 결과보고 초안을 만든다", "makes_file": True, "impossible": "", "items": ["목적", "결과"],
        "absent_topic": "남극 기지 방문"}
STEPS = "1. search_docs 로 찾는다.\n2. get_document 로 읽는다.\n3. create_document 로 저장한다."
ANSWERS = {"headings": "목적, 결과", "topics": "부산 지사 점검, 광주 전시회", "absent": "남극 기지 방문"}


# 정한 답을 차례로 내는 모델 => seen 에 받은 글을 모음
class FakeModel:
    def __init__(self, *replies):
        self.replies = [json.dumps(reply, ensure_ascii=False) if isinstance(reply, (dict, list)) else reply for reply in replies]
        self.seen:list = []

    def _next(self, messages)->str:
        self.seen.append("\n".join(message.content for message in messages))
        return self.replies.pop(0)

    async def ainvoke(self, messages):
        return AIMessage(content=self._next(messages))

    async def astream(self, messages):
        for line in self._next(messages).splitlines(keepends=True):
            yield AIMessage(content=line)


# 표본을 돌리는 척 => behave(recipe, sample) 이 결과물 글을 줌 (None 이면 '없다' 고 답함)
class FakeRun:
    def __init__(self, behave):
        self.behave = behave
        self.calls:list = []                                # [(단계 글, 주제), …]

    async def __call__(self, config, recipe, sample, folder, notify, model_slots=None):
        self.calls.append((recipe.steps, sample.text))
        os.makedirs(folder, exist_ok=True)
        text = self.behave(recipe, sample)
        tools = [ToolCallRecord(name="search_docs")]
        result = AgentResult(run_id="r", answer="저장했습니다", status="ok")
        if text is None:
            return TrialRun(sample=sample, answer="문서에서 찾지 못했습니다", tool_calls=tools, result=result,
                            evidence_seen=0 if sample.role == "absent" else 1)
        name = "결과" + (os.path.splitext(recipe.form_path)[1] or ".md")
        args = {"template": "양식", "content": "## 제목\n가\n## 결과\n나"} if recipe.form_path != "" else {}
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return TrialRun(sample=sample, answer="저장했습니다", files=[OutputFile(name=name, path=path, text=text)], evidence_seen=1,
                        tool_calls=tools + [ToolCallRecord(name="create_document", args=args)], source_texts=["비용은 5만원"], elapsed_sec=1.0, result=result)


GOOD = "## 목적\n점검\n## 결과\n비용은 5만원"


def good_behave(recipe, sample):
    return None if sample.role == "absent" else GOOD


def maker_config(tmp_path, **make)->dict:
    read_root = tmp_path / "문서"
    read_root.mkdir(exist_ok=True)
    return {"recipes": {"dirs": [str(tmp_path / "레시피")], "make": {"enabled": True, "template_dir": str(tmp_path / "템플릿"), **make}}, "agent": {},
            "trace": {"dir": str(tmp_path / "logs")}, "llm": {"base_url": "http://127.0.0.1:9/v1", "model": "m", "concurrency": 2},
            "tools": {"enabled": ["rag", "create"], "rag": {"block": "da_tool_rag:RagToolBlock"},
                      "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "저장"), "extensions": [".md", ".docx", ".hwpx"]},
                      "read": {"block": "da_tool_document:ReadToolBlock", "read_roots": [str(read_root)]}}}
