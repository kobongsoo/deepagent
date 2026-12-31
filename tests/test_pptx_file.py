#----------------------------------------------------------------------
# 파워포인트(.pptx) 저장 시험 (DA-009 US6)
# - 슬라이드 나누기 · 표지 · 이어 가기 · 요약 표, 글이 빠지거나 화면 밖으로 나가지 않는지
# - create_document 로 저장, 문서중앙화 저장(mpower_save)은 커넥터에 넘김
#----------------------------------------------------------------------
import glob
import io
import os
import random
import re
import zipfile

import pytest
from pptx import Presentation

from da_app.recipes.maker.write import read_extension
from da_app.recipes.run_template import WANTS_SLIDES
from da_app.registry import load_blocks
from da_tool_document.md_blocks import Table, parse_markdown
from da_tool_document.office_writer import write_file
from da_tool_document.pptx_file import markdown_to_pptx

SAMPLES = sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples", "office", "*.md")))


def slides_of(text):
    return list(Presentation(io.BytesIO(markdown_to_pptx(text=text))).slides)


def title_of(slide):
    return slide.shapes.title.text_frame.text if slide.shapes.title is not None else ""


# 한 장의 글 전부 (쪽 번호는 뺌)
def text_of(slide):
    texts = []
    for shape in slide.shapes:
        if shape.has_table:
            texts.extend(cell.text_frame.text for row in shape.table.rows for cell in row.cells)
        elif "Slide Number" not in shape.name:
            texts.append(shape.text_frame.text)
    return "\n".join(texts)


def letters(text):
    return re.sub(r"[\s*#|•\-]", "", text)


# 도형이 화면 안에 있고 서로 겹치지 않는지
def check_places(text):
    show = Presentation(io.BytesIO(markdown_to_pptx(text=text)))
    for slide in show.slides:
        ids = [shape.shape_id for shape in slide.shapes]
        assert len(ids) == len(set(ids))
        bottom = 0
        for shape in sorted((one for one in slide.shapes if "Slide Number" not in one.name), key=lambda one: one.top):
            assert shape.left >= 0 and shape.left + shape.width <= show.slide_width
            assert shape.top >= bottom and shape.top + shape.height <= show.slide_height
            bottom = shape.top + shape.height


def test_cover_and_one_slide_per_heading():
    slides = slides_of("# 교육 안내\n2026-12-31\n\n## 목적\n- 하나\n- 둘\n\n## 일정\n- 셋\n- 넷")
    assert [title_of(slide) for slide in slides] == ["교육 안내", "목적", "일정"]
    assert "2026-12-31" in text_of(slides[0])


# 표지로 볼 큰 제목이 없으면 표지를 만들지 않음 · 제목이 아예 없어도 글은 들어감
def test_without_cover():
    assert [title_of(slide) for slide in slides_of("## 목적\n- 하나\n\n## 일정\n- 둘")] == ["목적", "일정"]
    assert text_of(slides_of("그냥 글")[0]) == "그냥 글"


def test_short_items_become_one_table():
    slides = slides_of("# 보고\n\n## 교육명\n신입 교육\n\n## 장소\n[확인 필요]\n\n## 강사\n**홍길동**\n\n## 내용\n- 하나\n- 둘")
    assert [title_of(slide) for slide in slides] == ["보고", "보고", "내용"]
    [table] = [shape.table for shape in slides[1].shapes if shape.has_table]
    assert [[cell.text_frame.text for cell in row.cells] for row in table.rows] == [["교육명", "신입 교육"], ["장소", "[확인 필요]"], ["강사", "홍길동"]]


def test_long_content_continues():
    slides = slides_of("# 보고\n\n## 의견\n" + "\n".join(f"- {index}번 의견입니다" for index in range(60)))
    assert [title_of(slide) for slide in slides[1:4]] == ["의견", "의견 (2)", "의견 (3)"]


# 이어진 장의 표에도 머리줄이 있음
def test_table_header_repeats():
    slides = slides_of("# 표\n\n## 비용\n| 항목 | 금액 |\n|---|---|\n" + "\n".join(f"| 항목{index} | {index} |" for index in range(60)))
    tables = [shape.table for slide in slides for shape in slide.shapes if shape.has_table]
    assert len(tables) > 1 and all(table.cell(0, 0).text_frame.text == "항목" for table in tables)
    assert sum(len(table.rows) - 1 for table in tables) == 60


# 견본 글의 글자가 하나도 빠지지 않고 화면 안에 들어감
@pytest.mark.parametrize("path", SAMPLES, ids=os.path.basename)
def test_samples_keep_all_text(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    check_places(text)
    shown = letters("\n".join(text_of(slide) for slide in slides_of(text)))
    for block in parse_markdown(text=text):
        parts = [cell for row in block.rows for cell in row] if isinstance(block, Table) else [line.text for line in getattr(block, "lines", [])] or [block.text]
        for part in parts:
            for word in part.split():
                assert letters(word) in shown


# 아주 긴 문단 · 칸 · 제목을 아무렇게나 섞어도 끝나고, 글자 수가 맞고, 화면을 넘지 않음
@pytest.mark.parametrize("seed", range(16))
def test_random_documents(seed):
    rng = random.Random(seed)

    def words(count):
        return " ".join("".join(rng.choice("가나다라마바사abcW12") for _ in range(rng.choice([1, 2, 3, 4, 5, 6, 8, 200]))) for _ in range(count))
    lines = ["# 표지", "", "## 첫 장", ""]
    for _ in range(rng.randint(1, 12)):
        kind = rng.choice(["heading", "small", "list", "text", "table"])
        if kind in ["heading", "small"]:
            lines += [("## " if kind == "heading" else "### ") + words(rng.choice([1, 4])), ""]
        elif kind == "list":
            lines += [f"- {words(rng.choice([1, 10, 40]))}" for _ in range(rng.randint(1, 9))] + [""]
        elif kind == "text":
            lines += [words(rng.choice([1, 30, 150])), ""]
        else:
            columns = rng.randint(1, 9)
            rows = [[words(rng.choice([1, 1, 5, 20])) for _ in range(columns)] for _ in range(rng.randint(1, 12))]
            lines += ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * columns] + ["| " + " | ".join(row) + " |" for row in rows[1:]] + [""]
    text = "\n".join(lines)
    check_places(text)
    shown = letters("\n".join(text_of(slide) for slide in slides_of(text)))
    source = letters("\n".join(line for line in lines if not line.startswith("|---")))
    for letter in "가나다라마바사":                                 # 되풀이한 제목 · 머리줄 때문에 많을 수는 있어도 적으면 안 됨
        assert shown.count(letter) >= source.count(letter)


# 매크로 · 바깥 연결이 없음, 넣을 수 없는 글자는 거부
def test_safe_file():
    with zipfile.ZipFile(io.BytesIO(write_file(name="a.pptx", text="# 제목\n\n[링크](http://example.com) =1+1"))) as archive:
        assert not any("vba" in name.lower() or "embeddings" in name for name in archive.namelist())
        assert all(b'TargetMode="External"' not in archive.read(name) for name in archive.namelist() if name.endswith(".rels"))
    with pytest.raises(ValueError):
        markdown_to_pptx(text="제목\x01")


# 도구로 저장 · 승인 화면의 설명
async def test_create_document(tmp_path):
    settings = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path)}}
    [block] = load_blocks(tools_config=settings, ports={}, groups=["all"], index_groups=["all"], notify=print)
    args = {"file_name": "발표.pptx", "content": "# 발표\n\n## 목적\n- 하나"}
    assert "파워포인트 문서로 바꿔 저장" in block.block.approval_reason(tool_name="create_document", args=args, user_texts=[])
    await block.tools[0].ainvoke(args)
    assert len(Presentation(str(tmp_path / "발표.pptx")).slides) == 2


# 문서중앙화에도 파워포인트로 만들어 커넥터에 넘김 (커넥터 0.9.0 부터 받음, MC-009)
async def test_mpower_save_sends_slides():
    sent = []

    class Saver:
        async def save_new(self, folder, name, data):
            sent.append((folder, name, data))
            return "저장했습니다"
    settings = {"enabled": ["mpower_save"], "mpower_save": {"block": "da_tool_mpower.save_block:MpowerSaveBlock"}}
    [block] = load_blocks(tools_config=settings, ports={"mpower_saver": Saver(), "file_writer": write_file}, groups=[], index_groups=[], notify=print)
    answer = await block.tools[0].ainvoke({"file_name": "발표.pptx", "content": "# 발표\n\n## 목적\n- 하나 [m_605694cf13de6bd5]"})
    assert answer == "저장했습니다"
    [(folder, name, data)] = sent
    assert (folder, name) == ("내 폴더", "발표.pptx")
    slides = list(Presentation(io.BytesIO(data)).slides)
    assert [title_of(slide) for slide in slides] == ["발표", "목적"] and "m_6056" not in text_of(slides[1])       # 근거 번호는 뺌


def test_format_words():
    allowed = [".docx", ".hwpx", ".pptx", ".md", ".txt"]
    assert [read_extension(text=text, allowed=allowed) for text in ["파워포인트로", "PPT 로", "피피티로 만들어", "워드로", "발표 준비"]] == [".pptx", ".pptx", ".pptx", ".docx", ""]


# 파워포인트로 달라는 말일 때만 워드 · 한글 양식을 권하지 않음
def test_wants_slides():
    wanted = ["교육 결과를 파워포인트 발표자료로 만들어줘", "교육결과보고서 PPT로 작성해줘", "피피티 만들어줘", "발표자료 초안 작성해줘", "교육 보고 ppt 파일로 저장해줘"]
    not_wanted = ["교육결과보고서 작성해줘", "이 ppt 보고 결과보고서 써줘", "발표자료 내용으로 보고서 작성해줘", "발표자료로부터 회의록 작성해줘", "워드로 써줘"]
    assert all(WANTS_SLIDES.search(text) is not None for text in wanted)
    assert all(WANTS_SLIDES.search(text) is None for text in not_wanted)
