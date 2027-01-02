#----------------------------------------------------------------------
# 한글(.hwpx) · 엑셀(.xlsx) 저장 시험 (DA-009 v3)
# - 공용 파서(md_blocks)로 옮긴 워드 변환이 옮기기 전과 같은지
# - 한글 · 엑셀 파일의 구조, 숫자 · 수식 규칙, 같은 글 → 같은 파일
# - create_document(내 PC) · mpower_save(문서중앙화) 두 저장 길
# - 실제 파서로 다시 읽기 (파서 라이브러리가 없으면 건너뜀)
#----------------------------------------------------------------------
import asyncio
import difflib
import glob
import io
import os
import re
import tomllib
import zipfile

import pytest
from lxml import etree

from da_app.app import _write_file
from da_app.registry import load_blocks
from da_tool_document.docx_file import markdown_to_docx
from da_tool_document.hwpx_file import markdown_to_hwpx
from da_tool_document.md_blocks import Heading, ListItem, Paragraph, Table, parse_markdown
from da_tool_document.office_parts import ContentError, make_zip, xml_text
from da_tool_document.office_writer import write_file
from da_tool_document.xlsx_file import cell_number, markdown_to_xlsx

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "samples", "office")
SAMPLES = sorted(glob.glob(os.path.join(SAMPLE_DIR, "*.md")))
HWPX_NS = {"hp": "http://www.hancom.co.kr/hwpml/2011/paragraph", "hs": "http://www.hancom.co.kr/hwpml/2011/section",
           "hh": "http://www.hancom.co.kr/hwpml/2011/head"}
XLSX_NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def read_sample(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def sample_name(path):
    return os.path.basename(path)[:-3]


def zip_parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}, archive.infolist()


#----------------------------------------------------------------------
# 공용 파서 · 워드
#----------------------------------------------------------------------
# 공용 파서로 옮긴 뒤에도 워드 파일의 본문 · 번호 매기기가 옮기기 전(2026-12-21 기준 파일)과 같다 (SC-007)
@pytest.mark.parametrize("path", SAMPLES, ids=sample_name)
def test_word_is_same_as_before_shared_parser(path):
    parts, _ = zip_parts(markdown_to_docx(text=read_sample(path)))
    with open(os.path.join(SAMPLE_DIR, "docx_golden", sample_name(path) + ".xml"), "rb") as f:
        assert parts["word/document.xml"] + b"\n" + parts["word/numbering.xml"] == f.read()


def test_parser_makes_blocks_in_order():
    blocks = parse_markdown("# 제목\n첫 줄\n둘째 줄\n\n- 가\n  - 나\n    이어짐\n3. 셋\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    assert [type(block) for block in blocks] == [Heading, Paragraph, ListItem, ListItem, ListItem, Table]
    assert [line.text for line in blocks[1].lines] == ["첫 줄", "둘째 줄"]
    assert (blocks[3].level, [line.text for line in blocks[3].lines]) == (1, ["나", "이어짐"])
    assert blocks[4].is_numbered() and blocks[4].number() == 3
    assert blocks[5].rows == [["a", "b"], ["1", "2"]]


#----------------------------------------------------------------------
# 한글
#----------------------------------------------------------------------
@pytest.mark.parametrize("path", SAMPLES, ids=sample_name)
def test_hwpx_structure(path):
    data = markdown_to_hwpx(text=read_sample(path))
    parts, infos = zip_parts(data)
    # 1) mimetype 이 첫 항목이고 압축하지 않음, 꼭 필요한 항목이 있음
    assert infos[0].filename == "mimetype" and infos[0].compress_type == zipfile.ZIP_STORED
    assert parts["mimetype"] == b"application/hwp+zip"
    for name in ["version.xml", "Contents/header.xml", "Contents/section0.xml", "Contents/content.hpf", "META-INF/container.xml"]:
        assert name in parts
    # 2) XML 이 모두 읽히고, 본문 문단 수 = 블록 수, 표 칸 수가 맞음
    for name, body in parts.items():
        if name != "mimetype":
            etree.fromstring(body)
    section = etree.fromstring(parts["Contents/section0.xml"])
    blocks = parse_markdown(read_sample(path))
    top_paragraphs = section.findall("hp:p", HWPX_NS)
    assert len(top_paragraphs) == max(len(blocks), 1)
    tables = section.findall(".//hp:tbl", HWPX_NS)
    expected_tables = [block for block in blocks if isinstance(block, Table)]
    assert len(tables) == len(expected_tables)
    for table, block in zip(tables, expected_tables):
        assert int(table.get("rowCnt")) == len(block.rows)
        assert int(table.get("colCnt")) == max(len(row) for row in block.rows)
        assert len(table.findall(".//hp:tc", HWPX_NS)) == len(block.rows) * max(len(row) for row in block.rows)
    # 3) 쪽 설정은 첫 문단에만 한 번
    assert len(section.findall(".//hp:secPr", HWPX_NS)) == 1 and top_paragraphs[0].find(".//hp:secPr", HWPX_NS) is not None


def test_hwpx_keeps_text_bold_numbers_and_line_breaks():
    parts, _ = zip_parts(markdown_to_hwpx(text="# 제목\n마감은 **금요일**\n둘째 줄 & <꺾쇠>\n\n5. 다섯\n- 점"))
    section = etree.fromstring(parts["Contents/section0.xml"])
    runs = section.findall(".//hp:run", HWPX_NS)
    texts = ["".join(run.itertext()) for run in runs]
    assert "금요일" in texts and "둘째 줄 & <꺾쇠>" in texts and "5. " in texts and "• " in texts
    bold_run = runs[texts.index("금요일")]
    assert bold_run.get("charPrIDRef") == "1"
    assert len(section.findall(".//hp:lineBreak", HWPX_NS)) == 1
    header = etree.fromstring(parts["Contents/header.xml"])
    assert header.find(".//hh:charPr[@id='1']/hh:bold", HWPX_NS) is not None


def test_hwpx_of_empty_text_still_opens():
    parts, _ = zip_parts(markdown_to_hwpx(text=""))
    section = etree.fromstring(parts["Contents/section0.xml"])
    assert len(section.findall("hp:p", HWPX_NS)) == 1


#----------------------------------------------------------------------
# 엑셀
#----------------------------------------------------------------------
def sheet_cells(data):
    parts, _ = zip_parts(data)
    sheet = etree.fromstring(parts["xl/worksheets/sheet1.xml"])
    shared = etree.fromstring(parts["xl/sharedStrings.xml"])
    strings = ["".join(item.itertext()) for item in shared.findall("x:si", XLSX_NS)]
    cells:dict = {}
    for cell in sheet.findall(".//x:c", XLSX_NS):
        value = cell.find("x:v", XLSX_NS).text
        if cell.get("t") == "s":
            cells[cell.get("r")] = ("글", strings[int(value)], cell.get("s"))
        else:
            cells[cell.get("r")] = ("숫자", value, cell.get("s"))
    return cells, parts


@pytest.mark.parametrize("path", SAMPLES, ids=sample_name)
def test_xlsx_structure_has_no_formula_macro_or_link(path):
    data = markdown_to_xlsx(text=read_sample(path))
    parts, infos = zip_parts(data)
    assert infos[0].filename == "[Content_Types].xml"
    for body in parts.values():
        etree.fromstring(body)
    names = " ".join(parts)
    assert "vbaProject" not in names and "externalLink" not in names and "embeddings" not in names    # SC-004
    assert b"<f" not in parts["xl/worksheets/sheet1.xml"]


@pytest.mark.parametrize("text, value, number_format", [
    ("150000", "150000", "0"), ("150,000", "150000", "#,##0"), ("1,234,567.89", "1234567.89", "#,##0.00"),
    ("0.5", "0.5", "0.0"), ("-3", "-3", "0"), ("12.5", "12.5", "0.0"), ("123456789012345", "123456789012345", "0"),
    ("007", "", ""), ("010-1234-5678", "", ""), ("2026-12-21", "", ""), ("1234567890123456", "", ""), ("1,23", "", ""),
    ("12%", "", ""), ("-0", "", ""), ("12.50", "", ""), ("=1+2", "", ""), ("+1", "", ""), ("", "", ""), ("1 000", "", "")])
def test_xlsx_number_only_when_it_looks_the_same(text, value, number_format):
    assert cell_number(text) == (value, number_format)


def test_xlsx_formula_like_cells_stay_text():
    cells, _ = sheet_cells(markdown_to_xlsx(text=read_sample(os.path.join(SAMPLE_DIR, "15_xlsx_formula.md"))))
    assert cells["B2"][:2] == ("글", "=SUM(A1:A3)")
    assert cells["B3"][:2] == ("글", "+1+2") and cells["B5"][:2] == ("글", "@SUM(A1)")
    assert cells["B6"][1].startswith("=HYPERLINK") and cells["B6"][0] == "글"
    assert cells["B7"][:2] == ("숫자", "-42")


def test_xlsx_layout_table_text_and_list():
    cells, parts = sheet_cells(markdown_to_xlsx(text=read_sample(os.path.join(SAMPLE_DIR, "13_xlsx_table_text.md"))))
    # 제목(굵게) · 빈 줄 · 문단 · 빈 줄 · 표 · 빈 줄 · 목록 두 줄(사이 빈 줄 없음)
    assert cells["A1"] == ("글", "12월 출장비 정리", "1")
    assert "A2" not in cells and cells["A3"][1] == "아래는 부산 출장 비용입니다."
    assert cells["A5"] == ("글", "항목", "1") and cells["B5"] == ("글", "금액", "1")
    assert cells["B6"][:2] == ("숫자", "59800") and cells["B7"][:2] == ("숫자", "200000")
    assert cells["A9"][1] == "• 영수증은 모두 첨부함" and cells["A10"][1] == "• 합계는 총무팀이 확인"      # ** 표시는 뺌
    styles = parts["xl/styles.xml"].decode()
    assert 'formatCode="#,##0"' in styles                  # 쉼표 숫자는 쉼표 서식으로 보임


def test_xlsx_nested_list_and_bold_line():
    cells, _ = sheet_cells(markdown_to_xlsx(text="- 가\n  - 나\n    이어짐\n\n**모두 굵게**"))
    assert cells["A1"][1] == "• 가" and cells["A2"][1] == "  ◦ 나" and cells["A3"][1] == "    이어짐"
    assert cells["A5"] == ("글", "모두 굵게", "1")


def test_xlsx_too_long_cell_is_refused():
    with pytest.raises(ContentError) as error:
        markdown_to_xlsx(text="가" * 32768)
    assert "32,767자" in error.value.user_message


#----------------------------------------------------------------------
# 공용 도우미 · 형식 고르기
#----------------------------------------------------------------------
def test_same_text_makes_same_bytes():
    text = read_sample(os.path.join(SAMPLE_DIR, "13_xlsx_table_text.md"))
    assert markdown_to_hwpx(text=text) == markdown_to_hwpx(text=text)
    assert markdown_to_xlsx(text=text) == markdown_to_xlsx(text=text)
    _, infos = zip_parts(make_zip(entries=[("a", b"1", True)]))
    assert infos[0].date_time == (1980, 1, 1, 0, 0, 0) and infos[0].create_system == 0


@pytest.mark.parametrize("bad", ["\x00", "\x1b", "\ud800", "\ufffe"])
def test_xml_refuses_characters_files_cannot_hold(bad):
    with pytest.raises(ValueError):
        xml_text(f'가{bad}나')
    with pytest.raises(ValueError):
        markdown_to_hwpx(text=f'가{bad}나')
    with pytest.raises(ValueError):
        markdown_to_xlsx(text=f'가{bad}나')


def test_write_file_picks_format_by_extension():
    text = "# 안내\n내용"
    assert write_file(name="a.md", text=text) == text.encode() and write_file(name="a.TXT", text=text) == text.encode()
    assert write_file(name="a.hwpx", text=text) == markdown_to_hwpx(text=text)
    assert write_file(name="a.XLSX", text=text) == markdown_to_xlsx(text=text)
    assert write_file(name="a.docx", text=text)[:2] == b"PK"
    with pytest.raises(ContentError):
        write_file(name="a.pdf", text=text)


#----------------------------------------------------------------------
# 두 저장 길
#----------------------------------------------------------------------
class FakeSaver:
    def __init__(self):
        self.calls:list = []

    async def save_new(self, folder, name, data):
        self.calls.append((folder, name, data))
        return "저장했습니다"


def save_tool():
    saver = FakeSaver()
    settings = {"enabled": ["mpower_save"], "mpower_save": {"block": "da_tool_mpower.save_block:MpowerSaveBlock"}}
    loaded = load_blocks(tools_config=settings, ports={"mpower_saver": saver, "file_writer": _write_file}, groups=[],
                         index_groups=[], notify=print)[0]
    return saver, loaded.tools[0]


def create_tool(tmp_path, extensions=None):
    create_settings = {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "저장")}
    if extensions is not None:
        create_settings["extensions"] = extensions
    loaded = load_blocks(tools_config={"enabled": ["create"], "create": create_settings}, ports={}, groups=["all"],
                         index_groups=["all"], notify=print)[0]
    return loaded


# 같은 글 → 내 PC 에 저장한 파일과 문서중앙화로 보낸 파일이 같다 (SC-005)
@pytest.mark.parametrize("extension", [".hwpx", ".xlsx"])
async def test_local_and_mpower_save_make_same_file(tmp_path, extension):
    text = read_sample(os.path.join(SAMPLE_DIR, "13_xlsx_table_text.md"))
    saver, save = save_tool()
    answer = await save.ainvoke({"file_name": f'출장비{extension}', "content": text})
    assert answer == "저장했습니다"
    loaded = create_tool(tmp_path)
    created = await loaded.tools[0].ainvoke({"file_name": f'출장비{extension}', "content": text})
    assert created.startswith("저장했습니다")
    with open(tmp_path / "저장" / f'출장비{extension}', "rb") as f:
        assert f.read() == saver.calls[0][2]


async def test_mpower_save_tells_why_it_cannot_make_file():
    saver, save = save_tool()
    answer = await save.ainvoke({"file_name": "출장비.pdf", "content": "글"})
    assert answer.startswith("오류:") and ".hwpx" in answer and "저장했다고 말하지 마세요" in answer
    answer = await save.ainvoke({"file_name": "긴.xlsx", "content": "가" * 32768})
    assert "32,767자" in answer and saver.calls == []
    await save.ainvoke({"file_name": "정리", "content": "글"})              # 확장자가 없으면 지금처럼 워드
    assert saver.calls[0][1] == "정리.docx"


async def test_create_hwpx_and_xlsx_say_what_they_make(tmp_path):
    loaded = create_tool(tmp_path)
    block = loaded.block
    reason = block.approval_reason("create_document", {"file_name": "보고.hwpx", "content": "# 보고"}, [])
    assert "한글 문서로 바꿔 저장" in reason
    reason = block.approval_reason("create_document", {"file_name": "비용.xlsx", "content": "| a |\n|---|\n| 1 |"}, [])
    assert "엑셀 시트로 바꿔 저장" in reason and "계산식은 만들지 않음" in reason
    assert block.approval_reason("create_document", {"file_name": "긴.xlsx", "content": "가" * 32768}, []) == ""
    answer = await loaded.tools[0].ainvoke({"file_name": "긴.xlsx", "content": "가" * 32768})
    assert "32,767자" in answer and not (tmp_path / "저장" / "긴.xlsx").exists()


# [bong][2027-01-02] 설정에서 뺀 형식도 알리고 .md 로. .md 도 뺐으면 거절 (DA-009 US19)
async def test_create_changes_hwpx_when_settings_leave_it_out(tmp_path):
    loaded = create_tool(tmp_path, extensions=[".md", ".docx"])
    answer = await loaded.tools[0].ainvoke({"file_name": "보고.hwpx", "content": "# 보고"})
    assert "저장형식(.hwpx)을 지원하지 않아서 .md로" in answer and [path.name for path in (tmp_path / "저장").iterdir()] == ["보고.md"]
    loaded = create_tool(tmp_path, extensions=[".docx"])
    answer = await loaded.tools[0].ainvoke({"file_name": "자료.json", "content": "# 보고"})
    assert answer.startswith("오류:") and len(list((tmp_path / "저장").iterdir())) == 1


#----------------------------------------------------------------------
# 실제 파서로 다시 읽기 (SC-002) — 파서 라이브러리가 있을 때만
#----------------------------------------------------------------------
def real_parser_path():
    config_path = os.path.join(HERE, "..", "config", "config.toml")
    with open(config_path, "rb") as f:
        lib_path = tomllib.load(f).get("parser", {}).get("lib_path", "")
    full_path = os.path.normpath(os.path.join(HERE, "..", lib_path))
    return full_path if lib_path and os.path.exists(full_path) else ""


# 서식 기호 · 빈칸 · 쉼표를 빼고 글만 남김 (엑셀은 59,800 을 값 59800 으로 읽으므로 쉼표도 뺌)
def plain(text):
    return re.sub(r"[\s#*|\-`>•◦▪,\\:]", "", text)


@pytest.mark.skipif(real_parser_path() == "", reason="파서 라이브러리 없음")
@pytest.mark.parametrize("extension", [".hwpx", ".xlsx"])
def test_real_parser_reads_back_same_text(tmp_path, extension):
    from da_adapters.docparse import StructDocParser
    parser = StructDocParser(lib_path=real_parser_path(), min_version="0.7.0", chunk_options={})

    async def read_all():
        ratios:dict = {}
        for path in SAMPLES:
            text = read_sample(path)
            file_path = tmp_path / (sample_name(path) + extension)
            file_path.write_bytes(write_file(name=file_path.name, text=text))
            result = await parser.read_text(str(file_path), timeout_sec=60, max_ocr_pages=0)
            read_back = plain(result.text.replace("시트1", ""))
            ratios[sample_name(path)] = difflib.SequenceMatcher(a=plain(text), b=read_back).ratio()
        return ratios

    try:
        ratios = asyncio.run(read_all())
    finally:
        parser.close()
    low = {name: ratio for name, ratio in ratios.items() if ratio < 0.95}
    assert low == {}


#==============================================================
# [bong][2026-12-21] 커넥터(MC-008)가 복사해 쓰는 변환기와 같은 파일을 만드는지
# => 표본마다 푼 내용 해시를 tests/samples/office/hashes.json 에 적어 두고, 커넥터도 같은 파일로 시험한다
#    변환기를 고치면 이 시험이 실패한다 => 해시를 다시 만들고, 변환기 4개와 hashes.json 을 커넥터에 복사할 것
#==============================================================
def test_office_hashes_match_the_shared_file():
    import glob
    import json
    from office_hash import content_hash
    folder = os.path.join(os.path.dirname(__file__), "samples", "office")
    with open(os.path.join(folder, "hashes.json"), encoding="utf-8") as f:
        expected = json.load(f)
    samples = sorted(glob.glob(os.path.join(folder, "*.md")))
    assert len(samples) == 16 and len(expected) == 32
    for path in samples:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        name = os.path.basename(path)[:-3]
        for extension in [".hwpx", ".xlsx"]:
            assert content_hash(write_file(name="a" + extension, text=text)) == expected[name + extension], name + extension


# 커넥터 저장소가 옆에 있으면 변환기 파일 내용도 같아야 함 (맨 위 '원본' 주석 두 줄만 다름)
def test_connector_copies_are_the_same():
    connector = os.path.join(os.path.dirname(__file__), "..", "..", "mpower-connector", "mpower_connector")
    if not os.path.isdir(connector):
        pytest.skip("커넥터 저장소가 옆에 없음")
    ours = os.path.join(os.path.dirname(__file__), "..", "packages", "da_tool_document", "da_tool_document")
    for name in ["md_blocks.py", "office_parts.py", "hwpx_file.py", "xlsx_file.py"]:
        with open(os.path.join(ours, name), encoding="utf-8") as f:
            our_lines = f.read().split("\n")
        with open(os.path.join(connector, name), encoding="utf-8") as f:
            their_lines = [line for index, line in enumerate(f.read().split("\n")) if index not in (2, 3)]
        assert our_lines == their_lines, name
