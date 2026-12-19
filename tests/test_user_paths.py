#----------------------------------------------------------------------
# 사용자가 말한 경로 찾기 시험 (FR-017c — 자동 승인 범위)
#----------------------------------------------------------------------
import ntpath
import os
import sys
import unicodedata

import pytest

from da_core import canonical_path, find_existing_path
from da_tool_index import find_user_paths, is_path_from_user, user_paths


@pytest.fixture
def root(tmp_path):
    for name in ["규정", "규정집", "규정 모음", "비밀"]:
        (tmp_path / name).mkdir()
    (tmp_path / "규정" / "여비.md").write_text("x", encoding="utf-8")
    return canonical_path(str(tmp_path))


@pytest.mark.parametrize("sentence, expected", [
    ("{r}/규정 인덱싱해줘", "규정"),
    ("{r}/규정을 인덱싱해줘", "규정"),
    ("{r}/규정 폴더 문서들 색인해", "규정"),
    ("{r}/규정 모음 폴더를 색인해", "규정 모음"),          # 빈칸이 든 이름은 가장 긴 것
    ("{r}/규정집을 색인해", "규정집"),                    # '규정' 으로 잘못 줄이지 않음
    ("'{r}/규정/' 색인", "규정"),
    ("({r}/규정/여비.md).", "규정/여비.md"),
    ("규정/여비.md 색인해줘", "규정/여비.md"),             # 상대경로
])
def test_finds_spoken_path(root, sentence, expected):
    assert find_user_paths(sentence.format(r=root), base_dir=root) == [os.path.normpath(os.path.join(root, expected))]


@pytest.mark.parametrize("sentence", [
    "{r}/규정/없는파일.pdf 색인",                         # 없는 파일이면 위 폴더를 대신 고르지 않음
    "{r}/규정abc 색인",
    "문서 인덱싱해줘", "음... 글쎄", "A / B 중에",
])
def test_does_not_guess(root, sentence):
    paths = [path for path in find_user_paths(sentence.format(r=root), base_dir=root) if os.path.dirname(path) != path]
    assert paths == []


def test_scope_of_automatic_approval(root):
    texts = [f'{root}/규정 색인해줘']
    assert is_path_from_user(os.path.join(root, "규정"), texts)
    assert is_path_from_user(os.path.join(root, "규정", "여비.md"), texts)           # 말한 폴더의 아래
    assert not is_path_from_user(os.path.join(root, "비밀"), texts)
    assert not is_path_from_user(os.path.join(root, "규정집"), texts)
    assert not is_path_from_user(root, texts)                        # 위 폴더는 안 됨
    top = os.path.splitdrive(root)[0] + os.sep                       # '/' 또는 'C:\\'
    assert not is_path_from_user(os.path.join(root, "비밀"), [f'{top} 색인해줘'])       # 최상위는 자동 승인 안 함
    home = canonical_path(os.path.expanduser("~"))
    assert not is_path_from_user(home, ["~ 색인해줘"])


def test_same_file_has_one_canonical_path(root, monkeypatch):
    decomposed = unicodedata.normalize("NFD", f'{root}/규정/여비.md')
    found = find_existing_path(f'"{decomposed}"')
    real_path = os.path.join(root, "규정", "여비.md")
    if sys.platform != "win32":                             # 윈도우는 NFC 와 NFD 가 다른 파일이고, 링크 만들기에 권한이 필요
        assert canonical_path(found) == real_path
        os.symlink(f'{root}/규정', f'{root}/link')
        assert canonical_path(f'{root}/link/여비.md') == real_path
    assert canonical_path(f'{root}/규정/여비.md') == real_path
    assert find_existing_path(f'{root}/없음') is None


def test_whole_drive_is_not_approved_automatically(monkeypatch):
    # 윈도우에서 홈이 없는 드라이브 전체('D:\\')를 말한 경우 => 더 위가 없는 곳이면 넓은 것으로 봄
    monkeypatch.setattr(user_paths, "find_user_paths", lambda text, base_dir=None: ["D:\\"])
    monkeypatch.setattr(user_paths, "is_same_or_under", lambda path, parent: path.startswith(parent))
    monkeypatch.setattr(user_paths.os.path, "dirname", ntpath.dirname)
    assert not is_path_from_user("D:\\비밀", ["D:\\ 색인해줘"])
