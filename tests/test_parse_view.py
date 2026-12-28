#----------------------------------------------------------------------
# 파싱 보기 시험 (DA-032) — 보기 모양 · 명령 출력 · 종료 코드 (가짜 파서, 서버 없이)
#----------------------------------------------------------------------
import json
import os
import unicodedata

import pytest

import da_app.parse_cli as parse_cli
from da_app import cli
from da_app.config import DEFAULT_CONFIG_PATH
from da_app.parse_view import cut_view, format_view, has_table_line, index_hash_now, make_view
from da_core import ParsedChunk, ParsedDoc, PortError
from da_index import Indexer
from fakes import FakeEmbedder, FakeParser

TABLE = "[규정]\n| 지역 | 금액 |\n|---|---|\n| 서울 | 9만원 |"


class ViewParser(FakeParser):                           # 판 · 닫기까지 있는 가짜 파서
    is_missing = False

    def version(self):
        if self.is_missing:
            raise PortError("parser", "파일 없음:/없는/lib.dylib")
        return "9.9.9 blocks=1"

    def close(self):
        pass


def make_parsed():
    chunks = [ParsedChunk(no=0, section_id=0, path=[unicodedata.normalize("NFD", "제1장 총칙"), "제2조"], page_from=3, page_to=4, tokens=12, text=TABLE),
              ParsedChunk(no=1, section_id=1, tokens=5, text="둘째\x1b[31m 글")]
    return ParsedDoc(title=unicodedata.normalize("NFD", "여비 규정"), format="pdf", markdown="# 여비", chunks=chunks, warnings=["OCR 부분 10/37쪽 (상한)"])


#----------------------------------------------------------------------
# 1. 보기 모양
#----------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [(TABLE, True), ("  | 가 | 나 |  ", True), ("가 | 나", False), ("|", False), ("||", False), ("", False), ("| 끝이 없음", False)])
def test_table_line(text, expected):
    assert has_table_line(text) is expected


def test_view_shape():
    view = make_view(parsed=make_parsed(), parser_version="9.9.9", chunk_fingerprint="abc")
    assert view["title"] == "여비 규정" and view["chunks"][0]["path"][0] == "제1장 총칙"       # 자모로 풀린 이름은 합침
    assert view["chunks"][0] == {"no": 0, "path": ["제1장 총칙", "제2조"], "page_from": 3, "page_to": 4, "tokens": 12, "has_table": True, "text": TABLE}
    assert view["chunks"][1]["has_table"] is False and view["same_as_index"] is None and view["chunk_count"] == 2
    for hash_then, expected in [("h1", True), ("h2", False), (None, None), ("", None)]:
        assert make_view(make_parsed(), "9", "abc", hash_now="h1", hash_then=hash_then)["same_as_index"] is expected
    assert [chunk["no"] for chunk in cut_view(view, offset=1, limit=50)["chunks"]] == [1] and cut_view(view, 0, 1)["chunk_count"] == 2


def test_human_output():
    view = make_view(parsed=make_parsed(), parser_version="9.9.9 blocks=1", chunk_fingerprint="abc")
    text = "\n".join(format_view(view=view, file_name="여비.pdf"))
    assert text.startswith("여비.pdf · pdf · 청크 2개 · 경고 1 (파서 9.9.9, 청킹 지문 abc)\n  ! OCR 부분 10/37쪽 (상한)\n")
    assert "── 청크 0 · 제1장 총칙 > 제2조 · 3~4쪽 · 12토큰 · 표 ──" in text and "── 청크 1 · 5토큰 ──" in text
    assert "\x1b" not in text and "쪽 정보 없음" not in text
    no_page = cut_view(view, offset=1, limit=1)
    shown = "\n".join(format_view(view=no_page, file_name="여비.hwp"))
    assert "쪽 정보 없음" in shown and "청크 2개 가운데 1개만" in shown


# MongoDB 방식의 지문은 색인 블록의 것과 같아야 함 (UNI 방식은 test_parse_real.py 에서 실제 색인과)
def test_index_hash_matches_indexer():
    parser, embedder = FakeParser(), FakeEmbedder()
    config = {"store": {"backend": "mongo"}, "embed": {"model": embedder.model_name, "dim": embedder.dim}, "parser": {}}
    indexer = Indexer(parser=parser, embedder=embedder, store=None, extensions=[".md"])
    assert index_hash_now(parser=parser, config=config, groups=["나", "가"]) == indexer._index_hash(["가", "나"])
    parser.options = "v2"
    assert index_hash_now(parser=parser, config=config, groups=["가"]) != indexer._index_hash(["가", "나"])


#----------------------------------------------------------------------
# 2. 명령 (가짜 파서)
#----------------------------------------------------------------------
@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "문서"
    folder.mkdir()
    (tmp_path / "밖").mkdir()
    (folder / "여비.md").write_text("숙박비 한도\n\n| 서울 | 9만원 |\n\n셋째", encoding="utf-8")
    (folder / "깨진.md").write_text("깨짐", encoding="utf-8")
    (tmp_path / "밖" / "비밀.md").write_text("밖의 비밀", encoding="utf-8")
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        (config_dir / "config.toml").write_text(f.read(), encoding="utf-8")
    dead = '"http://127.0.0.1:9"'                       # 아무도 듣지 않는 주소 => 서버를 부르면 실패함
    local = f'[tools.read]\nread_roots = [{json.dumps(str(folder))}]\n[trace]\ndir = {json.dumps(str(tmp_path / "logs"))}\n' \
            f'[llm]\nbase_url = {dead}\n[embed]\nurl = {dead}\n[mongo]\nuri = "mongodb://127.0.0.1:9"\n'
    (config_dir / "config.local.toml").write_text(local, encoding="utf-8")
    parser = ViewParser()
    monkeypatch.setattr(parse_cli, "make_doc_parser", lambda config: parser)
    monkeypatch.chdir(tmp_path)

    def call(*argv):
        code = cli.main(["parse", *argv, "--config", str(config_dir / "config.toml")])
        captured = capsys.readouterr()
        return code, captured.out, captured.err
    call.folder, call.parser, call.logs, call.local = folder, parser, tmp_path / "logs", config_dir / "config.local.toml"
    return call


def test_parse_outputs(run):
    path = str(run.folder / "여비.md")
    code, out, _ = run(path)
    assert code == 0 and "청크 3개" in out and "── 청크 1 · 0토큰 · 표 ──" in out and "9만원" in out
    code, out, err = run(path, "--json")
    view = json.loads(out)
    assert code == 0 and err == "" and [chunk["no"] for chunk in view["chunks"]] == [0, 1, 2]
    assert {"title", "format", "parser_version", "chunk_fingerprint", "warnings", "chunks"} <= set(view)
    assert run(path, "--markdown")[1] == (run.folder / "여비.md").read_text(encoding="utf-8") + "\n"
    assert len(json.loads(run(path, "--json", "--limit", "2")[1])["chunks"]) == 2


def test_file_by_name_or_relative_path(run, monkeypatch):
    assert run("여비.md")[0] == 0                       # 지금 폴더에 없으면 읽기 폴더에서 찾음
    assert run("문서/여비.md")[0] == 0
    monkeypatch.chdir(run.folder)
    assert run("여비.md")[0] == 0
    (run.folder / "안").mkdir()
    (run.folder / "안" / "둘.md").write_text("가", encoding="utf-8")
    (run.folder / "둘.md").write_text("나", encoding="utf-8")
    monkeypatch.chdir(run.folder.parent)
    code, _, err = run("둘.md")
    assert code == 1 and "여러 개" in err


def test_exit_codes(run, tmp_path):
    code, out, err = run(str(run.folder / "깨진.md"))
    assert code == 1 and out == "" and "깨진 파일" in err
    assert run(str(run.folder / "없음.md"))[0] == 1 and run(str(run.folder))[0] == 1
    # 읽기 폴더 밖 => 있든 없든 같은 말
    (run.folder / "링크.md").symlink_to(tmp_path / "밖" / "비밀.md")
    answers = [run(str(path)) for path in [tmp_path / "밖" / "비밀.md", tmp_path / "밖" / "없음.md", run.folder / "링크.md", run.folder / ".." / "밖" / "비밀.md"]]
    assert {code for code, _, _ in answers} == {3} and len({err for _, _, err in answers}) == 1 and all(out == "" for _, out, _ in answers)
    run.parser.is_missing = True
    code, _, err = run("여비.md")
    assert code == 2 and "doctor" in err


@pytest.mark.parametrize("argv", [[], ["여비.md", "--json", "--markdown"], ["여비.md", "--limit", "-1"], ["여비.md", "--kind", "other"], ["여비.md", "--issue", "1"],
                                  ["여비.md", "--issues"], ["--issues", "--issue", "1"]])
def test_wrong_arguments(run, argv):
    code, out, err = run(*argv)
    assert code == 2 and out == "" and err != ""


# 실행 기록에는 이름과 청크 수만 (FR-011)
def test_run_record(run):
    run("여비.md")
    [path] = run.logs.glob("runs-*.jsonl")
    text = path.read_text(encoding="utf-8")
    call = json.loads(text)["tool_calls"][0]
    assert (call["name"], call["args"], call["result_count"]) == ("parse_view", ["path"], 3) and json.loads(text)["source"] == "parse"
    assert "여비" not in text and "숙박" not in text


# App(모델 · DB)을 만들지 않음 (SC-002)
def test_no_app(run, monkeypatch):
    def refuse(*_args, **_options):
        raise AssertionError("App 을 만들면 안 됨")
    monkeypatch.setattr(cli, "App", refuse)
    assert run("여비.md")[0] == 0 and os.path.isdir(run.logs)
