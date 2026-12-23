#----------------------------------------------------------------------
# 윈도우에서 찾은 결함의 시험 (2026-12-23, DA-004 T018a · DA-011 T021)
# - 위쪽은 맥 · 리눅스에서도 흉내로 돌고, 'windows_only' 는 실제 윈도우에서만 돈다
#----------------------------------------------------------------------
import builtins
import io
import json
import os
import subprocess
import sys

import pytest

import da_core.pathutil as pathutil_module
import da_tool_document.find_file as find_file_module
import da_tool_index.block as index_block_module
from da_app.memory_cli import split_windows_command
from da_app.output import prepare_output
from da_core import ConfigError, canonical_path, is_network_path, network_place
from da_tool_document import resolve_output_dir
from da_tool_document.find_file import FileFinder
from da_tool_index import IndexToolBlock

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="실제 윈도우에서만")


#######################################################################################################
# 1. 출력 — 넘겨진 출력(cp949)에 없는 글자
#######################################################################################################
# -out: 그 출력에 찍힌 글
def written(text:str, argv:list[str], encoding:str="cp949")->str:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding=encoding)
    prepare_output(argv=argv, streams=[stream])
    print(text, file=stream, flush=True)
    return raw.getvalue().decode(encoding).strip()


def test_unknown_characters_do_not_stop_output():
    assert written("규정 — 1쪽 • 끝 😀", ["ask", "질문"]) == "규정 - 1쪽 · 끝 ?"
    assert written("규정 — 😀", ["ask", "질문"], encoding="utf-8") == "규정 — 😀"      # UTF-8 은 그대로


def test_json_output_keeps_every_character():
    answer = {"answer": "규정 — 1쪽 😀"}
    text = written(json.dumps(answer, ensure_ascii=False), ["ask", "질문", "--json"])
    assert "규정" in text and json.loads(text) == answer


def test_error_output_is_not_json():
    raw = io.BytesIO()
    streams = [io.TextIOWrapper(io.BytesIO(), encoding="cp949"), io.TextIOWrapper(raw, encoding="cp949")]
    prepare_output(argv=["ask", "--json"], streams=streams)
    print("알림 — 하나", file=streams[1], flush=True)
    assert raw.getvalue().decode("cp949").strip() == "알림 - 하나"


# 윈도우 파이썬에는 readline 이 없음 => 그래도 대화가 시작됨
def test_chat_starts_without_readline(monkeypatch):
    from da_app import cli
    real_import = builtins.__import__

    def no_readline(name, *args, **kwargs):
        if name == "readline":
            raise ModuleNotFoundError("No module named 'readline'")
        return real_import(name, *args, **kwargs)
    monkeypatch.delitem(sys.modules, "readline", raising=False)
    monkeypatch.setattr(builtins, "__import__", no_readline)
    commands = cli.Commands.__new__(cli.Commands)
    monkeypatch.setattr(commands, "_open_named_session", lambda: (None, ""), raising=False)
    monkeypatch.setattr(commands, "_chat_loop", lambda store, name: 0, raising=False)
    assert commands.chat() == 0


#######################################################################################################
# 2. 네트워크 주소 — 허용한 곳인지 보기 전에는 열어 보지 않음
#######################################################################################################
@pytest.mark.parametrize("path, expected", [(r"\\서버\공유\a.md", True), ("//서버/공유/a.md", True), (r"\\?\UNC\서버\공유\a.md", True), (r"/\서버\공유", True),
                                            ("  '\\\\서버\\공유'", True), (r"C:\문서\a.md", False), (r"\문서\a.md", False), ("문서/a.md", False)])
def test_network_path_is_seen_by_letters(path, expected):
    assert is_network_path(path, platform="win32") is expected
    assert is_network_path(path, platform="darwin") is False


def test_network_place():
    assert network_place("//Srv/문서/하위/a.md") == r"\\srv\문서" and network_place(r"C:\문서") == "c:"


# 디스크를 건드린 경로를 적어 두는 장치
@pytest.fixture
def touched(monkeypatch):
    paths:list = []
    real_exists = os.path.exists

    def exists(path):
        paths.append(str(path))
        return False if str(path).replace("/", "\\").startswith("\\\\") else real_exists(path)
    monkeypatch.setattr(pathutil_module.os.path, "exists", exists)
    for module in [find_file_module, index_block_module]:
        monkeypatch.setattr(module, "is_network_path", lambda path: is_network_path(path, platform="win32"))
    return paths


def test_read_does_not_open_other_servers(tmp_path, touched):
    finder = FileFinder(read_roots=[canonical_path(str(tmp_path))], extensions=[".md"], max_file_mb=1)
    located = finder.locate("//10.0.0.9/share/a.md")
    assert "읽어도 되는 폴더가 아닙니다" in located.error and touched == []


# 회사 공유 폴더를 읽기 범위로 적었으면 그 안은 전처럼 봄
def test_read_opens_allowed_server(touched, tmp_path):
    finder = FileFinder(read_roots=[canonical_path(str(tmp_path))], extensions=[".md"], max_file_mb=1)
    finder.read_roots = ["//srv/문서"]
    finder.locate("//SRV/문서/규정/a.md")
    assert len(touched) > 0
    touched.clear()
    for path in ["//srv/문서2/a.md", "//srv.evil/문서/a.md", "//other/문서/a.md"]:
        finder.locate(path)
    assert touched == []


def test_index_asks_before_touching_other_servers(touched):
    block = IndexToolBlock()
    path = "//10.0.0.9/share/문서"
    reason = block.approval_reason("index_documents", {"path": path}, ["여비규정 알려줘"])
    assert "네트워크 폴더" in reason and path in reason and touched == []
    assert block.approval_reason("index_documents", {"path": "//"}, ["아무 말"]) != "" and touched == []      # 서버 이름이 없는 것
    block.approval_reason("index_documents", {"path": path}, [r"\\10.0.0.9\Share\문서 를 색인해줘"])             # 사용자가 말한 서버
    assert len(touched) > 0


#######################################################################################################
# 3. 실제 윈도우의 경로
#######################################################################################################
@pytest.fixture
def finder(tmp_path):
    for folder in ["문서 자료/규정", "밖"]:
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "문서 자료" / "규정" / "출장안내.md").write_text("안", encoding="utf-8")
    (tmp_path / "밖" / "비밀.md").write_text("밖", encoding="utf-8")
    return FileFinder(read_roots=[canonical_path(str(tmp_path / "문서 자료"))], extensions=[".md"], max_file_mb=1)


@windows_only
def test_windows_path_forms_reach_the_same_file(finder, tmp_path):
    path = str(tmp_path / "문서 자료" / "규정" / "출장안내.md")
    forms = [path, path.replace("\\", "/"), path.upper(), path.lower(), r"규정\출장안내.md", f'"{path}"', path + "::$DATA",
             str(tmp_path / "밖" / ".." / "문서 자료" / "규정" / "출장안내.md")]
    found = {finder.locate(form).canonical for form in forms}
    assert found == {canonical_path(path)}


@windows_only
def test_windows_outside_paths_are_refused(finder, tmp_path):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(tmp_path / "문서 자료" / "연결"), str(tmp_path / "밖")], check=True, capture_output=True)
    secret = str(tmp_path / "밖" / "비밀.md")
    inside = str(tmp_path / "문서 자료")
    for form in [secret, secret.upper(), rf"{inside}\..\밖\비밀.md", rf"{inside}\연결\비밀.md", r"연결\비밀.md", "\\\\?\\" + secret,
                 r"\\localhost\C$" + secret[2:], secret[2:], r"C:\Windows\win.ini", r"\\.\C:\Windows\win.ini", "NUL", r"\\.\NUL", "CON.md",
                 rf"{inside}\규정\출장안내.md:숨은", rf"{inside}\규정"]:
        located = finder.locate(form)
        assert located.path == "" and located.error != "", form


#######################################################################################################
# 4. 끊긴 네트워크 폴더 · 편집기
#######################################################################################################
# 윈도우는 끊긴 서버의 경로를 풀 때 OSError 를 냄 => 프로그램이 죽지 않고 '없는 폴더' 로 알림
def test_lost_network_folder_does_not_crash(tmp_path, monkeypatch):
    real_realpath = os.path.realpath

    def realpath(path, *args, **kwargs):
        if "끊긴서버" in str(path):
            raise OSError(64, "지정된 네트워크 이름을 더 이상 사용할 수 없습니다")
        return real_realpath(path, *args, **kwargs)
    monkeypatch.setattr(os.path, "realpath", realpath)
    lost = "//끊긴서버/문서"
    good = tmp_path / "문서"
    good.mkdir()
    found, missing = pathutil_module.resolve_read_roots([str(good), lost])
    assert found == [canonical_path(str(good))] and missing == [lost]
    with pytest.raises(ConfigError, match="output_dir 를 열 수 없음"):
        resolve_output_dir(lost)


@pytest.mark.parametrize("editor, expected", [("notepad", ["notepad"]), ("code --wait", ["code", "--wait"]),
                                              (r'"C:\Program Files\편집기.exe" -n', [r"C:\Program Files\편집기.exe", "-n"])])
def test_windows_editor_is_split(monkeypatch, editor, expected):
    monkeypatch.setattr("da_app.memory_cli.shutil.which", lambda name: None)
    assert split_windows_command(editor) == expected


def test_windows_editor_path_with_space(tmp_path):
    path = tmp_path / "내 편집기.exe"
    path.write_text("", encoding="utf-8")
    assert split_windows_command(str(path)) == [str(path)]
