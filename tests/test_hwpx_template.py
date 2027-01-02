#----------------------------------------------------------------------
# 한글 양식의 칸 채우기 시험 (DA-009 US4 · US5)
# - 칸 밖의 내용이 원본과 같은지 (SC-008), 쪼개진 칸, 여러 줄, 필수 칸
# - create_document 의 template 인자, 승인 화면 글, deepagent tools · doctor
#----------------------------------------------------------------------
import asyncio
import io
import json
import re
import zipfile
from types import SimpleNamespace

import pytest
from lxml import etree

from da_app.config import load_config
from da_app.doctor import _check_tools
from da_app.registry import load_blocks
from da_core import ConfigError
from da_tool_document.hwpx_template import HwpxTemplate
from da_tool_document.office_parts import ContentError, make_zip
from da_tool_document.template_store import TemplateStore, is_placeholder, plain_field_text, split_fields, take_title
from hwpx_samples import LAYOUT, PICTURE, make_template, official_letter, trip_report

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
SECTION = "Contents/section0.xml"


def parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


# 문단마다 자기 글만 ('\n' = 문단 안 줄바꿈, 표 칸 안의 문단은 따로)
def paragraphs(data):
    texts:list = []
    for paragraph in etree.fromstring(parts(data)[SECTION]).iter(HP + "p"):
        text = ""
        for run in paragraph.findall(HP + "run"):
            for node in run.findall(HP + "t"):
                text += node.text or ""
                for child in node:
                    text += {"lineBreak": "\n", "tab": "\t"}.get(etree.QName(child).localname, "") + (child.tail or "")
        texts.append(text)
    return texts


#----------------------------------------------------------------------
# 파일 채우기
#----------------------------------------------------------------------
def test_fields_are_found_in_document_order():
    assert HwpxTemplate(official_letter()).fields == ["기관명", "수신", "제목", "본문", "붙임", "담당자"]
    assert HwpxTemplate(trip_report()).fields == ["출장지", "기간", "결과"]


def test_fill_split_marker_table_cell_and_repeated_field():
    values = {"기관명": "가나 <주> & 다", "수신": "인사팀장", "제목": "교육 안내", "본문": "본문입니다", "담당자": "김\t대리"}
    texts = paragraphs(HwpxTemplate(official_letter()).fill(values))
    assert texts[:5] == ["가나 <주> & 다", "수신: 인사팀장", "제목: 교육 안내", " 본문입니다".strip(), "붙임: "]
    assert "김\t대리" in texts and texts[-1] == "끝 & <표시>. 가나 <주> & 다"


# 칸이 없는 문단 · 다른 파일은 원본과 한 글자도 다르지 않다 (SC-008)
@pytest.mark.parametrize("make", [official_letter, trip_report])
def test_everything_outside_fields_is_unchanged(make):
    data = make()
    template = HwpxTemplate(data)
    filled = template.fill({name: "값\n둘째" for name in template.fields})
    before, after = parts(data), parts(filled)
    assert list(before) == list(after) and after["BinData/image1.png"] == PICTURE
    for name in before:
        if name not in [SECTION, "Preview/PrvText.txt"]:
            assert before[name] == after[name]
    # 원본 본문을 칸에서 잘라, 그 조각들이 채운 본문에 같은 순서로 모두 남아 있는지
    position = 0
    source = before[SECTION].decode()
    result = after[SECTION].decode()
    for paragraph in re.split(r"(?=<hp:p )", source):
        is_field_paragraph = "{{" in paragraph
        pieces = [paragraph]
        if is_field_paragraph:                          # 칸이 든 문단은 칸 글자와 줄 위치 기억만 바뀜
            pieces = re.split(r"\{\{제|목\}\}|\{\{[^{}<]*\}\}|" + re.escape(LAYOUT), paragraph)
        for piece in pieces:
            position = result.index(piece, position) + len(piece)
    with zipfile.ZipFile(io.BytesIO(filled)) as archive:
        first = archive.infolist()[0]
        assert (first.filename, first.compress_type) == ("mimetype", zipfile.ZIP_STORED)
        assert archive.getinfo("BinData/image1.png").compress_type == zipfile.ZIP_STORED


def test_many_lines_become_paragraphs_or_line_breaks():
    data = make_template("{{본문}}\n\n비고: {{비고}}")
    source = parts(data)[SECTION].decode().replace('id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0"',
                                                   'id="0" paraPrIDRef="4" styleIDRef="0" pageBreak="1"')
    entries = [(name, source.encode() if name == SECTION else content, name != "mimetype") for name, content in parts(data).items()]
    filled = HwpxTemplate(make_zip(entries)).fill({"본문": "하나\n\n셋", "비고": "가\n나"})
    assert paragraphs(filled) == ["하나", "", "셋", "비고: 가\n나"]
    found = list(etree.fromstring(parts(filled)[SECTION]).iter(HP + "p"))
    assert [item.get("paraPrIDRef") for item in found] == ["4", "4", "4", "0"]         # 문단 모양을 따름
    assert [item.get("pageBreak") for item in found] == ["1", "0", "0", "0"]           # 쪽 나누기는 한 번만
    assert parts(filled)[SECTION].count(b"<hp:secPr") == 1


def test_layout_memory_is_removed_only_where_text_changed():
    data = make_template("그대로\n\n제목: {{제목}}")
    assert parts(HwpxTemplate(data).fill({"제목": "가"}))[SECTION].decode().count(LAYOUT) == 1


def test_value_that_looks_like_marker_is_not_filled_again():
    filled = HwpxTemplate(make_template("{{가}} {{나}}")).fill({"가": "{{나}}", "나": "비밀"})
    assert paragraphs(filled) == ["{{나}} 비밀"]


def test_marker_does_not_cross_line_break_or_paragraph():
    with pytest.raises(ContentError, match="칸 표시가 없습니다"):
        HwpxTemplate(make_template("{{제\n목}}\n\n{{가\n\n나}}"))


def test_preview_text_is_filled_and_bad_letters_are_refused():
    template = HwpxTemplate(official_letter())
    assert "수신: 인사팀" in parts(template.fill({"수신": "인사팀"}))["Preview/PrvText.txt"].decode()
    with pytest.raises(ValueError):
        template.fill({"수신": "\ud800"})


@pytest.mark.parametrize("data, reason", [(b"HWP Document File", ".hwpx"), (make_zip([("a.txt", b"a", True)]), "본문이 없습니다"),
                                          (make_zip([(SECTION, b"\xff\xfe\x00", True)]), "암호"),
                                          (make_zip([(SECTION, b"<hs:sec><hp:p>", True)]), "끊겨"),
                                          (make_zip([(SECTION, b"<hs:sec></hp:p>", True)]), "맞지 않습니다"),
                                          (make_zip([(SECTION, b"<!DOCTYPE a><hs:sec></hs:sec>", True)]), "읽을 수 없는 표시")])
def test_bad_template_files_say_why(data, reason):
    with pytest.raises(ContentError, match=reason):
        HwpxTemplate(data)


#----------------------------------------------------------------------
# 칸 글 나누기
#----------------------------------------------------------------------
# [bong][2027-01-01] 맨 위 '# 문서 제목' 한 줄은 저장을 막지 않음. 제목 칸이 없거나 다른 글이 더 있으면 그대로 두어 거절됨
@pytest.mark.parametrize("text, fields, title", [
    ("# 교육 안내\n\n## 수신\n가", ["수신", "제목"], "교육 안내"), ("# 교육 안내\n## 수신\n가", ["수신"], ""),
    ("# 교육 안내\n설명\n## 수신\n가", ["수신", "제목"], ""), ("## 제목\n가\n## 수신\n나", ["수신", "제목"], ""), ("# 교육 안내", ["제목"], "")])
def test_take_title(text, fields, title):
    found, rest = take_title(text=text, fields=fields)
    assert found == title and (rest == text if title == "" else rest.strip().startswith("## 수신"))


def test_lost_text_is_shown():
    with pytest.raises(ContentError, match="교육 안내"):
        split_fields("교육 안내\n## 수신\n가", ["수신"])


def test_split_fields_keeps_inner_headings():
    text = "\n## 수신\n인사팀장\n\n## 본문\n1. 일시\n### 준비물\n- 노트북\n\n끝\n"
    assert split_fields(text, ["수신", "본문"]) == {"수신": "인사팀장", "본문": "1. 일시\n### 준비물\n- 노트북\n\n끝"}


@pytest.mark.parametrize("text, reason", [("머리글\n## 수신\n가", "어느 칸"), ("## 수신\n가\n## 발신\n나", "양식에 없는 칸입니다: 발신"),
                                          ("## 수신\n가\n# 큰제목\n나", "큰제목"), ("## 수신\n가\n## 수신\n나", "두 번"),
                                          ("그냥 쓴 글", "어느 칸")])
def test_split_fields_refuses_lost_text(text, reason):
    with pytest.raises(ContentError, match=reason):
        split_fields(text, ["수신", "본문"])


def test_plain_text_keeps_words_and_lists():
    text = "### 준비물\n- **노트북**\n  - 충전기\n    - 선\n- 신분증\n2. 둘\n본문 `코드` 2 * 3\n```\n- **그대로**\n```"
    assert plain_field_text("본문", text) == ("준비물\n• 노트북\n  ◦ 충전기\n    ▪ 선\n• 신분증\n2. 둘\n본문 `코드` 2 * 3\n"
                                           "```\n- **그대로**\n```")
    with pytest.raises(ContentError, match="표를 넣을 수 없습니다"):
        plain_field_text("본문", "| a | b |\n|---|---|\n| 1 | 2 |")


@pytest.mark.parametrize("value", ["담당자 미지정", "(담당자명 기입)", "(기입)", "[이름 입력]", "가나연구원 담당자", "담당자", "○○○"])
def test_empty_words_are_placeholders(value):
    assert is_placeholder("담당자", value)


@pytest.mark.parametrize("name, value", [("담당자", "김가나 대리"), ("붙임", "없음"), ("기간", "미정"), ("담당자", ""), ("제목", "전산 입력 교육 안내"),
                                         ("본문", "1. 일시: (날짜 기입)\n2. 장소"), ("수신", "인사팀장"), ("담당자", "담당자 김가나")])
def test_real_words_are_not_placeholders(name, value):
    assert not is_placeholder(name, value)


#----------------------------------------------------------------------
# 도구
#----------------------------------------------------------------------
LETTER = "## 기관명\n가나\n## 수신\n인사팀장\n## 제목\n교육 안내\n## 본문\n1. 일시\n2. 장소"


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "공문.hwpx").write_bytes(official_letter())
    (tmp_path / "깨짐.hwpx").write_bytes(b"x")
    notices:list = []

    def load(templates=None, **settings):
        if templates is None:
            templates = {"공문": {"file": str(tmp_path / "공문.hwpx"), "required": ["제목", "본문"]},
                         "옛양식": {"file": str(tmp_path / "깨짐.hwpx")}}
        create = {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "저장"), "templates": templates, **settings}
        return load_blocks(tools_config={"enabled": ["create"], "create": create}, ports={}, groups=["all"], index_groups=["all"],
                           notify=notices.append)[0]
    return SimpleNamespace(load=load, notices=notices, path=tmp_path, out=tmp_path / "저장")


async def test_create_document_fills_template(setup):
    loaded = setup.load()
    tool = loaded.tools[0]
    assert set(tool.args) == {"file_name", "content", "template"}
    assert "공문 — 칸: 기관명, 수신, 제목(필수), 본문(필수), 붙임, 담당자" in tool.description and "옛양식" not in tool.description
    args = {"file_name": "교육 안내", "content": LETTER, "template": "공문"}
    reason = loaded.block.approval_reason("create_document", args, [])
    assert "교육 안내.hwpx" in reason and "양식 '공문' 의 칸 4개를 채움 (비워 둔 칸: 붙임, 담당자)" in reason
    assert not setup.out.exists()                                   # 승인 전에는 아무것도 만들지 않음
    assert (await tool.ainvoke(args)).startswith("저장했습니다")
    saved = paragraphs((setup.out / "교육 안내.hwpx").read_bytes())
    assert saved[1:5] == ["수신: 인사팀장", "제목: 교육 안내", "1. 일시", "2. 장소"]
    assert (setup.path / "공문.hwpx").read_bytes() == official_letter()                # 원본은 그대로


@pytest.mark.parametrize("change, reason", [({"content": "## 본문\n가"}, "제목 칸이 비어"), ({"template": "보고서"}, "쓸 수 있는 양식: 공문"),
                                            ({"file_name": "가.docx"}, ".hwpx 로만"), ({"content": "그냥 글"}, "어느 칸"),
                                            ({"content": LETTER + "\u202e"}, "제어 글자"),
                                            ({"content": LETTER + "\n\n[도식: 흐름] 절차\n1. 신청\n2. 승인"}, "차트 · 그림 · 도식을 넣을 수 없습니다"),      # [bong][2027-01-01] DA-009 FR-034
                                            ({"content": LETTER + "\n## 담당자\n(기입)"}, "'## 담당자' 줄까지 빼고")])
async def test_wrong_calls_are_refused_without_asking(setup, change, reason):
    loaded = setup.load()
    args = {"file_name": "가", "content": LETTER, "template": "공문", **change}
    assert loaded.block.approval_reason("create_document", args, []) == ""
    answer = await loaded.tools[0].ainvoke(args)
    assert answer.startswith("오류:") and reason in answer and not setup.out.exists()


async def test_without_template_argument_makes_plain_document(setup):
    loaded = setup.load()
    assert (await loaded.tools[0].ainvoke({"file_name": "메모.md", "content": "글"})).startswith("저장했습니다")
    assert (setup.out / "메모.md").read_text(encoding="utf-8") == "글\n"


# 양식이 없거나 모두 못 쓰면 도구의 설명 · 인자가 예전과 똑같다
def test_no_usable_template_leaves_tool_as_before(setup):
    plain = setup.load(templates={}).tools[0]
    broken = setup.load(templates={"옛양식": {"file": str(setup.path / "깨짐.hwpx")}}).tools[0]
    assert set(plain.args) == {"file_name", "content"}
    assert (broken.description, broken.args) == (plain.description, plain.args) and "양식" not in plain.description


@pytest.mark.parametrize("setting, reason", [({"file": "없음.hwpx"}, "열 수 없습니다"), ({"file": "a.hwp"}, ".hwpx"), ({}, "경로"), ("글", "경로"),
                                             ({"file": "공문.hwpx", "requird": []}, "requird"), ({"file": "공문.hwpx", "required": "제목"}, "required"),
                                             ({"file": "공문.hwpx", "required": ["없는칸"]}, "없는칸")])
def test_bad_settings_turn_off_only_that_template(setup, setting, reason, monkeypatch):
    monkeypatch.chdir(setup.path)
    store = TemplateStore({"나쁨": setting, "공문": {"file": "공문.hwpx"}})
    assert store.names() == ["공문"] and len(store.problems) == 1 and reason in store.problems[0]


def test_settings_that_stop_start(setup):
    with pytest.raises(ConfigError, match="templates"):
        setup.load(templates=["공문"])
    with pytest.raises(ConfigError, match=".hwpx"):
        setup.load(extensions=[".md"])


def test_broken_template_is_told_in_notice_and_doctor(setup):
    loaded = setup.load()
    assert any("옛양식" in notice for notice in setup.notices)
    detail = asyncio.run(_check_tools(SimpleNamespace(load_blocks=lambda: [loaded])))
    assert detail.startswith("create_document\n") and "주의: '옛양식' 양식을 쓸 수 없음" in detail


def test_tools_command_lists_templates(setup, capsys):
    from da_app.cli import Commands
    loaded = setup.load()
    commands = Commands.__new__(Commands)
    commands.app = SimpleNamespace(load_blocks=lambda: [loaded])
    commands.config = {"tools": {}}
    commands.args = SimpleNamespace(json=False)
    commands.tools()
    shown = capsys.readouterr().out
    assert "    양식: 공문 — 칸: 기관명, 수신, 제목(필수)" in shown and "    주의: '옛양식'" in shown
    commands.args = SimpleNamespace(json=True)
    commands.tools()
    assert len(json.loads(capsys.readouterr().out)[0]["details"]) == 2


def test_config_makes_template_path_absolute(tmp_path):
    with open("config/config.toml", encoding="utf-8") as f:
        text = f.read()
    path = tmp_path / "config" / "config.toml"
    path.parent.mkdir()
    path.write_text(text + '\n[tools.create.templates."공문"]\nfile = "양식/공문.hwpx"\n', encoding="utf-8")
    file = load_config(str(path))["tools"]["create"]["templates"]["공문"]["file"]
    assert file.endswith("양식/공문.hwpx") and file.startswith("/")
