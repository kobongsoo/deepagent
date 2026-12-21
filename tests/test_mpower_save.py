#----------------------------------------------------------------------
# 문서중앙화 저장 도구 시험 (커넥터의 MC-001) — 커넥터 없이 도구와 안내만
#----------------------------------------------------------------------
import io

from docx import Document
from langchain_core.messages import HumanMessage, ToolMessage

from da_agent.guard import _with_write_notice
from da_app.app import _write_file
from da_app.registry import load_blocks
from da_adapters.mpower_link import ConnectorLink

SETTINGS = {"enabled": ["mpower_save"], "mpower_save": {"block": "da_tool_mpower.save_block:MpowerSaveBlock"}}


class FakeSaver:
    def __init__(self):
        self.calls:list = []

    async def save_new(self, folder, name, data):
        self.calls.append((folder, name, data))
        return "저장했습니다"


def make_tool():
    saver = FakeSaver()
    loaded = load_blocks(tools_config=SETTINGS, ports={"mpower_saver": saver, "file_writer": _write_file}, groups=[], index_groups=[],
                         notify=print)[0]
    return saver, loaded


async def test_tool_makes_the_file():
    saver, loaded = make_tool()
    save = loaded.tools[0]
    await save.ainvoke({"file_name": "정리", "content": "# 출장비\n\n한도는 **5만원**"})
    await save.ainvoke({"file_name": "정리.md", "content": "글 [m_605694cf13de6bd5]\r\n둘째", "folder": "내 폴더/보고"})
    folder, name, data = saver.calls[0]
    assert (folder, name) == ("내 폴더", "정리.docx")
    assert [paragraph.text for paragraph in Document(io.BytesIO(data)).paragraphs] == ["출장비", "한도는 5만원"]
    assert saver.calls[1] == ("내 폴더/보고", "정리.md", "글\n둘째\n".encode())
    assert (await save.ainvoke({"file_name": "a", "content": "제어\x00"})).startswith("오류:") and len(saver.calls) == 2


# 외부에 쓰는 도구로 표시하고, 하위 에이전트에는 주지 않음
def test_tool_is_marked():
    _, loaded = make_tool()
    spec = loaded.info.tools[0]
    assert spec.side_effect == "external" and not spec.for_subagents and spec.outside_time_budget


def test_scopes_are_read_as_words():
    token = {"access_token": "a", "refresh_token": "b"}
    for scope, can_index, can_save in [(None, False, False), ("index", True, False), ("save", False, True), ("index save", True, True), ("indexsave", False, False)]:
        keys = ConnectorLink._keys_of(client_id="c", token={**token, "scope": scope})
        assert (keys["can_index"], keys["can_save"]) == (can_index, can_save)


# 검색만 되풀이할 때의 안내가 맞는 저장 도구를 가리킴
def test_write_notice_names_the_right_tool():
    def notice(question, names):
        messages = [HumanMessage(question)] + [ToolMessage("없음", name="search_docs", tool_call_id=str(no)) for no in range(3)]
        return _with_write_notice(messages=messages, tool_names=names)[-1].content
    both = ["create_document", "mpower_save"]
    assert "mpower_save" in notice("안내문을 써서 내문서에 저장해줘", both) and "create_document" not in notice("안내문을 써서 내문서에 저장해줘", both)
    assert "create_document" in notice("안내문을 써서 파일로 저장해줘", both)
    assert notice("안내문을 써서 파일로 저장해줘", ["mpower_save"]) == "없음"
