#----------------------------------------------------------------------
# 권한 진단 시험 (DA-033) — 판정 · 이름 감춤 · 종료 코드 · 묻는 횟수 · 기록 (가짜 커넥터, 서버 없이)
#----------------------------------------------------------------------
import glob
import json
import time

import pytest

from da_app import cli
from da_app.acl_check import AclIdError, acl_check_settings, clean_ids
from da_app.policy import POLICY_KEY, PolicyReport
from da_core import ConfigError, PortError, make_doc_id
from da_retrieve import Retriever, can_view
from fake_connector import doc_id_of, make_scope
from fakes import FakeEmbedder, FakeReranker, FakeStore
from test_mpower_index import chat, good_config, server          # noqa: F401 (같은 준비물)

LOCAL_ID = "d_" + "a" * 16
SECRETS = ["원가분석", "회의록", "분기 원가", "프로젝트", "신제품", "재무"]      # 색인한 파일 · 폴더 이름의 조각


#######################################################################################################
# 1. 규칙 · 번호 · 설정
#######################################################################################################
# 진단의 규칙 = 검색 · 열기의 규칙 (T003). 그룹이 빈 문서는 검색 · 열기에는 안 나오고, 파일을 바로 읽는 길만 막지 않음
@pytest.mark.parametrize("acl_groups, groups, is_visible, is_file_blocked", [
    (["인사"], ["all"], False, True), (["인사"], ["인사", "all"], True, False), (["all"], ["all"], True, False),
    ([], ["all"], False, False), (None, ["all"], False, False), (["all"], [], False, True)])
async def test_rule_is_the_one_search_uses(acl_groups, groups, is_visible, is_file_blocked):
    path = "/규정/여비.md"
    doc_id = make_doc_id(path)
    store = FakeStore()
    row = {"_id": "c1", "doc_id": doc_id, "doc_title": "여비", "text": "숙박비 9만원", "section_id": 0, "body_hash": "b", "acl_groups": acl_groups or []}
    await store.replace_document({"_id": doc_id, "title": "여비", "acl_groups": acl_groups, "content_hash": "h"}, [row], "숙박비 9만원")
    retriever = Retriever(store=store, embedder=FakeEmbedder(), reranker=FakeReranker())
    assert can_view(acl_groups=acl_groups, groups=groups) is is_visible
    assert (len((await retriever.search(query="숙박비", top_k=5, groups=groups)).hits) > 0) is is_visible
    assert ((await retriever.get_document(doc_id=doc_id, groups=groups)).state == "ok") is is_visible
    assert ((await retriever.check_file(path=path, content_hash="h", groups=groups)).state == "forbidden") is is_file_blocked


def test_ids_are_cleaned():
    assert clean_ids([f'[{LOCAL_ID}]', LOCAL_ID, " F2026_01-a ", doc_id_of("F1")], max_ids=3) == [LOCAL_ID, "F2026_01-a", doc_id_of("F1")]
    for wrong in ["", "d_12", "D_" + "a" * 16, "m_" + "z" * 16, "f_" + "a" * 16, "규정.hwp", "a.hwp", "../x", "-x", "F 1", "F" * 200]:
        with pytest.raises(AclIdError, match="모양"):
            clean_ids([wrong], max_ids=50)
    with pytest.raises(AclIdError, match="2개까지만"):
        clean_ids(["F1", "F2", "F3"], max_ids=2)


@pytest.mark.parametrize("section", [{"enabled": "yes"}, {"max_ids": 0}, {"max_ids": 1.5}, {"max_ids": True}, {"slow_sec": 0}, {"slow_sec": "2"}])
def test_wrong_settings(section):
    with pytest.raises(ConfigError, match="acl_check"):
        acl_check_settings({"acl_check": section})


#######################################################################################################
# 2. 명령
#######################################################################################################
@pytest.fixture
def acl(server, chat, good_config, capsys, monkeypatch):         # noqa: F811
    config, _ = good_config
    chat('/mpower index "프로젝트/신제품 기획"', answers=["y\n"])          # F1 · F2 · F11 이 색인됨
    server.reset_count()

    def run(*args):
        code = cli.main(["acl", "check", *args])
        output = capsys.readouterr()
        return code, output.out, output.err
    run.config, run.stores, run.chat = config, chat.stores, chat

    def last_line():
        with open(sorted(glob.glob(config["trace"]["dir"] + "/runs-*.jsonl"))[-1], encoding="utf-8") as f:
            return f.read().strip().split("\n")[-1]
    run.last_line = last_line
    return run


def checks(server)->list:                                         # noqa: F811
    return [values for name, values in server.works if name == "check"]


def test_allowed(server, acl):                                    # noqa: F811
    start_time = time.monotonic()
    code, out, _ = acl("--connect", "F1")
    assert time.monotonic() - start_time < 1                      # SC-003 (가짜 커넥터)
    assert code == 0 and "관리서버 판정: 허용 · 확인 " in out and "초 · 「원가분석_v3.txt」" in out and "청크 " in out
    code, out, _ = acl("--connect", "--json", doc_id_of("F1"))
    row = json.loads(out)["rows"][0]
    assert code == 0 and (row["verdict"], row["kind"], row["title"], row["status"]) == ("allowed", "mpower", "원가분석_v3.txt", "ok")
    assert row["checked_at"][10] == "T" and isinstance(row["latency_sec"], float)


def assert_no_names(acl, *texts):
    for text in [*texts, acl.last_line()]:
        assert not any(secret in text for secret in SECRETS), text


# 권한을 잃음 => 거부. 이름 · 폴더는 화면 · JSON · 기록 어디에도 없음 (SC-002)
def test_denied_hides_name(server, acl):                          # noqa: F811
    server.folder("P1A").change(rights=0)
    for options in [[], ["--json"]]:
        code, out, err = acl("--connect", *options, "F1")
        assert code == 0
        assert_no_names(acl, out, err)
    row = json.loads(out)["rows"][0]
    assert (row["verdict"], row["title"], row["chunks"], row["status"]) == ("denied", "", 0, "")
    assert "거부 (이유는 관리서버가 알려 주지 않음)" in acl("--connect", "F1")[1]


# 확인하지 못함 : 503 · 모양 틀림 · 연결 안 됨 · 색인 허락 없음 · 색인 DB 꺼짐
def test_unknown(server, acl, monkeypatch):                       # noqa: F811
    from da_adapters import ConnectorLink
    from da_core import MpowerError

    def expect(code_text, *options):
        code, out, err = acl(*options, "F1")
        assert code == 2 and f'확인 못 함 ({code_text}' in out and "0건으로 다룹니다" in out, out
        assert_no_names(acl, out, err)
        assert json.loads(acl.last_line())["rows"][0]["verdict"] == "unknown"

    # 연결 안 됨 => 허용 화면을 스스로 열지 않음 (FR-009)
    page_count = len(acl.chat.person.pages)
    expect("문서중앙화에 연결 안 됨")
    assert len(acl.chat.person.pages) == page_count and server.works == []

    # 관리서버 503 
    original = server.do_check

    def broken(files):
        raise MpowerError("network", "서버와 통신하지 못했습니다 (원가분석)")
    monkeypatch.setattr(server, "do_check", broken)
    expect("network", "--connect")
    monkeypatch.setattr(server, "do_check", original)

    # 400 (계약 예시 index_wrong_shape 와 같은 답)
    original_route = server._work

    def refuse_shape(path, headers, values):
        if path == "/index/check":
            return 400, "index_wrong_shape", {"code": "refused", "message": "요청의 모양이 다릅니다"}
        return original_route(path, headers, values)
    monkeypatch.setattr(server, "_work", refuse_shape)
    expect("network", "--connect")
    monkeypatch.setattr(server, "_work", original_route)

    # 200 인데 답의 모양이 틀림 => 거부로 보이면 안 됨
    for answer in [{"다른": "모양"}, {"files": [["하나만"]]}, {"files": None}]:
        with monkeypatch.context() as patched:
            patched.setattr(ConnectorLink, "index_check", lambda self, files, answer=answer: [(key, one) for key, one in answer["files"]])
            expect("커넥터의 답을 알아볼 수 없음", "--connect")

    # 허용 화면에서 색인 칸을 고르지 않음
    acl.chat.person.picks_index = False
    expect("색인을 허락받지 않은 연결", "--connect")
    acl.chat.person.picks_index = True

    # 문서중앙화 색인 DB 가 답하지 않음
    async def down(self):
        raise PortError("mongo", "꺼짐")
    monkeypatch.setattr(FakeStore, "list_documents", down)
    expect("문서중앙화 색인 DB", "--connect")


# 정책이 막았으면 연결도 묻기도 하지 않음 (DA-014)
def test_policy(server, acl):                                     # noqa: F811
    acl.config[POLICY_KEY] = PolicyReport(path="p", sha256="f" * 64, tools_deny=["mpower"], fixed_keys=["acl_check.enabled"])
    code, out, _ = acl("--connect", "F1")
    assert code == 2 and "관리자 정책으로 꺼짐" in out and server.works == []
    assert json.loads(acl.last_line())["policy_sha"] == "f" * 64
    acl.config["acl_check"]["enabled"] = False
    code, out, err = acl("F1")
    assert code == 1 and out == "" and "관리자 정책으로 잠김" in err


# 로컬 문서 : 문서 그룹과 보기 범위 (US1-4)
def test_local(acl):
    store = acl.stores["deepagent"]
    store.documents[LOCAL_ID] = {"_id": LOCAL_ID, "title": "연봉표", "status": "ok", "chunks": 3, "content_hash": "h", "acl_groups": ["인사"], "path": "/비밀/연봉표.hwp"}
    code, out, _ = acl(LOCAL_ID)
    assert code == 0 and "문서 그룹 인사 · 보기 범위 all · 판정: 안 보임 (겹치는 그룹 없음)" in out and "연봉표" not in out
    assert "연봉표" not in acl("--json", LOCAL_ID)[1] and "연봉표" not in acl.last_line()
    code, out, _ = acl("--groups", "인사", LOCAL_ID)
    assert code == 0 and "청크 3" in out and "보기 범위 인사,all · 판정: 보임 · 「연봉표」" in out
    assert "연봉표" not in acl.last_line()                          # 허용이어도 기록에는 이름이 없음
    store.documents[LOCAL_ID].update(acl_groups=[])
    assert "안 보임 (문서에 그룹이 없음)" in acl(LOCAL_ID)[1]
    store.documents[LOCAL_ID].update(acl_groups=["all"], content_hash=None, status="failed", chunks=0)
    assert "마지막 색인은 실패" in acl(LOCAL_ID)[1] and json.loads(acl("--json", LOCAL_ID)[1])["rows"][0]["verdict"] == "not_indexed"


# 여러 개를 한 번에 => 넣은 차례대로, 관리서버에는 한 번 (US3)
def test_many(server, acl):                                       # noqa: F811
    server.folder("P1B").change(rights=0)
    code, out, _ = acl("--connect", "F1", "F2", "d_" + "9" * 16, "F99")
    lines = out.strip().split("\n")
    assert code == 0 and ["허용" in lines[0], "거부" in lines[1], "색인에 없음" in lines[2], "색인 전" in lines[3]] == [True] * 4
    assert checks(server) == [[["0:P1A", "F1"], ["0:P1B", "F2"]]]
    server.reset_count()
    code, _, _ = acl("--connect", "F1", doc_id_of("F1"), "F2", "F11", *[f'F9{number}' for number in range(6)])
    assert code == 0 and len(checks(server)) == 1 and len(checks(server)[0]) == 3      # ID 10개, 같은 파일은 한 번만
    server.reset_count()
    assert acl("--connect", "F98")[0] == 0 and checks(server) == []                    # 색인에 없으면 묻지 않음
    acl.config["acl_check"]["max_ids"] = 2
    code, _, err = acl("F1", "F2", "F3")
    assert code == 1 and "2개까지만" in err
    assert acl("규정.hwp")[0] == 1


# 파일 하나가 색인 문서 여러 개면 모두, 늦은 답은 '[느림]'
def test_same_file_twice_and_slow(server, acl):                   # noqa: F811
    store = acl.stores[f'deepagent_mpower_{make_scope("hong")}']
    copied = "m_" + "0" * 16
    store.documents[copied] = {**store.documents[doc_id_of("F1")], "_id": copied, "folder_key": "0:다른폴더"}
    acl.config["acl_check"]["slow_sec"] = 0.1
    server.delay_sec = 0.12
    code, out, _ = acl("--connect", "F1")
    lines = out.strip().split("\n")
    assert code == 0 and len(lines) == 2 and "허용" in lines[0] and "거부" in lines[1] and all("[느림]" in line for line in lines)


#######################################################################################################
# 3. 기록 (US2)
#######################################################################################################
def test_record_and_history(server, acl, capsys, monkeypatch):     # noqa: F811
    server.folder("P1B").change(rights=0)
    acl("--connect", "F1", "F2", "F99")
    row = json.loads(acl.last_line())
    assert (row["kind"], row["ids"], row["status"]) == ("acl_check", ["F1", "F2", "F99"], "ok")
    assert [sorted(checked) for checked in row["rows"]] == [["checked_at", "error_code", "id", "kind", "latency_sec", "verdict"]] * 3
    assert_no_names(acl)                                          # 허용된 문서의 이름도 기록에는 없음

    assert cli.main(["history", "--source", "acl_check"]) == 0
    assert "권한 진단 3건 · 허용 1 · 거부 1 · 색인에 없음 1" in capsys.readouterr().out
    assert cli.main(["history", "--run", row["run_id"]]) == 0
    shown = capsys.readouterr().out
    assert "F2  거부 · 확인 " in shown and "도구를 쓰지 않음" not in shown

    # 기록 폴더에 쓸 수 없음 => 판정은 보이고 알림
    acl.config["trace"]["dir"] = __file__ + "/없는폴더"
    code, out, err = acl(LOCAL_ID)
    assert code == 0 and "색인에 없음" in out and "실행 기록을 남기지 못했습니다" in err
