#----------------------------------------------------------------------
# 파싱 보기 시험 — 실제 파서 (DA-032 SC-001). 라이브러리가 없으면 건너뜀
# - 보기의 청크가 색인이 만든 청크와 같은지, 색인 방법 지문이 실제 색인의 값과 같은지 본다
#----------------------------------------------------------------------
import json
import os

from da_adapters import StructDocParser
from da_app import cli
from da_app.app import App
from da_app.config import load_config
from da_app.parse_view import index_hash_now, make_doc_parser, make_view
from da_core import canonical_path, make_doc_id
from da_index import Indexer
from fakes import FakeEmbedder, FakeStore
from parse_samples import write_samples
from test_uni_store import _needs_library, config                               # noqa: F401 (pytest 가 씀)

DATASET = os.path.join(os.path.dirname(__file__), "../../dataset")
MAX_REAL_BYTES = 3 * 1024 * 1024


# 형식마다 문서 하나 => 만든 것(hwpx · docx)과, 있으면 자료 폴더의 가장 작은 것(hwp · pdf)
def sample_paths(folder)->dict[str, str]:
    paths = write_samples(folder)
    for extension in ["hwp", "pdf"]:
        found:list = []
        for place in ["정부문서", "회사문서_방해문서"]:
            for base, _, names in os.walk(os.path.join(DATASET, place)):
                found += [os.path.join(base, name) for name in names if name.lower().endswith("." + extension)]
        small = [path for path in found if os.path.getsize(path) < MAX_REAL_BYTES]
        if len(small) > 0:
            paths[extension] = min(small, key=os.path.getsize)
    return paths


async def test_same_chunks_as_indexer(config, tmp_path):                        # noqa: F811
    _needs_library(config)
    parser = make_doc_parser(config)
    embedder = FakeEmbedder()
    store = FakeStore()
    indexer = Indexer(parser=parser, embedder=embedder, store=store, extensions=[".hwp", ".hwpx", ".pdf", ".docx"])
    for path in sample_paths(tmp_path).values():
        view = make_view(parsed=await parser.parse(path), parser_version=parser.version(), chunk_fingerprint=parser.fingerprint())
        report = await indexer.index(path, ["all"])
        assert report.failed == [], path
        doc_id = make_doc_id(canonical_path(path))
        saved = store.chunks[doc_id]
        assert len(saved) > 0 and [(chunk["no"], chunk["text"]) for chunk in saved] == [(chunk["no"], chunk["text"]) for chunk in view["chunks"]]
    parser.close()


# UNI-INDEX 로 색인한 문서의 지문 · 청크 수와 같음. 청킹 설정을 바꾸면 달라짐 (FR-010)
async def test_index_hash_matches_uni(config, tmp_path):                        # noqa: F811
    _needs_library(config)
    path = write_samples(tmp_path)["hwpx"]
    app = App(config=config, notify=lambda _text: None)
    try:
        assert (await app.indexer.index(path, ["all"])).added == 1
        [document] = (await app.store.list_documents()).values()
    finally:
        await app.aclose()
    parser = make_doc_parser(config)
    view = make_view(parsed=await parser.parse(path), parser_version=parser.version(), chunk_fingerprint=parser.fingerprint())
    assert index_hash_now(parser=parser, config=config, groups=["all"]) == document["index_hash"] and document["chunks"] == view["chunk_count"]
    config["parser"]["chunk"]["tokens"] = 128
    other = StructDocParser(lib_path=config["parser"]["lib_path"], min_version="0.7.0", chunk_options=config["parser"]["chunk"])
    assert index_hash_now(parser=other, config=config, groups=["all"]) != document["index_hash"]


def test_command_with_real_parser(tmp_path, monkeypatch, capsys):
    _needs_library(load_config())
    paths = write_samples(tmp_path)
    (tmp_path / "프로그램.exe").write_bytes(b"MZ\x00\x01")
    local = load_config()
    local["tools"]["read"]["read_roots"] = [str(tmp_path)]
    local["trace"]["dir"] = str(tmp_path / "logs")
    monkeypatch.setattr(cli, "load_config", lambda _path: local)
    assert cli.main(["parse", paths["hwpx"], "--json"]) == 0
    view = json.loads(capsys.readouterr().out)
    [table] = [chunk for chunk in view["chunks"] if chunk["has_table"]]
    assert "70,000원" in table["text"] and view["format"] == "hwpx" and all(chunk["page_from"] is None for chunk in view["chunks"])
    assert cli.main(["parse", str(tmp_path / "프로그램.exe")]) == 1
    assert "코드" in capsys.readouterr().err                                     # 파서의 오류 코드와 이유
    local["parser"]["lib_path"] = "/없는/lib.dylib"
    assert cli.main(["parse", paths["hwpx"]]) == 2


