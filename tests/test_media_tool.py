#----------------------------------------------------------------------
# 도면 · 사진 찾기 도구 시험 (UI-001 2단계) — 찾는 일은 가짜, 설정 · 권한 · 글 모양을 봄
# => 라이브러리 자체의 시험은 UNI-INDEX/bindings/python/tests/test_media.py 에 있다
#----------------------------------------------------------------------
import asyncio
import os

import pytest

from da_app.app import App
from da_app.config import av_settings, load_config, media_settings
from da_core import RUN_SCOPE, BlockContext, ConfigError, Evidence, FileIndexState, MediaHit, MediaResult, PortError, RunScope, SearchHit, SimilarResult, canonical_path, time_range
from da_tool_document import MediaToolBlock


class FakeSearch:

    def __init__(self):
        self.state = "none"
        self.similar = SimilarResult(hits=[])
        self.media = MediaResult()
        self.error = None
        self.calls:list = []

    async def check_file(self, path, content_hash, groups):
        return FileIndexState(state=self.state)

    async def find_media(self, query, top_k, groups):
        self.calls.append((query, top_k, groups))
        if self.error is not None:
            raise self.error
        return self.media

    async def find_similar(self, path, top_k, groups, kinds=None):
        self.calls.append((path, top_k, groups, kinds))
        if self.error is not None:
            raise self.error
        return self.similar


@pytest.fixture
def search():
    return FakeSearch()


@pytest.fixture
def tools(search, tmp_path):
    folder = tmp_path / "문서"
    folder.mkdir()
    (folder / "사진.png").write_bytes(b"png")
    (tmp_path / "밖.png").write_bytes(b"png")
    block = MediaToolBlock()
    context = BlockContext(settings={"read_roots": [str(folder)], "extensions": [".png", ".dxf"], "top_k": 2},
                           ports={"doc_parser": None, "doc_search": search, "media_search": search}, groups=["all"],
                           index_groups=["all"], notify=lambda text: None)
    return {tool.name: tool for tool in block.build_tools(context)}


def run(tool, **arguments)->str:
    return asyncio.run(tool.ainvoke(arguments))


def hit(number:int, path:str="/문서/펌프.dxf", score:float=0.91)->MediaHit:
    return MediaHit(doc_id=f'd_{number}', title=f'도면{number}', path=path, kind="cad", format="dxf", score=score)


def test_find_media_shows_two_lists(tools, search):
    search.media = MediaResult(hits=[SearchHit(chunk_id="d_1:0", doc_id="d_1", title="펌프", text="도면번호: P-22"),
                                     SearchHit(chunk_id="d_1:1", doc_id="d_1", title="펌프", text="같은 파일의 다른 조각")],
                               media_hits=[hit(2)])
    text = run(tools["find_media"], query="펌프 도면")
    assert "적힌 글자 · 말한 내용" in text and "도면번호: P-22" in text and "같은 파일의" not in text
    assert "생김새로" in text and "[d_2] 도면2 (도면 · dxf) 비슷한 정도 0.91" in text
    assert search.calls == [("펌프 도면", 2, ["all"])]
    search.error = PortError("embed", "서버 꺼짐")
    assert run(tools["find_media"], query="펌프").startswith("오류")


# [bong][2026-12-24] 녹음 · 동영상은 같은 파일이라도 자리마다, 시간과 함께 (UI-001 3단계)
def test_find_media_shows_time(tools, search):
    search.media = MediaResult(hits=[SearchHit(chunk_id="d_1:0", doc_id="d_1", title="회의", text="배관 누수", start_ms=200000, end_ms=230000),
                                     SearchHit(chunk_id="d_1:3", doc_id="d_1", title="회의", text="배관 교체 날짜", start_ms=3700000, end_ms=3720000)],
                               media_hits=[MediaHit(doc_id="d_2", title="현장", path="/문서/현장.mp4", kind="video", format="mp4", score=0.5, start_ms=5000, end_ms=9000)])
    text = run(tools["find_media"], query="배관 누수")
    assert "[d_1] 회의 · 3분 20초 ~ 3분 50초" in text and "1시간 1분 40초 ~ 1시간 2분 0초" in text and "말하거나 적힌 글" in text
    assert "[d_2] 현장 (동영상 · mp4) 0분 5초 ~ 0분 9초 장면" in text


# [bong][2026-12-29] 찾은 시간이 근거에 남음 => 채팅의 근거 칸이 그 장면을 보임 (DA-024 FR-027)
async def test_found_time_is_kept(tools, search):
    video = MediaHit(doc_id="d_2", title="현장", path="/문서/현장.mp4", kind="video", format="mp4", score=0.5, start_ms=5000, end_ms=9000)
    search.media = MediaResult(hits=[SearchHit(chunk_id="d_2:0", doc_id="d_2", title="현장", text="이름"),
                                     SearchHit(chunk_id="d_1:3", doc_id="d_1", title="회의", text="배관", start_ms=3000, end_ms=4000)],
                               media_hits=[video, video.model_copy(update={"start_ms": 70000, "end_ms": 90000}), hit(3)])
    scope = RunScope()
    token = RUN_SCOPE.set(scope)
    try:
        await tools["find_media"].ainvoke({"query": "배관"})
    finally:
        RUN_SCOPE.reset(token)
    assert {(row.doc_id, row.found_ms) for row in scope.evidence} == {("d_1", 3000), ("d_2", 5000), ("d_3", None)}     # 가장 앞의 것, 이름으로 찾은 줄에도
    assert "found_ms" not in Evidence(doc_id="d_3").model_dump() and Evidence(doc_id="d_2", found_ms=0).model_dump()["found_ms"] == 0


def test_time_range():
    assert time_range(None, None) == "" and time_range(61000, None) == "1분 1초"


def test_find_similar_drops_question_file(tools, search, tmp_path):
    question = canonical_path(str(tmp_path / "문서" / "사진.png"))
    search.similar = SimilarResult(hits=[hit(1, path=question, score=1.0), hit(2), hit(3)])
    text = run(tools["find_similar"], path="사진.png", only_drawings=True)
    assert "d_1" not in text and "[d_2]" in text and "[d_3]" in text and "단정하지 말고" in text
    assert search.calls[0][1:] == (3, ["all"], ["cad", "cad3d"])      # [bong][2026-12-24] 3D 도 함께


# [bong][2026-12-24] 3D 캐드는 따로 된 목록으로 (UI-001 4단계)
def test_models_are_shown_apart(tools, search, tmp_path):
    path = tmp_path / "문서" / "부품.dxf"
    path.write_text("x", encoding="utf-8")
    question = canonical_path(str(path))
    model = hit(4, path="/문서/감속기.stp").model_copy(update={"title": "감속기", "kind": "cad3d", "format": "stp"})
    search.similar = SimilarResult(hits=[hit(2)], model_hits=[hit(1, path=question, score=1.0), model])
    text = run(tools["find_similar"], path="부품.dxf", only_drawings=True)
    flat, models = text.split("■ 생김새가 가까운 3D 캐드")
    assert "[d_2]" in flat and "감속기 (3D 캐드 · stp)" in models and "[d_1]" not in text
    search.similar = SimilarResult(hits=[], model_hits=[model])
    assert "[d_4]" in run(tools["find_similar"], path="부품.dxf")
    search.media = MediaResult(model_hits=[model])
    assert "[d_4] 감속기 (3D 캐드 · stp)" in run(tools["find_media"], query="감속기")


def test_find_similar_keeps_read_rules(tools, search, tmp_path):
    assert run(tools["find_similar"], path=str(tmp_path / "밖.png")).startswith("오류")
    search.state = "forbidden"
    assert "권한이 없다고" in run(tools["find_similar"], path="사진.png")
    search.state = "error"
    assert run(tools["find_similar"], path="사진.png").startswith("오류")
    assert search.calls == []                       # 허락되지 않은 파일은 라이브러리로 넘기지 않음
    search.state = "none"
    assert "인덱싱하라고" in run(tools["find_similar"], path="사진.png")
    search.similar = SimilarResult(status="degraded", degraded=["stale_media"])
    assert "다시 색인" in run(tools["find_similar"], path="사진.png")


#----------------------------------------------------------------------
# 설정
#----------------------------------------------------------------------
def write_config(tmp_path, extra:str)->str:
    folder = tmp_path / "config"
    folder.mkdir()
    default = load_config.__globals__["DEFAULT_CONFIG_PATH"]
    with open(default, encoding="utf-8") as f:
        (folder / "config.toml").write_text(f.read(), encoding="utf-8")
    (folder / "config.local.toml").write_text(extra, encoding="utf-8")
    return str(folder / "config.toml")


def test_tool_is_hidden_by_default(tmp_path):
    config = load_config(path=write_config(tmp_path, ""), policy_path="")
    assert "media" not in config["tools"]["enabled"] and media_settings(config) is None


def test_tool_turns_on_with_media(tmp_path):
    extra = '[store]\nbackend = "uni"\n[store.uni.media]\nenabled = true\n[tools.read]\nread_roots = ["' + str(tmp_path) + '"]\n'
    config = load_config(path=write_config(tmp_path, extra), policy_path="")
    assert "media" in config["tools"]["enabled"] and config["tools"]["media"]["read_roots"] == [str(tmp_path)]
    assert os.path.isabs(config["store"]["uni"]["media"]["worker"]) and config["store"]["uni"]["media"]["dwg2dxf"] == ""
    app = App(config=config, notify=lambda text: None)
    assert app.store.options["media"]["worker"]["command"] == [config["store"]["uni"]["media"]["worker_python"], config["store"]["uni"]["media"]["worker"]]
    names = [spec.name for block in app.load_blocks() for spec in block.info.tools]
    assert "find_media" in names and "find_similar" in names
    config["store"]["uni"]["media"]["url"] = ""
    with pytest.raises(ConfigError, match="store.uni.media"):
        media_settings(config)


def test_mongo_backend_never_shows_tool(tmp_path):
    config = load_config(path=write_config(tmp_path, "[store.uni.media]\nenabled = true\n"), policy_path="")
    assert "media" not in config["tools"]["enabled"]


#----------------------------------------------------------------------
# [bong][2026-12-24] 녹음 · 동영상 설정 (UI-001 3단계)
#----------------------------------------------------------------------
def test_av_settings(tmp_path):
    extra = '[store]\nbackend = "uni"\n[store.uni.media]\nenabled = true\n'
    config = load_config(path=write_config(tmp_path, extra), policy_path="")
    assert av_settings(config) is None                          # 기본은 꺼짐
    assert "av" not in App(config=config, notify=lambda text: None).store.options["media"]
    config["store"]["uni"]["media"]["av"]["enabled"] = True
    with pytest.raises(ConfigError, match="av.*ffmpeg"):
        av_settings(config)
    config["store"]["uni"]["media"]["av"]["ffmpeg"] = "/opt/ffmpeg"
    options = App(config=config, notify=lambda text: None).store.options["media"]["av"]
    assert options["worker"]["command"][-2:] == ["--ffmpeg", "/opt/ffmpeg"] and os.path.isabs(options["worker"]["command"][1])
    assert options["transcribe"]["url"].endswith("/transcriptions") and ".mp3" in options["extensions"]
    config["store"]["uni"]["media"]["enabled"] = False          # 도면 · 사진을 끄면 같이 꺼짐
    assert av_settings(config) is None
