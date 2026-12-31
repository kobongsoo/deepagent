#----------------------------------------------------------------------
# 평가 문항 자동 만들기 시험 (DA-042) — 가짜 모델로, 모델 서버 · 색인 없이
#----------------------------------------------------------------------
import json
import os
import random
import re
import sys
from collections import Counter
from datetime import date
from types import SimpleNamespace

import pytest
from docx import Document
from langchain_core.messages import AIMessage

from da_app import eval_cli
from da_app.config import PROJECT_ROOT, load_config
from da_app.eval import pick_measures, read_measure_file
from da_app.eval.gen import (NOT_FOUND_TEXT, accept_texts, check_candidate, check_folders, count_kinds, docx_paragraphs, gen_settings, is_absent,
                             is_revision_good, make_doc, make_revision, pick_other_value, read_questions, run_gen, single_value, write_value)
from da_core import ConfigError, FileText, PortError

sys.path.insert(0, os.path.join(PROJECT_ROOT, "tests", "gen_samples"))
from make_gen_samples import DOCS, make_samples


# docx · txt 를 읽는 가짜 파서 (표는 '| a | b |' 줄로 => 진짜 파서와 같은 모양)
class PlainParser:
    async def read_text(self, path, timeout_sec, max_ocr_pages):
        if not path.endswith(".docx"):
            with open(path, encoding="utf-8") as f:
                return FileText(text=f.read())
        document = Document(path)
        lines = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            lines += ["| " + " | ".join(cell.text for cell in row.cells) + " |" for row in table.rows]
        return FileText(text="\n".join(lines))


# 문서의 문장마다 사실 하나를 내는 가짜 모델 => 일부러 틀린 후보도 섞음
class FactModel:
    def __init__(self):
        self.calls = 0

    async def ainvoke(self, messages, **kwargs):
        self.calls += 1
        request = messages[-1].content
        title = request.split("[문서 제목]\n")[1].split("\n")[0]
        if "적혀 있지 않은 항목" in messages[0].content:
            rows = [{"subject": "야간 경비 인원수", "question": f'{title}의 야간 경비 인원수는?'}, {"subject": "계약금액", "question": f'{title}의 계약금액은?'}]
            return AIMessage(content=f'```json\n{json.dumps(rows, ensure_ascii=False)}\n```')
        rows:list = [{"subject": "지어낸 값", "question": f'{title}의 지어낸 값은?', "value": "777만원", "quote": "문서에 없는 문장은 777만원이다"},
                     {"subject": "연락처", "question": f'{title}의 전화번호는?', "value": "02-555-0142", "quote": "담당자 연락처: 02-555-0142"}, "모양이 틀린 줄"]
        for number, line in enumerate(request.split("[문서]\n")[1].split("\n")):
            found = re.search(r"\d[\d,억 ]*만원|\d+(?:\.\d+)?%|\d{4}년 \d+월 \d+일", line)
            if found is not None:
                rows.append({"subject": f'항목{number}', "question": f'{title}의 항목{number}은(는) 얼마인가?', "value": found.group(), "quote": line})
        return AIMessage(content="뽑은 사실입니다.\n" + json.dumps(rows, ensure_ascii=False))


@pytest.fixture
def docs_dir(tmp_path):
    make_samples(str(tmp_path / "docs"))
    return str(tmp_path / "docs")


def args_for(docs_dir, out, **changes):
    values = {"action": "gen", "names": [], "docs": docs_dir, "out": str(out), "n": 20, "unanswerable": None, "revisions": None, "distractors": None, "seed": 7,
              "format": "docx", "keep": False, "customer": "", "consent": "", "owner": "", "list_kept": False}
    return SimpleNamespace(**{**values, **changes})


# 파서가 고장 나 하나도 못 읽으면 까닭을 알림
def test_reason_when_nothing_was_read(docs_dir, tmp_path):
    class BrokenParser:
        async def read_text(self, **kwargs):
            raise PortError(service="library", message="라이브러리를 열 수 없음")
    with pytest.raises(ConfigError, match="10건을 읽지 못함.*라이브러리를 열 수 없음"):
        run_gen(config=config_for(tmp_path), args=args_for(docs_dir, tmp_path / "out"), notify=print, model=FactModel(), parser=BrokenParser())


def config_for(tmp_path, **gen)->dict:
    config = load_config()
    config["llm"]["base_url"] = "http://127.0.0.1:1/v1"
    config["eval"]["gen"] = {**config["eval"]["gen"], "keep_dir": str(tmp_path / "보관"), **gen}
    config["web"]["search"]["index_roots"] = [str(tmp_path / "색인")]
    config["trace"]["dir"] = str(tmp_path / "logs")
    return config


def generate(tmp_path, docs_dir, out="gen_a", config=None, **changes)->tuple[int, str]:
    out_dir = tmp_path / out
    code = run_gen(config=config or config_for(tmp_path), args=args_for(docs_dir, out_dir, **changes), notify=lambda text: None, model=FactModel(), parser=PlainParser())
    return code, str(out_dir)


def candidate(**changes)->dict:
    return {"subject": "계약금액", "question": "누리 계약의 계약금액은?", "value": "1억 2,000만원", "quote": "계약금액은 1억 2,000만원으로 한다", **changes}


DOC = make_doc(name="누리 계약.docx", path="/x/누리 계약.docx", text="제1조 목적을 정한다.\n제2조 (금액) 계약금액은  1억 2,000만원으로 한다.\n담당자 연락처: 02-555-0142\n선급금은 30%로 한다.")


#----------------------------------------------------------------------
# 사실 확인
#----------------------------------------------------------------------
def test_good_candidate():
    fact, reason = check_candidate(doc=DOC, candidate=candidate())
    assert (reason, fact.loc, fact.value, fact.known.value) == ("", 2, "1억 2,000만원", (120000000,))


@pytest.mark.parametrize("changes, reason", [
    ({"quote": "계약금액은 1억 3,000만원으로 한다", "value": "1억 3,000만원"}, "근거 문장이 원문에 없음"),
    ({"value": "1억 5,000만원"}, "값이 근거 문장에 없음"),
    ({"question": "계약금액 120,000,000원은 맞는가?"}, "질문에 답이 들어 있음"),
    ({"question": "계약금액은 얼마이며 기간은 몇 개월인가?"}, "한 번에 두 가지를 물음"),
    ({"subject": "담당자 연락처", "value": "02-555-0142", "quote": "담당자 연락처: 02-555-0142"}, "개인정보"),
    ({"subject": "번호", "value": "02-555-0142", "quote": "담당자 연락처: 02-555-0142"}, "개인정보"),
    ({"subject": "번호", "value": "900101-1234567"}, "개인정보"),
    ({"value": 5}, "모양이 틀림"), ({"value": "가" * 50}, "값이 너무 길거나 근거 문장이 짧음")])
def test_bad_candidate(changes, reason):
    assert check_candidate(doc=DOC, candidate=candidate(**changes)) == (None, reason)


def test_accept_and_write_value():
    assert accept_texts(value="1억 2,000만원", known=single_value("1억 2,000만원")) == ["1억 2,000만원", "120,000,000원", "120000000"]
    assert "2026-03-01" in accept_texts(value="2026년 3월 1일", known=single_value("2026년 3월 1일"))
    assert accept_texts(value="36개월", known=None) == ["36개월"]
    assert [write_value("money", (89000000,), "7만원"), write_value("money", (55000,), "3만원"), write_value("money", (200000000,), "1억")] == ["8,900만원", "55,000원", "2억원"]


def test_other_value_is_new():
    fact, _ = check_candidate(doc=DOC, candidate=candidate())
    used = [single_value(text) for text in ["9,600만원", "1억 800만원", "1억 3,200만원", "1억 4,400만원"]]
    assert pick_other_value(fact=fact, used=used, rng=random.Random(1)) == "1억 5,600만원"
    assert pick_other_value(fact=fact, used=used + [single_value("1억 5,600만원")], rng=random.Random(1)) is None


def test_absent():
    assert is_absent(subject="하도급 승인 절차", docs=[DOC]) is True
    assert is_absent(subject="계약 금액", docs=[DOC]) is False                 # 띄어 썼을 뿐 문서에 있음
    assert is_absent(subject="연락처 금액", docs=[DOC]) is False              # 낱말이 모두 문서에 있음 => 답이 있을 수 있음
    assert is_absent(subject="선급금", docs=[DOC]) is False and is_absent(subject="", docs=[DOC]) is False


#----------------------------------------------------------------------
# 개정판
#----------------------------------------------------------------------
def _docx(path, paragraphs, cell=""):
    document = Document()
    for runs in paragraphs:
        paragraph = document.add_paragraph()
        for text in runs:
            paragraph.add_run(text).bold = text.startswith("1억")
    if cell != "":
        document.add_table(rows=1, cols=1).rows[0].cells[0].text = cell
    document.save(path)


def test_revision_keeps_format_and_original(tmp_path):
    path = str(tmp_path / "누리 계약.docx")
    _docx(path, [["제1조 목적을 정한다."], ["계약금액은 ", "1억 2,0", "00만원", "으로 한다"]])
    before = open(path, "rb").read()
    doc = make_doc(name="누리 계약.docx", path=path, text="제1조 목적을 정한다.\n계약금액은 1억 2,000만원으로 한다")
    fact, _ = check_candidate(doc=doc, candidate=candidate())
    variant = make_revision(doc=doc, changes=[(fact, "1억 800만원")], folder=str(tmp_path))
    made = Document(variant.path)
    texts = [paragraph.text for paragraph in made.paragraphs]
    assert texts == [f'[개정판] 시행일 {variant.effective} — 이전 판을 대신한다.', "제1조 목적을 정한다.", "계약금액은 1억 800만원으로 한다"]
    assert [run.bold for run in made.paragraphs[2].runs if run.text] == [False, True, False]
    assert open(path, "rb").read() == before


def test_revision_in_table_and_twice(tmp_path):
    path = str(tmp_path / "누리 계약.docx")
    doc = make_doc(name="누리 계약.docx", path=path, text="목적\n| 계약금액은 1억 2,000만원으로 한다 |")
    fact, _ = check_candidate(doc=doc, candidate=candidate())
    _docx(path, [["목적"]], cell="계약금액은 1억 2,000만원으로 한다")
    variant = make_revision(doc=doc, changes=[(fact, "1억 800만원")], folder=str(tmp_path / ""))
    assert "계약금액은 1억 800만원으로 한다" in [paragraph.text for paragraph in docx_paragraphs(Document(variant.path))]
    _docx(path, [["총 1억 2,000만원"]], cell="계약금액은 1억 2,000만원으로 한다")            # 두 곳에 있으면 답이 하나로 정해지지 않음
    assert make_revision(doc=doc, changes=[(fact, "1억 800만원")], folder=str(tmp_path)) is None


def test_revision_check():
    old = single_value("1억 2,000만원")
    original = ["목적", "금액은 1억 2,000만원"]
    assert is_revision_good(original=original, revised=["개정", "목적", "금액은 1억 800만원"], changes=[(2, old, "1억 800만원")]) == ""
    for revised, reason in [(["목적", "금액은 1억 800만원", "옛 120,000,000원"], "개정판에 옛 값이 남음"), (["목적", "금액은 미정"], "개정판에 새 값이 없음"),
                            (["다른 목적", "금액은 1억 800만원"], "개정판에서 다른 글도 바뀜")]:
        assert is_revision_good(original=original, revised=revised, changes=[(2, old, "1억 800만원")]) == reason


#----------------------------------------------------------------------
# 처음부터 끝까지
#----------------------------------------------------------------------
def test_generate_whole_set(tmp_path, docs_dir):
    before = {name: open(os.path.join(docs_dir, name), "rb").read() for name in os.listdir(docs_dir)}
    code, out_dir = generate(tmp_path, docs_dir)
    items = read_questions(out_dir)
    assert code == 0 and Counter(item["kind"] for item in items) == {"fact": 8, "revision": 4, "distractor": 4, "unanswerable": 4}
    assert before == {name: open(os.path.join(docs_dir, name), "rb").read() for name in os.listdir(docs_dir)}       # 원본은 그대로

    # 1) 정답이 근거 문서에 있고, 옛 값 · 메모의 값과 다름
    texts:dict = {}
    for kind in ["원본", "생성"]:
        for name in os.listdir(f'{out_dir}/docs/{kind}'):
            path = f'{out_dir}/docs/{kind}/{name}'
            texts[f'{kind}/{name}'] = "\n".join(paragraph.text for paragraph in docx_paragraphs(Document(path))) if name.endswith(".docx") else open(path, encoding="utf-8").read()
    whole = "\n".join(texts.values())
    for item in items:
        if item["kind"] == "unanswerable":
            assert item["answer"] == NOT_FOUND_TEXT and item["accept"] == [] and "야간 경비" not in whole
            continue
        assert item["answer"] in texts[item["evidence"][0]["doc"]] and set(item["accept"]).isdisjoint(item["wrong"])
        assert (item["kind"] == "revision") is item["evidence"][0]["doc"].startswith("생성/")
        for wrong in item["wrong"][:1]:
            assert wrong in whole and wrong not in texts[item["evidence"][0]["doc"]]
        assert "777" not in item["answer"] and "555" not in item["answer"]
    # 2) 보고서 · 번호
    report = open(f'{out_dir}/report.md', encoding="utf-8").read()
    assert "| 근거 문장이 원문에 없음 | 10 |" in report and "| 개인정보 | " in report and "seed 7" in report and "| 합계 | 20 | 20 |" in report
    assert [item["id"] for item in items] == [f'q{number:03d}' for number in range(1, 21)]


def test_same_seed_same_list(tmp_path, docs_dir):
    first, second, other = [read_questions(generate(tmp_path, docs_dir, out=name, seed=seed)[1]) for name, seed in [("a", 7), ("b", 7), ("c", 8)]]
    assert first == second and first != other


def test_partial(tmp_path, docs_dir, capsys):
    code, out_dir = generate(tmp_path, docs_dir, n=200)
    items = read_questions(out_dir)
    absent = sum(item["kind"] == "unanswerable" for item in items)
    assert code == 1 and "만들지 못했습니다" in capsys.readouterr().out
    assert absent == round((len(items) - absent) * 40 / 160)                 # 모자라도 답 없음 비율은 그대로


def test_count_kinds():
    settings = gen_settings({})
    assert count_kinds(n=30, unanswerable=0.2, revisions=None, distractors=None, settings=settings) == {"fact": 12, "revision": 6, "distractor": 6, "unanswerable": 6}
    assert count_kinds(n=10, unanswerable=0, revisions=0, distractors=1, settings=settings) == {"fact": 9, "revision": 0, "distractor": 1, "unanswerable": 0}
    for options in [{"n": 0}, {"unanswerable": 1.0}, {"revisions": 40}, {"distractors": -1}]:
        with pytest.raises(ConfigError):
            count_kinds(**{"n": 30, "unanswerable": 0.2, "revisions": None, "distractors": None, "settings": settings, **options})
    assert gen_settings({}) == load_config()["eval"]["gen"]


#----------------------------------------------------------------------
# 시작 거부
#----------------------------------------------------------------------
def test_refuse_external_model(tmp_path, docs_dir):
    config = config_for(tmp_path)
    config["llm"]["base_url"] = "https://api.example.com/v1"
    with pytest.raises(ConfigError, match="사내 주소가 아님"):
        generate(tmp_path, docs_dir, config=config)
    assert not (tmp_path / "gen_a").exists()
    config["eval"]["gen"]["allowed_hosts"] = ["api.example.com"]
    assert generate(tmp_path, docs_dir, config=config)[0] == 0


def test_refuse_folders(tmp_path, docs_dir):
    (tmp_path / "색인").mkdir()
    (tmp_path / "찬 폴더").mkdir()
    (tmp_path / "찬 폴더" / "a.txt").write_text("가")
    (tmp_path / "바로가기").symlink_to(docs_dir)
    for out, words in [("docs/out", "겹칩니다"), ("바로가기/out", "겹칩니다"), ("색인/out", "색인하는 폴더"), ("찬 폴더", "비어 있지"), (os.path.join(PROJECT_ROOT, "tests", "gen_x"), "저장소 안")]:
        with pytest.raises(ConfigError, match=words):
            generate(tmp_path, docs_dir, out=out)
    with pytest.raises(ConfigError, match="문서 폴더가 없음"):
        check_folders(docs_dir=str(tmp_path / "없음"), out_dir=str(tmp_path / "o"), index_roots=[], repo=PROJECT_ROOT)


#----------------------------------------------------------------------
# 보관
#----------------------------------------------------------------------
def test_keep_and_list(tmp_path, docs_dir, capsys):
    config = config_for(tmp_path)
    keep = {"keep": True, "customer": "견본사", "consent": "2026-01-05", "owner": "홍길동"}
    for out in ["a", "b"]:
        assert generate(tmp_path, docs_dir, out=out, config=config, **keep)[0] == 0
    folders = sorted(os.listdir(tmp_path / "보관" / "견본사"))
    assert len(folders) == 2 and folders[1] == folders[0] + "-2"             # 같은 날 또 만들어도 덮지 않음
    note = json.loads((tmp_path / "보관" / "견본사" / folders[0] / "keep.json").read_text(encoding="utf-8"))
    assert (note["consent_date"], note["owner"], note["questions"]) == ("2026-01-05", "홍길동", 20) and note["docs_fingerprint"].startswith("sha256:")
    assert (date.fromisoformat(note["keep_until"]) - date.today()).days == 365

    note["keep_until"] = "2020-01-01"
    (tmp_path / "보관" / "견본사" / folders[0] / "keep.json").write_text(json.dumps(note), encoding="utf-8")
    (tmp_path / "보관" / "견본사" / "기록 없음").mkdir()
    capsys.readouterr()
    assert run_gen(config=config, args=args_for("", "", list_kept=True), notify=print) == 0
    shown = capsys.readouterr().out
    assert shown.count("[기한 지남]") == 1 and shown.count("[확인 필요]") == 1 and "직접 지워" in shown and len(os.listdir(tmp_path / "보관" / "견본사")) == 3


@pytest.mark.parametrize("changes, words", [
    ({"keep": True, "customer": "견본사"}, "동의"), ({"keep": True, "consent": "2026-01-05"}, "--customer"), ({"keep": True, "customer": "../밖", "consent": "2026-01-05"}, "--customer"),
    ({"keep": True, "customer": "견본사", "consent": "2999-01-01"}, "오늘보다"), ({"keep": True, "customer": "견본사", "consent": "1월 5일"}, "모양"), ({"customer": "견본사"}, "--keep")])
def test_keep_refused(tmp_path, docs_dir, changes, words):
    with pytest.raises(ConfigError, match=words):
        generate(tmp_path, docs_dir, **changes)
    assert not (tmp_path / "gen_a").exists() and not (tmp_path / "보관").exists()


def test_keep_dir_in_repo_is_refused(tmp_path, docs_dir):
    with pytest.raises(ConfigError, match="저장소 안"):
        generate(tmp_path, docs_dir, config=config_for(tmp_path, keep_dir=os.path.join(PROJECT_ROOT, "보관")), keep=True, customer="견본사", consent="2026-01-05")


#----------------------------------------------------------------------
# eval 이 만든 세트를 읽음
#----------------------------------------------------------------------
def test_measure_file(tmp_path, docs_dir):
    _, out_dir = generate(tmp_path, docs_dir)
    measure = pick_measures({"suites": {"우리": [f'{out_dir}/measure.toml']}}, suite="우리")[0]
    assert (measure.name, measure.script, measure.args, measure.counts_citation) == ("gen_gen_a", "measure_generated.py", ["--set", out_dir], True)
    (tmp_path / "나쁜.toml").write_text('script = "../../위험.py"', encoding="utf-8")
    for path in ["나쁜.toml", "없음.toml"]:
        with pytest.raises(ConfigError):
            read_measure_file(str(tmp_path / path))


def test_gen_options_only_for_gen(tmp_path):
    with pytest.raises(ConfigError, match="eval gen 에만"):
        eval_cli.run_eval(config={}, args=args_for("x", "y", action="list"), notify=print)


def test_samples_are_ten():
    assert len(DOCS) == 10
