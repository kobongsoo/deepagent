#----------------------------------------------------------------------
# deepagent CLI
# - 설치 : uv pip install --python .venv/bin/python -r requirements.txt
# - 실행 : .venv/bin/deepagent index /docs/규정          (문서 색인)
#          .venv/bin/deepagent ask "숙박비 한도는?"        (한 번 묻기)
#          .venv/bin/deepagent chat                       (대화 — "/docs/규정 폴더 인덱싱해줘" 도 됨)
#          .venv/bin/deepagent chat --session 출장          (이름 붙인 대화 — 다음에 같은 이름으로 이어감, DA-001 T016)
#          .venv/bin/deepagent sessions [rm 출장]          (저장된 대화 보기 · 지우기)
#          .venv/bin/deepagent ask --connect "내 문서함에 뭐 있어?"   (문서중앙화에 연결해 묻기)
#          .venv/bin/deepagent status | tools | doctor
#          .venv/bin/deepagent parse 규정집.hwp [--issue 3 --kind table_broken] | parse --issues   (파서가 읽고 자른 결과 보기, DA-032)
#          .venv/bin/deepagent acl check d_70f5… F2026…   (이 문서가 왜 보이나 · 안 보이나, DA-033)
#          .venv/bin/deepagent mcp serve                  (다른 AI 클라이언트에 검색 도구 내주기, DA-017)
#          .venv/bin/deepagent recipe run 규정근거확인 "건강지원"   (적힌 도구 · 단계로만, DA-013)
#          .venv/bin/deepagent memory [show | edit | rm | path]   (질문마다 읽을 내 지침, DA-016)
#          .venv/bin/deepagent history [--run 3f2a]       (지난 실행 다시 보기, DA-008)
#          .venv/bin/deepagent schedule add --every "월 09:00" "이번 주 바뀐 규정을 요약해줘"   (예약, DA-011)
#          .venv/bin/deepagent schedule list | rm sch_01 | run sch_01
#          .venv/bin/deepagent web                        (브라우저 화면, 이 컴퓨터에서만, DA-010)
#          .venv/bin/deepagent eval --suite quick         (모델 평가 묶음 재기, 저장소 폴더에서만, DA-012)
#          .venv/bin/deepagent eval compare 앞결과 뒤결과 | eval list
# - 출력 : 답은 stdout, 진행 상황은 stderr
# - 종료 코드 : 0 정상 · 1 실행 오류 · 2 설정 · 서버 연결 오류 · 3 상한 도달 · 130 사용자가 중단
#----------------------------------------------------------------------
import argparse
import asyncio
import contextlib
import functools
import json
import os
import signal
import sys
import threading
from datetime import datetime, timezone

from da_adapters import JsonlRecorder, read_mpower_uses, read_runs
from da_core import HOOK_LINE_START, SOFT_STOP, VOLUME_LINE_START, SoftStop, AgentResult, ConfigError, MpowerError, PortError, degraded_text, find_existing_path, grade_lines, is_grade_line, is_hook_line, is_policy_line, is_provenance_line, provenance_lines, remove_hidden_characters

from .app import App, is_mpower_connection_changed, mpower_connection_key, next_read_connection, stream_enabled
from .config import check_db_name, find_old_settings, load_config
from .doctor import TRACING_VARIABLES, run_doctor
from .history import (MIN_RUN_PREFIX, STATUS_VALUES, as_json_lines, filter_runs, find_run, format_candidates, format_list,
                      format_run)
from .output import prepare_output, run_with_log
from .policy import STANDARD_BLOCKS, check_output_dir, constraint_lines, is_tool_blocked, locked_mark, policy_notices, policy_report, refuse_locked_argument
from .recipe_cli import EXIT_RECIPE, format_recipes, recipe_line, run_recipe_files, save_last_as_recipe      # [bong][2026-12-23] DA-013
from .recipes import RecipeError, check_tools, find_recipe, open_read_only_recipe, recipe_question
from .recipes.store import is_mail_recipe, is_work_recipe              # [bong][2027-01-02] DA-050 · DA-052
from .worklog_setup import WorkLog, worklog_settings                    # [bong][2027-01-02] DA-052
from da_worklog import wants_forget

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONNECTION = 2
EXIT_LIMIT = 3
EXIT_INTERRUPTED = 130
MPOWER_NAMES = ["mpower", "문서중앙화"]                               # /connect 뒤에 올 수 있는 이름
EXIT_WORDS = ["/exit", "/quit", "exit", "quit", "종료"]              # chat 을 끝내는 말


#----------------------------------------------------------------------
# 명령줄 인자 정의
#----------------------------------------------------------------------
def _make_parser()->argparse.ArgumentParser:
    # 모든 명령에 같이 쓰는 옵션
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=None, help="설정 파일 (기본: deepagent/config/config.toml)")
    common.add_argument("--db", default=None, help="이번만 쓸 MongoDB DB 이름")
    common.add_argument("--groups", default=None, help="ACL 그룹, 쉼표로 여러 개 (index 는 문서에 붙일 그룹, 나머지는 보기 범위)")
    common.add_argument("--json", action="store_true", help="결과를 JSON 으로")
    common.add_argument("--quiet", action="store_true", help="진행 상황을 보이지 않음")

    parser = argparse.ArgumentParser(prog="deepagent", description="사내 문서를 색인하고 근거를 들어 답하는 에이전트")
    commands = parser.add_subparsers(dest="command", required=True)
    index_parser = commands.add_parser("index", parents=[common], help="문서 · 폴더 색인")
    index_parser.add_argument("path", help="파일 또는 폴더")
    index_parser.add_argument("--force", action="store_true", help="바뀌지 않은 문서도 다시")
    index_parser.add_argument("--prune", action="store_true", help="폴더에서 사라진 문서를 색인에서 지움")
    ask_parser = commands.add_parser("ask", parents=[common], help="한 번 묻고 답하기")
    ask_parser.add_argument("question", help="질문")
    ask_parser.add_argument("--connect", action="store_true", help="문서중앙화에 연결한 뒤 묻기 (브라우저에서 로그인 · 허용)")
    # [bong][2026-12-21] 이름 붙인 대화 (DA-001 T016) => 질문 · 답 · 문서 글이 [session].db_path 에 저장됨
    ask_parser.add_argument("--session", default="", help="이 이름의 대화에 이어 묻기 (없으면 새로 만듦, 대화는 파일에 저장)")
    chat_parser = commands.add_parser("chat", parents=[common], help="대화하기")
    chat_parser.add_argument("--session", default="", help="이 이름의 대화를 이어가기 (없으면 새로 만듦, 대화는 파일에 저장)")
    sessions_parser = commands.add_parser("sessions", parents=[common], help="저장된 대화 보기 · 지우기")
    sessions_parser.add_argument("action", nargs="?", default="list", choices=["list", "rm"], help="list(기본) · rm")
    sessions_parser.add_argument("name", nargs="?", default="", help="rm 할 대화 이름")
    # [bong][2026-12-23] 다른 AI 클라이언트에 검색 도구 내주기 (DA-017)
    mcp_parser = commands.add_parser("mcp", help="다른 AI 클라이언트가 쓸 검색 · 근거 도구 서버 (MCP)")
    mcp_commands = mcp_parser.add_subparsers(dest="mcp_command", required=True)
    mcp_commands.add_parser("serve", parents=[common], help="서버를 켬 (stdio, 또는 [mcp_server].transport = \"http\" 면 사내망 HTTP)")
    # [bong][2026-12-23] 업무 레시피 (DA-013) => 적힌 도구만 가지고 적힌 단계를 돌림
    recipe_parser = commands.add_parser("recipe", help="적어 둔 업무 레시피 목록 · 보기 · 실행")
    recipe_commands = recipe_parser.add_subparsers(dest="recipe_command", required=True)
    recipe_commands.add_parser("list", parents=[common], help="레시피 목록")
    recipe_show_parser = recipe_commands.add_parser("show", parents=[common], help="레시피 파일 보기")
    recipe_show_parser.add_argument("name", help="레시피 이름")
    # [bong][2026-12-31] 레시피 만들기 · 시험 (DA-044)
    recipe_make_parser = recipe_commands.add_parser("make", parents=[common], help="말로 레시피 만들기 → 시험 → 등록 ([recipes.make].enabled)")
    recipe_make_parser.add_argument("text", help='하고 싶은 일 (예: "출장 결과보고 초안 쓰는 레시피 만들어줘")')
    recipe_make_parser.add_argument("--template", default="", help="문서 템플릿: 등록된 양식 · 내 템플릿 이름이나 문서 경로")
    recipe_test_parser = recipe_commands.add_parser("test", parents=[common], help="있는 레시피가 맞게 도는지 시험 (고치지 않음)")
    recipe_test_parser.add_argument("name", help="레시피 이름")
    recipe_run_parser = recipe_commands.add_parser("run", parents=[common], help="레시피 실행")
    recipe_run_parser.add_argument("name", help="레시피 이름")
    recipe_run_parser.add_argument("extra", nargs="?", default="", help='덧붙일 말 (예: "건강지원")')
    recipe_run_parser.add_argument("--connect", action="store_true", help="문서중앙화에 연결한 뒤 실행")
    recipe_run_parser.add_argument("--no-memory", action="store_true", help="이번만 내 지침(deepagent memory)을 읽지 않음")
    # [bong][2026-12-23] 사용자 지침 (DA-016) => 파일만 봄
    memory_parser = commands.add_parser("memory", parents=[common], help="질문마다 읽을 내 지침 보기 · 고치기 · 지우기")
    memory_parser.add_argument("action", nargs="?", default="show", choices=["show", "edit", "rm", "path"], help="show(기본) · edit · rm · path")
    for one_parser in [ask_parser, chat_parser]:
        one_parser.add_argument("--no-memory", action="store_true", help="이번만 내 지침(deepagent memory)을 읽지 않음")
    commands.add_parser("status", parents=[common], help="색인된 문서 보기")
    commands.add_parser("tools", parents=[common], help="켜진 도구 보기")
    commands.add_parser("doctor", parents=[common], help="서버 · DB · 파서 점검")
    # [bong][2026-12-28] 파싱 결과 보기 · 문제 표시 (DA-032, DA-001 T017) => 파서만 열므로 서버 · DB 가 꺼져 있어도 됨
    parse_parser = commands.add_parser("parse", parents=[common], help="파서가 문서를 어떻게 읽고 잘랐는지 보기 (서버 없이)")
    parse_parser.add_argument("path", nargs="?", default="", help="볼 파일 ([tools.read].read_roots 안)")
    parse_parser.add_argument("--markdown", action="store_true", help="자르기 전 문서 전체를 Markdown 으로")
    parse_parser.add_argument("--limit", type=int, default=0, help="앞 청크 몇 개만 (기본 0 = 모두)")
    parse_parser.add_argument("--issue", type=int, default=None, help="이 번호의 청크에 문제가 있다고 적어 둠 (--kind 와 함께)")
    parse_parser.add_argument("--kind", default="", help="문제 종류: table_broken · text_missing · order_wrong · bad_split · wrong_heading · garbled · other")
    parse_parser.add_argument("--note", default="", help="메모 (기본은 글자 수만 남김 — [parse_issues].save_text)")
    parse_parser.add_argument("--issues", action="store_true", help="적어 둔 문제 모아 보기")

    # [bong][2026-12-29] 권한 진단 (DA-033) => 문서 DB 와 커넥터만 봄 (모델 서버가 꺼져 있어도 됨)
    acl_parser = commands.add_parser("acl", help="문서가 왜 보이나 · 안 보이나 진단")
    acl_commands = acl_parser.add_subparsers(dest="acl_command", required=True)
    acl_check_parser = acl_commands.add_parser("check", parents=[common], help="문서 번호의 색인 여부 · 그룹 · 관리서버 판정 보기")
    acl_check_parser.add_argument("ids", nargs="+", metavar="ID", help="d_… (로컬 색인) · m_… (문서중앙화 색인) · 문서중앙화 파일 ID")
    acl_check_parser.add_argument("--connect", action="store_true", help="문서중앙화에 연결한 뒤 확인 (브라우저에서 로그인 · 색인 허용)")

    # [bong][2026-12-25] DA-025 : 고른 창을 보고 누를 곳을 표시 (직접 누르지 않음)
    guide_parser = commands.add_parser("guide", parents=[common], help="프로그램 창을 보고 누를 곳을 표시 (윈도우, 직접 누르지 않음)")
    guide_parser.add_argument("question", help='하고 싶은 일 (예: "연차 신청은 어떻게 올려?")')
    guide_parser.add_argument("--window", help="창 제목에 든 말 (하나만 맞으면 묻지 않고 그 창을 봄)")
    # [bong][2026-12-21] 브라우저 화면 (DA-010) => 127.0.0.1 에서만, 실행마다 새 토큰
    web_parser = commands.add_parser("web", parents=[common], help="브라우저 화면으로 묻고 답하기 (이 컴퓨터에서만)")
    web_parser.add_argument("--port", type=int, default=None, help="이번만 쓸 포트 (기본: [web].port, 쓰는 중이면 다음 빈 포트)")
    web_parser.add_argument("--no-memory", action="store_true", help="이번만 내 지침(deepagent memory)을 읽지 않음")
    web_parser.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않고 주소만 보여 줌")

    # [bong][2026-12-21] 지난 실행 다시 보기 (DA-008) => 기록 파일만 읽음 (서버 · DB 에 붙지 않음)
    history_parser = commands.add_parser("history", parents=[common], help="지난 실행 기록 보기 (도구 · 승인 · 근거)")
    history_parser.add_argument("--run", default="", help=f'run_id 앞부분 ({MIN_RUN_PREFIX}자 이상) => 그 실행 하나를 자세히')
    history_parser.add_argument("--since", default="", help="이날부터 (YYYY-MM-DD)")
    history_parser.add_argument("--tool", default="", help="이 도구를 부른 실행만 (예: create_document)")
    history_parser.add_argument("--status", default="", choices=[""] + STATUS_VALUES, help="이 상태인 실행만")
    history_parser.add_argument("--rejected", action="store_true", help="승인을 거절한 실행만")
    history_parser.add_argument("--volume", action="store_true", help="대량 열람 · 근무 시간 밖 열람을 확인한 실행만")      # [bong][2026-12-29] DA-036
    history_parser.add_argument("--hook", action="store_true", help="관리자가 정한 검사(훅)가 거부 · 물어봄 · 실패를 낸 실행만")      # [bong][2026-12-30] DA-037
    history_parser.add_argument("--limit", type=int, default=20, help="몇 개까지 (0 이면 모두, 기본 20)")
    history_parser.add_argument("--source", default="", choices=["", "mcp", "guide", "web_form", "compare", "app_recipe", "parse", "acl_check",
                                                                  "recipe_make", "recipe_test", "care", "research"],         # [bong][2026-12-31] DA-044
                                help="mcp 면 다른 AI 클라이언트가 부른 것만 (DA-017), guide 면 화면 안내만 (DA-025), web_form 이면 화면 레시피만 (DA-026), compare 면 상품 비교만 (DA-027), app_recipe 면 프로그램 레시피만 (DA-029), parse 면 파싱 보기만 (DA-032), acl_check 면 권한 진단만 (DA-033)")
    history_parser.add_argument("--schedule", default="", help="이 예약의 실행만 (예: sch_01, DA-011)")

    # [bong][2026-12-21] 예약 · 반복 질의 (DA-011) => 실행은 읽기 도구만, 결과는 md 파일
    schedule_parser = commands.add_parser("schedule", help="예약 실행 등록 · 목록 · 지우기 · 바로 실행")
    schedule_commands = schedule_parser.add_subparsers(dest="schedule_command", required=True)
    add_parser = schedule_commands.add_parser("add", parents=[common], help="예약 등록 (터미널에서 승인)")
    add_parser.add_argument("--every", required=True, help='주기: "매일 18:30" · "월 09:00" · "매월 1일 08:00"')
    add_parser.add_argument("question", nargs="?", default="", help="질문 (--recipe 를 쓰면 덧붙일 말, 없어도 됨)")
    add_parser.add_argument("--recipe", default="", help="이 레시피로 돌림 — 읽기만 하는 레시피만 (예: 규정근거확인)")     # [bong][2026-12-24] DA-013
    schedule_commands.add_parser("list", parents=[common], help="예약 목록")
    rm_parser = schedule_commands.add_parser("rm", parents=[common], help="예약 지우기 (결과 파일은 남김)")
    rm_parser.add_argument("schedule_id", help="예약 ID (예: sch_01)")
    run_parser = schedule_commands.add_parser("run", parents=[common], help="예약 하나를 지금 실행")
    run_parser.add_argument("schedule_id", help="예약 ID (예: sch_01)")
    run_parser.add_argument("--log-file", default="", help=argparse.SUPPRESS)        # [bong][2026-12-23] 윈도우 작업 스케줄러용 : 화면 대신 이 파일에
    run_parser.add_argument("--scheduled", action="store_true", help="OS 스케줄러가 부름 (예정보다 많이 늦으면 건너뜀)")
    # [bong][2026-12-22] 모델 평가 (DA-012) => 측정 스크립트가 기본 설정 파일을 읽으므로 --config · --db · --groups 는 받지 않음
    # [bong][2027-01-02] 챙김 · 메일 (DA-050)
    care_parser = commands.add_parser("care", help="알림 살피기 켜기 · 끄기 · 상태 · 지금 살펴보기")      # [bong][2027-01-02] 탭 이름을 [알림] 으로
    care_commands = care_parser.add_subparsers(dest="care_command", required=True)
    care_commands.add_parser("on", parents=[common], help="몇 분마다 새 메일을 살피게 함 (운영체제 스케줄러에 등록)")
    care_commands.add_parser("off", parents=[common], help="살피기를 끄고 등록을 지움")
    care_commands.add_parser("status", parents=[common], help="켜짐 · 마지막으로 살핀 때 · 알린 것 가운데 누른 비율")
    tick_parser = care_commands.add_parser("tick", parents=[common], help="지금 한 번 살핌")
    tick_parser.add_argument("--dry-run", action="store_true", help="알리거나 남기지 않고 무엇을 알릴지만 보임")
    tick_parser.add_argument("--scheduled", action="store_true", help="OS 스케줄러가 부름")
    tick_parser.add_argument("--log-file", default="", help=argparse.SUPPRESS)
    # [bong][2027-01-02] 작업 장부 (DA-052)
    work_parser = commands.add_parser("work", help="deepagent 로 한 일을 본인만 보는 장부에 적기 · 보기 · 지우기")
    work_commands = work_parser.add_subparsers(dest="work_command", required=True)
    work_commands.add_parser("on", parents=[common], help="무엇을 적는지 보이고, 허락하면 지금부터 적음")
    work_commands.add_parser("off", parents=[common], help="더 적지 않음 (적은 것은 남음)")
    work_list = work_commands.add_parser("list", parents=[common], help="한 일 보기")
    work_list.add_argument("--days", type=int, default=7, help="지난 며칠 (0 = 모두, 기본 7)")
    work_list.add_argument("--open", action="store_true", help="안 끝난 것만")
    work_list.add_argument("--find", default="", help="이 말이 든 것만")
    work_commands.add_parser("week", parents=[common], help="이번 주에 만든 것 · 남은 일 · 다음 주에 되풀이할 일")       # [bong][2027-01-02] US5
    work_done = work_commands.add_parser("done", parents=[common], help="끝난 일로 표시")
    work_done.add_argument("work_id", type=int, help="list 에 보이는 번호")
    work_drop = work_commands.add_parser("drop", parents=[common], help="하나 지우기")
    work_drop.add_argument("work_id", type=int, help="list 에 보이는 번호")
    work_commands.add_parser("clear", parents=[common], help="모두 지우기 (한 번 더 물음)")
    mail_parser = commands.add_parser("mail", help="Gmail · 회사 메일을 읽기 권한으로 연결 · 끊기 · 상태")
    mail_commands = mail_parser.add_subparsers(dest="mail_command", required=True)
    # [bong][2027-01-02] --company = 회사 메일 서버(IMAP). 비밀번호는 인자로 받지 않음 (명령 기록에 남으므로)
    connect_parser = mail_commands.add_parser("connect", parents=[common], help="브라우저에서 허락하고 연결 (읽기만)")
    connect_parser.add_argument("--company", action="store_true", help="Gmail 대신 회사 메일 서버(IMAP)에 연결 — 주소와 비밀번호를 물어봄")
    connect_parser.add_argument("--host", default="", help="회사 메일 서버 (기본: 설정 [mail].imap_host)")
    connect_parser.add_argument("--port", type=int, default=0, help="포트 (기본: 설정 [mail].imap_port)")
    disconnect_parser = mail_commands.add_parser("disconnect", parents=[common], help="연결을 끊고 열쇠를 지움")
    disconnect_parser.add_argument("--company", action="store_true", help="회사 메일 연결을 끊음")
    mail_commands.add_parser("status", parents=[common], help="연결되어 있는지")
    eval_parser = commands.add_parser("eval", help="모델 평가 묶음 재기 · 두 결과 견주기 (저장소 폴더에서만)")
    eval_parser.add_argument("action", nargs="?", default="run", choices=["run", "compare", "list", "gen"], help="run(기본) · compare · list · gen(내 문서로 문항 만들기)")
    eval_parser.add_argument("names", nargs="*", default=[], help="compare 할 결과 이름 두 개 (앞부분만 써도 됨)")
    eval_parser.add_argument("--model", default="", help="잴 모델 (서버가 알려 주는 이름, 끝 이름만 써도 됨. 기본: 설정의 모델)")
    eval_parser.add_argument("--base-url", default="", help="모델 서버 주소 (기본: 설정의 주소)")
    eval_parser.add_argument("--suite", default="quick", help="묶음 이름 — 설정 [eval.suites] (기본 quick)")
    eval_parser.add_argument("--only", default="", help="묶음 대신 이 측정만, 쉼표로 (예: office,first_action)")
    eval_parser.add_argument("--repeat", type=int, default=1, help="측정마다 되풀이할 수 (기본 1)")
    eval_parser.add_argument("--label", default="", help="결과에 적어 둘 짧은 메모")
    eval_parser.add_argument("--memory", default="", help="이 지침 파일을 읽게 하고 잼 (기본: 지침 없이. 내 지침은 저절로 쓰이지 않음)")
    eval_parser.add_argument("--no-answers", action="store_true", help="답 앞부분을 적은 파일을 만들지 않음")
    eval_parser.add_argument("--allow-external", action="store_true", help="사내 밖의 모델 서버도 허락 (문서 글이 밖으로 나감)")
    eval_parser.add_argument("--json", action="store_true", help="compare · list 를 JSON 으로")
    eval_parser.add_argument("--quiet", action="store_true", help="진행 상황을 보이지 않음")
    # [bong][2026-12-31] eval gen — 내 문서로 평가 문항 만들기 (DA-042)
    gen_options = eval_parser.add_argument_group("eval gen (내 문서로 문항 만들기)")
    gen_options.add_argument("--docs", default="", help="문서 폴더 (읽기만 함)")
    gen_options.add_argument("--out", default="", help="문항 세트를 둘 빈 폴더 (저장소 · 색인 폴더 밖)")
    gen_options.add_argument("--n", type=int, default=30, help="문항 수 (기본 30)")
    gen_options.add_argument("--unanswerable", type=float, default=None, help="답 없음 문항 비율 (기본: 설정, 0.2)")
    gen_options.add_argument("--revisions", type=int, default=None, help="개정판을 봐야 맞는 문항 수 (기본: n 의 0.2)")
    gen_options.add_argument("--distractors", type=int, default=None, help="헷갈리는 메모를 함께 둔 문항 수 (기본: n 의 0.2)")
    gen_options.add_argument("--seed", type=int, default=7, help="같은 수면 같은 문항을 고름 (기본 7)")
    gen_options.add_argument("--format", default="docx", choices=["docx", "hwpx"], help="만들 문서 형식 (지금은 docx 만)")
    gen_options.add_argument("--keep", action="store_true", help="보관 폴더([eval.gen].keep_dir)에도 복사해 둠")
    gen_options.add_argument("--customer", default="", help="보관할 때 쓸 이름(코드)")
    gen_options.add_argument("--consent", default="", help="문서 사용 동의를 받은 날짜 (예: 2026-12-31). 없으면 보관하지 않음")
    gen_options.add_argument("--owner", default="", help="보관 담당자")
    gen_options.add_argument("--list-kept", action="store_true", help="보관한 세트와 기한 보기")
    eval_parser.set_defaults(config=None, db=None, groups=None)
    return parser


# '인사팀, 임원' → ['인사팀', '임원']
def _split_groups(text:str)->list[str]:
    groups:list = []
    for part in text.split(","):
        if part.strip():
            groups.append(part.strip())
    if len(groups) == 0:
        raise ConfigError("--groups 가 비어 있음")
    return groups


# 설정에 명령줄 인자 덮어쓰기
def _apply_arguments(config:dict, args):
    if args.db is not None:
        refuse_locked_argument(config=config, full_key="mongo.db", argument="--db")      # [bong][2026-12-23] DA-014
        check_db_name(args.db)
        config["mongo"]["db"] = args.db
    if args.groups is not None:
        section_name = "index" if args.command == "index" else "acl"
        refuse_locked_argument(config=config, full_key=f'{section_name}.groups', argument="--groups")
        config.setdefault(section_name, {})["groups"] = _split_groups(args.groups)


#----------------------------------------------------------------------
# 외부 추적(LangSmith) 끄기 => 질문과 사내 문서 글이 밖으로 나가지 않게 (langchain 을 import 하기 전에)
# -out: was_on:list = 켜져 있던 환경변수 이름들
#----------------------------------------------------------------------
def _disable_tracing(config:dict)->list[str]:
    was_on:list = []
    for name in TRACING_VARIABLES:
        if os.environ.get(name, "").lower() in ["true", "1"]:
            was_on.append(name)
    if not config.get("trace", {}).get("allow_external", False):
        for name in TRACING_VARIABLES:
            os.environ[name] = "false"
    return was_on


#----------------------------------------------------------------------
# 승인 화면에 보일 인자 => 줄바꿈이 든 긴 글은 JSON 한 줄이 아니라 글 그대로 보여 준다
# [bong][2026-12-19] create_document 의 내용을 저장 전에 읽어 볼 수 있게 (DA-004)
# -in : args = {'file_name': '안내.md', 'content': '# 안내\n…'}
# -out: lines:list = 화면에 낼 줄들
#----------------------------------------------------------------------
def _approval_lines(args:dict)->list[str]:
    short_args:dict = {}
    long_texts:dict = {}
    for name, value in args.items():
        if isinstance(value, str) and "\n" in value:
            long_texts[name] = value
        else:
            short_args[name] = value

    lines = [f'  인자: {json.dumps(short_args, ensure_ascii=False)}']
    for name, text in long_texts.items():
        lines.append(f'  ── {name} ({len(text)}자) ──')
        for line in remove_hidden_characters(text).split("\n"):
            lines.append(f'  │ {line}')
        lines.append("  ────────")
    return lines


#----------------------------------------------------------------------
# 승인 묻기 (터미널에서만)
# -out: ok:bool = 'y' 라고 답하면 True
#----------------------------------------------------------------------
# [bong][2026-12-23] -option : note = 저장할 글의 예상 등급 (GradeNote, 검사하지 않았으면 None, DA-015)
# [bong][2026-12-25] -option : provenance = 저장할 이름의 출처 (ProvenanceNote, 검사하지 않았으면 None, DA-023)
def _ask_approval(tool_name:str, args:dict, reason:str, note=None, provenance=None)->bool:
    if reason.startswith(HOOK_LINE_START):              # [bong][2026-12-30] 훅이 물어보라고 함 (DA-037) => 첫 줄은 훅의 까닭, 나머지는 원래 카드
        hook_line, _, reason = reason.partition("\n")
        print(f'\n{hook_line}', file=sys.stderr)
    if reason == "":
        print(f'  도구: {tool_name}', file=sys.stderr)
    elif reason.startswith(VOLUME_LINE_START):            # [bong][2026-12-29] 문서를 많이 열 때 (DA-036) => 저장 승인과 헷갈리지 않게 첫 줄이 다름
        print(f'\n{reason}\n  도구: {tool_name}', file=sys.stderr)
    else:
        print(f'\n[승인 필요] {tool_name} — {reason}', file=sys.stderr)
    for line in _approval_lines(args) if tool_name != "survey_documents" else []:      # [bong][2027-01-02] 훑기는 까닭에 모두 적혀 있음 (DA-053)
        print(line, file=sys.stderr)
    if note is not None:                                # 긴 글 뒤, 묻는 줄 바로 위 => 지나치지 않게
        for line in grade_lines(note):
            print(f'  {line}', file=sys.stderr)
    for line in provenance_lines(note=provenance, args=args):
        print(f'  {line}', file=sys.stderr)
    return _read_yes("  실행할까요? [y/N] ")


#----------------------------------------------------------------------
# 예 · 아니요 묻기
# -out: ok:bool = 'y' · '예' 라고 답하면 True (그냥 Enter 는 아니요)
#----------------------------------------------------------------------
def _read_yes(prompt:str)->bool:
    print(prompt, end="", file=sys.stderr, flush=True)
    # asyncio 가 바꿔 둔 Ctrl+C 처리를 잠깐 되돌림 => 입력을 기다리는 동안에도 바로 멈출 수 있게
    previous_handler = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        answer = sys.stdin.readline()
    finally:
        signal.signal(signal.SIGINT, previous_handler)
    return answer.strip().lower() in ["y", "yes", "예", "네"]


#----------------------------------------------------------------------
# 답 출력
#----------------------------------------------------------------------
# [bong][2026-12-23] -option : printer = AnswerPrinter 면 답은 이미 찍혀 있음 (DA-019)
def _print_answer(result:AgentResult, as_json:bool, printer=None):
    if as_json:
        print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))
        return
    if result.status == "error":
        print(f'[error]{result.error}', file=sys.stderr)
        return
    is_printed = printer is not None and printer.finish(result.answer)
    if not is_printed:
        print(result.answer)

    # 인용한 문서 목록 (같은 문서의 여러 절은 모아서)
    if len(result.evidence) > 0:
        places_by_doc:dict = {}
        title_by_doc:dict = {}
        for evidence in result.evidence:
            title_by_doc[evidence.doc_id] = evidence.title
            place = evidence.section_path
            if evidence.page is not None:
                place = f'{evidence.page}쪽 {place}'.strip()
            places = places_by_doc.setdefault(evidence.doc_id, [])
            if place and place not in places:
                places.append(place)
        print("\n근거 문서 (아래 줄은 이 문서에서 찾아본 부분)")
        for doc_id, places in places_by_doc.items():
            print(f'  [{doc_id}] {title_by_doc[doc_id]}')
            for place in places[:5]:
                print(f'      - {place}')
    sys.stdout.flush()

    # 알릴 것들
    if len(result.bad_citations) > 0:
        print(f'[주의] 도구 결과에 없는 근거를 인용했습니다: {", ".join(result.bad_citations)}', file=sys.stderr)
    if len(result.content_mismatches) > 0:      # [bong][2026-12-25] DA-022
        print(f'[주의] 인용한 근거에서 찾지 못한 값: {", ".join(result.content_mismatches)} — 계산한 값이 아니라면 원문을 확인하세요', file=sys.stderr)
    if result.status == "limit":
        print(f'[주의] {result.error}에 걸려 답이 부족할 수 있습니다', file=sys.stderr)
    if len(result.degraded) > 0:
        print('[주의] 일부 기능을 쓰지 못했습니다: ' + " · ".join(degraded_text(name) for name in result.degraded), file=sys.stderr)


# 결과 상태 → 종료 코드
def _exit_code(result:AgentResult)->int:
    if result.status == "limit":
        return EXIT_LIMIT
    if result.status == "error":
        if result.is_connection_error:
            return EXIT_CONNECTION
        return EXIT_ERROR
    return EXIT_OK


#######################################################################################################
# 명령 실행
#######################################################################################################
# 실행 기록기 (Commands 와 mcp serve 가 함께 씀)
def _make_recorder(config:dict)->JsonlRecorder:
    trace = config.get("trace", {})
    report = policy_report(config)                      # [bong][2026-12-23] 어떤 정책으로 돌았는지 기록에 (DA-014 FR-013)
    return JsonlRecorder(folder=trace.get("dir", "logs"), save_text=trace.get("save_text", False),
                         policy_sha=report.sha256 if report is not None else "")


class Commands:

    # -in : config = 설정, args = 명령줄 인자, notify = 진행 알림, tracing_before = 켜져 있던 추적 환경변수
    def __init__(self, config:dict, args, notify, tracing_before:list[str]):
        self.config = config
        self.args = args
        self.notify = notify
        self.tracing_before = tracing_before
        self.runner = asyncio.Runner()                  # 이벤트 루프 하나를 끝까지 씀 (DB 연결이 루프에 묶임)
        self.app = None

    def run(self)->int:
        with self.runner:
            self.app = self.runner.run(self._make_app())
            try:
                command = getattr(self, self.args.command)
                return command()
            finally:
                self.runner.run(self.app.aclose())

    async def _make_app(self)->App:
        return App(config=self.config, notify=self.notify)

    # 라이브러리가 stdout 에 찍는 글이 답과 섞이지 않게, 실행하는 동안은 stderr 로 돌림
    def _run(self, coroutine):
        with contextlib.redirect_stdout(sys.stderr):
            return self.runner.run(coroutine)

    #------------------------------------------------------------------
    # index
    #------------------------------------------------------------------
    def index(self)->int:
        from da_tool_index import format_report

        path = find_existing_path(self.args.path)
        if path is None:
            print(f'[error]경로 없음:{self.args.path}', file=sys.stderr)
            return EXIT_ERROR
        groups = self.config["index"].get("groups", ["all"])
        report = self._run(self.app.indexer.index(path=path, groups=groups, force=self.args.force,
                                                  prune=self.args.prune, on_progress=self.notify))
        if self.args.json:
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
        else:
            print(format_report(report))
        is_complete = report.stopped == "" and len(report.failed) == 0
        WorkLog(self.config).note_index(is_done=is_complete, source="cli")          # [bong][2027-01-02] DA-052
        return EXIT_OK if is_complete else EXIT_ERROR

    #------------------------------------------------------------------
    # ask · chat
    #------------------------------------------------------------------
    # [bong][2026-12-21] -option : checkpointer = 이름 붙인 대화의 저장소 (DA-001 T016)
    # [bong][2026-12-23] -option : recipe = Recipe 면 그 레시피의 도구만 (DA-013)
    def _make_agent(self, checkpointer=None, recipe=None):
        approver = None
        if sys.stdin.isatty():                          # 물어볼 수 있는 터미널일 때만 (아니면 승인이 필요한 일은 거절)
            approver = _ask_approval

        async def build():
            return self.app.make_agent(approver=approver, checkpointer=checkpointer, use_memory=not self.args.no_memory, recipe=recipe)
        return self._run(build())

    #------------------------------------------------------------------
    # [bong][2026-12-23] 질문하기 (DA-019) => 터미널이면 답을 만들어지는 대로 찍음
    # -in : agent = DocAgent, options = agent.ask 에 넘길 값 (question, session_id, topic)
    # -out: (result:AgentResult, printer:AnswerPrinter | None) => 그대로 _print_answer 에 넘김
    #------------------------------------------------------------------
    #------------------------------------------------------------------
    # [bong][2027-01-02] 문서를 훑는 중의 Ctrl+C 는 훑기만 멈추고 결과를 보임 (DA-053). 한 번 더 누르거나 다른 때면 예전처럼 질문을 멈춤
    #------------------------------------------------------------------
    async def _with_soft_stop(self, answering):
        soft_stop = SoftStop()
        SOFT_STOP.set(soft_stop)
        plain_handler = signal.getsignal(signal.SIGINT)      # asyncio 가 넣어 둔 처리 (질문 멈추기)

        def on_ctrl_c(number, frame):
            if soft_stop.request():
                print("\n[멈춤] 지금까지 찾은 것을 정리합니다 (한 번 더 누르면 질문을 멈춤)", file=sys.stderr)
            elif callable(plain_handler):
                plain_handler(number, frame)

        if threading.current_thread() is not threading.main_thread():       # 신호는 주 스레드에서만 받을 수 있음
            return await answering
        signal.signal(signal.SIGINT, on_ctrl_c)
        try:
            return await answering
        finally:
            signal.signal(signal.SIGINT, plain_handler)

    def _ask_agent(self, agent, **options)->tuple:
        is_for_person = sys.stdout.isatty() and not self.args.json      # 파이프 · 파일 · JSON 은 지금처럼 끝난 뒤 한 번에
        if not is_for_person or not stream_enabled(self.config):
            return self._run(self._with_soft_stop(agent.ask(**options))), None

        from .answer_print import AnswerPrinter
        printer = AnswerPrinter(output=sys.stdout)
        try:
            return self._run(self._with_soft_stop(agent.ask(**options, stream=printer.stream))), printer
        except KeyboardInterrupt:
            printer.stopped()
            raise

    #==============================================================
    # [bong][2026-12-21] 이름 붙인 대화 (DA-001 US3 · T016)
    #==============================================================
    # 저장 파일 위치
    def _session_path(self)->str:
        return self.config.get("session", {}).get("db_path", "logs/sessions.sqlite")

    # --session 이름이 있으면 저장소를 엶 -out: (store | None, name:str)
    def _open_named_session(self)->tuple:
        from .session_store import SessionStore, check_session_name

        if self.args.session.strip() == "":
            return None, ""
        name = check_session_name(self.args.session)
        store = SessionStore(path=self._session_path())
        self._run(store.open())
        return store, name

    # 이어갈 대화 준비 -out: session_id:str (알림은 stderr 로)
    def _resume_named_session(self, agent, store, name:str)->str:
        from .session_store import resume_session

        session_id, message = self._run(resume_session(agent=agent, store=store, name=name))
        if message == "new":
            message = f'새 대화를 시작합니다: {name} (대화는 {self._session_path()} 에 저장)'
        print(message, file=sys.stderr)
        return session_id

    # 질문 하나가 끝난 뒤 저장소에 적기
    def _save_named_session(self, agent, store, name:str, session_id:str, mpower_read:bool, add_turn:bool=True):
        from .session_store import save_session

        self._run(save_session(agent=agent, store=store, name=name, session_id=session_id, mpower_read=mpower_read,
                               add_turn=add_turn))

    def _make_recorder(self)->JsonlRecorder:
        return _make_recorder(self.config)

    #------------------------------------------------------------------
    # [bong][2026-12-21] schedule run (DA-011) — 읽기 전용 에이전트로 묻고 결과 md 저장
    #------------------------------------------------------------------
    def schedule(self)->int:
        from datetime import datetime as clock

        from .schedule import run_schedule
        from .schedule_cli import make_store, protected_paths, schedule_settings

        settings = schedule_settings(self.config)
        store = make_store(self.config)
        item = store.get(self.args.schedule_id)
        if item is None:
            print(f'[error]예약이 없습니다: {self.args.schedule_id}', file=sys.stderr)
            return EXIT_ERROR
        # [bong][2026-12-23] 등록한 뒤 정책이 생겼을 수 있어 실행할 때도 봄 (DA-014)
        check_output_dir(report=policy_report(self.config), output_dir=item["output_dir"], label=f'예약 {item["id"]} 의 결과 폴더')
        # 등록한 뒤 설정 · 결과 폴더가 맥 보호 폴더로 바뀌었으면 열지 않고 멈춤 (열면 허락을 기다리며 끝나지 않음)
        found = protected_paths(config=self.config, output_dir=item["output_dir"])
        if len(found) > 0:
            print(f'[error]맥의 예약 실행은 보호 폴더를 열 수 없습니다: {" / ".join(found)}', file=sys.stderr)
            return EXIT_ERROR
        try:
            outcome = self._run(run_schedule(make_agent=functools.partial(self.app.make_agent, use_memory=True), item=item, store=store,
                                             recorder=self._make_recorder(), now=clock.now().astimezone(),
                                             scheduled=self.args.scheduled,
                                             skip_if_late_min=settings["skip_if_late_min"], notify=self.notify,
                                             open_recipe=functools.partial(open_read_only_recipe, self.config)))      # [bong][2026-12-24] DA-013
        except OSError as e:
            print(f'[error]결과 파일을 저장하지 못했습니다: {e}', file=sys.stderr)
            return EXIT_ERROR
        if outcome.result is None:                      # 건너뜀 (겹침 · 늦음)
            print(outcome.message)
            return EXIT_OK
        print(f'{outcome.status} · 결과: {outcome.file_path}')
        return _exit_code(outcome.result)

    def ask(self)->int:
        if self.args.question.strip() == "":
            print("[error]질문이 비어 있음", file=sys.stderr)
            return EXIT_ERROR
        if self.args.connect and not self._connect_mpower():
            return EXIT_CONNECTION
        # [bong][2026-12-21] --session 이름이면 그 대화에 이어 묻기 (DA-001 T016)
        store, name = self._open_named_session()
        try:
            agent = self._make_agent(checkpointer=store.saver if store else None)
            session_id = ""
            if store is not None:
                session_id = self._resume_named_session(agent=agent, store=store, name=name)
            connection = self._mpower_connection()
            result, printer = self._ask_agent(agent, question=self.args.question, session_id=session_id)
            if store is not None:
                tool_names = [tool_call.name for tool_call in result.tool_calls]
                read_connection = next_read_connection(read_connection="", connection=connection, tool_names=tool_names)
                self._save_named_session(agent=agent, store=store, name=name, session_id=session_id,
                                         mpower_read=read_connection != "")
        finally:
            if store is not None:
                self._run(store.close())
        self._make_recorder().write(question=self.args.question, result=result)
        if not wants_forget(self.args.question):        # [bong][2027-01-02] 작업 장부 (DA-052)
            WorkLog(self.config).note_result(request=self.args.question, result=result, source="cli")
        _print_answer(result=result, as_json=self.args.json, printer=printer)
        return _exit_code(result)

    #------------------------------------------------------------------
    # [bong][2026-12-23] recipe run (DA-013)
    #------------------------------------------------------------------
    def recipe(self)->int:
        recipe = self._open_recipe(self.args.name)
        if self.args.connect and not self._connect_mpower():
            return EXIT_CONNECTION
        agent = self._make_agent(recipe=recipe)
        result, printer = self._ask_agent(agent, question=recipe_question(recipe=recipe, extra=self.args.extra), topic=self.args.extra)
        self._make_recorder().write(question=self.args.extra, result=result, recipe={"name": recipe.name, "sha": recipe.sha},
                                    is_private=is_mail_recipe(recipe))           # [bong][2027-01-02] DA-050
        WorkLog(self.config).note_result(request=self.args.extra, result=result, recipe=recipe, source="cli")       # [bong][2027-01-02] DA-052
        _print_answer(result=result, as_json=self.args.json, printer=printer)
        return _exit_code(result)

    # 레시피를 찾아 도구까지 확인하고, 무엇을 돌리는지 알림 (안 되면 RecipeError)
    def _open_recipe(self, name:str):
        recipe = find_recipe(config=self.config, name=name)
        check_tools(config=self.config, recipe=recipe)
        self.notify(recipe_line(recipe))
        for notice in recipe.notices:
            self.notify(f'[주의] {notice}')
        return recipe

    #------------------------------------------------------------------
    # chat 의 /recipe list · run 이름 [덧붙일 말] · save 이름
    # -in : text = '/recipe run 규정근거확인 건강지원', last = 방금 질문 (질문, 도구 호출들) | None
    # -out: (recipe, extra) — run 이면 돌릴 레시피, 여기서 끝난 명령이면 (None, '')
    #------------------------------------------------------------------
    def _run_recipe_command(self, text:str, last:tuple | None)->tuple:
        words = text.split(maxsplit=3)
        action = words[1].lower() if len(words) > 1 else ""
        name = words[2] if len(words) > 2 else ""
        extra = words[3] if len(words) > 3 else ""
        try:
            if action == "list" and name == "":
                print(format_recipes(self.config), file=sys.stderr)
            elif action == "run" and name != "":
                recipe = find_recipe(config=self.config, name=name)
                if recipe.is_app_recipe:                # [bong][2026-12-25] 프로그램 레시피. 말과 값은 대화에 남기지 않음 (DA-029)
                    from .app_recipe_cli import run_app_recipe
                    run_app_recipe(config=self.config, recipe=recipe, text=extra, recorder=self._make_recorder(), notify=self.notify)
                    return None, ""
                if recipe.is_web_form:                  # [bong][2026-12-25] 말과 값은 대화에 남기지 않음 (DA-026)
                    from .web_form_cli import run_web_recipe
                    run_web_recipe(config=self.config, recipe=recipe, text=extra, recorder=self._make_recorder(), notify=self.notify)
                    return None, ""
                if is_mail_recipe(recipe):              # [bong][2027-01-02] 이름 붙인 대화는 파일에 남으므로 메일을 섞지 않음 (DA-050)
                    print(f'메일 레시피는 대화에 남지 않게 따로 실행합니다: deepagent recipe run {recipe.name} "하고 싶은 말"', file=sys.stderr)
                    return None, ""
                if is_work_recipe(recipe):              # [bong][2027-01-02] 장부의 글도 대화 파일에 남기지 않음 (DA-052)
                    print(f'한 일을 찾는 레시피는 대화에 남지 않게 따로 실행합니다: deepagent recipe run {recipe.name} "하고 싶은 말"', file=sys.stderr)
                    return None, ""
                return self._open_recipe(name), extra
            elif action == "make" and name != "":       # [bong][2026-12-31] DA-044
                self._make_recipe(text=f'{name} {extra}'.strip())
            elif action == "test" and name != "" and extra == "":
                from .recipe_make_cli import run_test
                run_test(config=self.config, name=name, recorder=self._make_recorder(), run_async=self._run)
            elif action == "save" and name != "" and extra == "":
                save_last_as_recipe(config=self.config, name=name, last=last, read_yes=_read_yes)
            else:
                print("이렇게 쓰세요: /recipe list · /recipe run 이름 [덧붙일 말] · /recipe save 이름 · /recipe make 하고 싶은 일 · /recipe test 이름 (이름에 빈칸은 안 됨)", file=sys.stderr)
        except RecipeError as e:
            print(f'[error]{e}', file=sys.stderr)
        return None, ""

    # [bong][2026-12-31] chat 안에서 레시피 만들기 (DA-044) => 안 되면 까닭만 알리고 대화는 이어감
    def _make_recipe(self, text:str):
        from .recipe_make_cli import run_make
        try:
            run_make(config=self.config, text=text, template="", recorder=self._make_recorder(), run_async=self._run)
        except (RecipeError, PortError, ConfigError) as e:
            print(f'[error]{e}', file=sys.stderr)

    # [bong][2026-12-31] '…레시피 만들어줘' 라고 하면 만들지 먼저 물음 (FR-006). 꺼져 있거나 아니라고 하면 False => 보통 질문으로
    def _wants_new_recipe(self, question:str)->bool:
        from .recipe_make_cli import looks_like_make_request
        from .recipes.store import maker_settings
        if not maker_settings(self.config)["enabled"] or not sys.stdin.isatty() or not looks_like_make_request(question):
            return False
        return _read_yes("레시피를 만들어 시험해 볼까요? 아니면 보통 질문으로 답합니다 [y/N] ")

    def chat(self)->int:
        # [bong][2026-12-23] 윈도우 파이썬에는 readline 이 없음 (윈도우 콘솔은 화살표 · 지난 입력을 스스로 처리)
        with contextlib.suppress(ImportError):
            import readline                             # noqa: F401 — 입력 줄에서 화살표 · 지난 입력을 쓰게 해 줌

        # [bong][2026-12-21] --session 이름이면 파일에 저장하며 이어감 (DA-001 T016)
        store, name = self._open_named_session()
        try:
            return self._chat_loop(store=store, name=name)
        finally:
            if store is not None:
                self._run(store.close())

    #------------------------------------------------------------------
    # chat 의 질문 되풀이
    # -in : store = SessionStore | None (이름 붙인 대화가 아니면 None), name = 대화 이름
    #------------------------------------------------------------------
    def _chat_loop(self, store, name:str)->int:
        agent = self._make_agent(checkpointer=store.saver if store else None)
        recorder = self._make_recorder()
        session_id:str = ""
        if store is not None:
            session_id = self._resume_named_session(agent=agent, store=store, name=name)
        worklog = WorkLog(self.config)                  # [bong][2027-01-02] 작업 장부 (DA-052)
        work_ids:list = []                              # 이 대화에서 적은 일들
        is_forgotten = False                            # '이번 대화는 기억하지 마' 라고 했는지
        last:tuple | None = None                        # [bong][2026-12-23] 방금 질문 (질문, 도구 호출들) => /recipe save 에 씀 (DA-013)
        read_connection:str = ""                        # 이 대화에서 문서중앙화 글을 읽은 연결 (없으면 '')
        print("대화를 시작합니다. 끝내려면 '종료' 또는 Ctrl+D", file=sys.stderr)
        while True:
            try:
                question = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("", file=sys.stderr)
                return EXIT_OK
            if question == "":
                continue
            if question.lower() in EXIT_WORDS:
                return EXIT_OK
            #==============================================================
            # [bong][2026-12-23] 레시피 (DA-013) => 이번 한 번만 레시피의 도구만 가진 에이전트가 답하고, 대화는 이어짐
            #==============================================================
            recipe, extra = None, ""
            if question.split()[0].lower() == "/recipe":
                recipe, extra = self._run_recipe_command(text=question, last=last)
                if recipe is None:
                    continue
            elif question.startswith("/"):              # [bong][2026-12-19] 명령은 모델에 보내지 않는다 (DA-005)
                if self._run_slash_command(question):
                    continue
            elif self._wants_new_recipe(question):      # [bong][2026-12-31] DA-044
                self._make_recipe(text=question)
                continue

            # 문서중앙화 글을 읽은 연결이 끝났거나 바뀌었으면, 그 글이 남은 대화를 버리고 새로 시작 (DA-006 2.5)
            # => 명령으로 끊었든, 커넥터 화면에서 끊었든, 시간이 다 됐든 모두 걸리게 질문하기 바로 앞에서 본다
            # [bong][2026-12-21] 규칙은 웹 화면과 함께 쓰는 함수로 옮김 (DA-010 T012)
            connection = self._mpower_connection()
            if is_mpower_connection_changed(read_connection=read_connection, connection=connection):
                if store is not None:                   # 이름 붙인 대화 => 파일에서도 지우고 같은 이름으로 새로
                    self._run(agent.aforget(session_id))
                    self._run(store.clear(name))
                else:
                    agent.forget(session_id)
                    session_id = ""
                read_connection = ""
                print("문서중앙화 연결이 바뀌어, 읽은 글이 남지 않게 대화를 새로 시작합니다.", file=sys.stderr)
            if worklog.is_on() and not is_forgotten and wants_forget(question):       # [bong][2027-01-02] DA-052 T014
                is_forgotten = True
                worklog.forget(work_ids)
                print("이 대화에서 한 일은 작업 장부에 적지 않습니다. 이미 적은 것은 지웠습니다.", file=sys.stderr)
            try:
                if recipe is not None:
                    recipe_agent = self._make_agent(checkpointer=agent.memory, recipe=recipe)
                    recipe_agent.share_evidence(agent)
                    result, printer = self._ask_agent(recipe_agent, question=recipe_question(recipe=recipe, extra=extra),
                                                      session_id=session_id, topic=extra)
                else:
                    result, printer = self._ask_agent(agent, question=question, session_id=session_id)
            except KeyboardInterrupt:                   # 답하는 중의 Ctrl+C 는 이 질문만 멈춤
                print("\n[중단] 이 질문을 멈췄습니다", file=sys.stderr)
                if not is_forgotten:                    # [bong][2027-01-02] DA-052
                    work_ids.append(worklog.note_stopped(request=question if recipe is None else extra, recipe=recipe, source="cli"))
                last = None                             # 앞 질문이 '방금 질문' 으로 저장되지 않게
                # 멈추기 전에 글을 읽었을 수 있음
                read_connection = next_read_connection(read_connection=read_connection, connection=connection,
                                                       tool_names=[], stopped=True)
                if store is not None and read_connection != "":     # 읽었을 수 있음을 파일에도 적음 (다음에 열면 새로)
                    self._save_named_session(agent=agent, store=store, name=name, session_id=session_id,
                                             mpower_read=True, add_turn=False)
                continue
            session_id = result.session_id
            tool_names = [tool_call.name for tool_call in result.tool_calls]       # 이번에 부른 도구 이름들
            read_connection = next_read_connection(read_connection=read_connection, connection=connection,
                                                   tool_names=tool_names)
            if store is not None:
                self._save_named_session(agent=agent, store=store, name=name, session_id=session_id,
                                         mpower_read=read_connection != "")
            if recipe is not None:
                recorder.write(question=extra, result=result, recipe={"name": recipe.name, "sha": recipe.sha})
                last = None
            else:
                recorder.write(question=question, result=result)
                last = (question, result.tool_calls)
            if not is_forgotten:                        # [bong][2027-01-02] DA-052
                work_ids.append(worklog.note_result(request=question if recipe is None else extra, result=result, recipe=recipe, source="cli"))
            _print_answer(result=result, as_json=self.args.json, printer=printer)

    # 지금 문서중앙화 연결을 가리키는 값 (연결이 없으면 '')
    def _mpower_connection(self)->str:
        return mpower_connection_key(self.app.mpower)           # [bong][2026-12-21] 공용 함수로 (DA-010 T012)

    #------------------------------------------------------------------
    # [bong][2026-12-19] /connect mpower · /disconnect mpower (DA-005)
    # -in : text = '/connect mpower'
    # -out: is_command:bool = 여기서 처리했으면 True ('/docs/규정 폴더 인덱싱해줘' 같은 질문은 False)
    #------------------------------------------------------------------
    def _run_slash_command(self, text:str)->bool:
        words = text.lower().split()
        if words[0] == "/mpower":                       # [bong][2026-12-19] 문서중앙화 색인 (DA-006)
            self._run_mpower_command(text)
            return True
        if words[0] not in ["/connect", "/disconnect"]:
            return False
        if len(words) != 2 or words[1] not in MPOWER_NAMES:
            print(f'이렇게 쓰세요: {words[0]} mpower', file=sys.stderr)
            return True
        if words[0] == "/connect":
            self._connect_mpower()
            return True
        was_connected = self.app.mpower.state().is_connected
        self._run(self.app.mpower.disconnect())
        print("연결을 끊었습니다." if was_connected else "연결되어 있지 않습니다.", file=sys.stderr)
        return True

    #------------------------------------------------------------------
    # [bong][2026-12-19] 문서중앙화 색인 명령 (DA-006 US1 · US5)
    # -in : text = '/mpower index "프로젝트/신제품 기획"' | '/mpower status' | '/mpower forget ["폴더"]'
    #------------------------------------------------------------------
    def _run_mpower_command(self, text:str):
        words = text.split(maxsplit=2)                  # 폴더 이름에는 빈칸이 있을 수 있음
        command = words[1].lower() if len(words) > 1 else ""
        folder = words[2].strip().strip("\"'“”‘’").strip() if len(words) == 3 else ""
        is_right = command in ["status", "forget"] or (command == "index" and folder != "")
        if not is_right:
            print('이렇게 쓰세요: /mpower index "프로젝트/폴더 이름" · /mpower status · /mpower forget "프로젝트/폴더 이름" '
                  '(폴더를 빼면 전체)', file=sys.stderr)
            return
        # [bong][2026-12-23] 색인은 도구가 아니라 명령이라 따로 막음. 보기 · 지우기는 됨 (DA-014)
        if command == "index" and is_tool_blocked(config=self.config, name="mpower"):
            print("[error]문서중앙화는 관리자 정책으로 꺼져 있어 색인하지 않습니다", file=sys.stderr)
            return
        try:
            if command == "index":
                self._index_mpower(folder)
            elif command == "status":
                self._show_mpower_status()
            else:
                self._forget_mpower(folder)
        except MpowerError as e:
            print(f'[error]{e.message}', file=sys.stderr)
        except PortError as e:
            print(f'[error]하지 못했습니다: {e}', file=sys.stderr)
        except KeyboardInterrupt:
            print("\n멈췄습니다. 끝난 것은 그대로 있고, 다시 시키면 남은 것부터 합니다.", file=sys.stderr)

    #------------------------------------------------------------------
    # /mpower status => 색인한 폴더 · 파일 수 · 마지막으로 맞춘 때 · 실패한 파일
    #------------------------------------------------------------------
    def _show_mpower_status(self):
        status = self._run(self.app.mpower_index_status())
        if len(status["folders"]) == 0:
            print("색인한 폴더가 없습니다.", file=sys.stderr)
            return
        print("색인한 폴더:", file=sys.stderr)
        for row in status["folders"]:
            synced_at = row.get("synced_at")
            time_text = "아직 끝까지 하지 못함"
            if synced_at is not None:
                time_text = f'{synced_at.replace(tzinfo=timezone.utc).astimezone():%Y-%m-%d %H:%M} 에 맞춤'     # DB 에는 UTC 로 들어 있음
            print(f'  {row["folder_path"]} — {time_text}', file=sys.stderr)
        # 읽을 수 없게 된 파일이 실제로 있는지는 말하지 않고, 늘 같은 글로 알림 (FR-007)
        print(f'파일 {status["files"]}개 (권한이 바뀌어 지금은 읽을 수 없는 파일도 들어 있을 수 있습니다. 그런 파일은 답에 쓰지 않습니다)', file=sys.stderr)
        for row in status["failed"]:
            print(f'  실패: {row["folder_path"]}/{row["name"]} — {row["error"]}', file=sys.stderr)

    #------------------------------------------------------------------
    # /mpower forget ["폴더"] => 되돌릴 수 없으므로 무엇을 지우는지 보이고 묻는다
    #------------------------------------------------------------------
    def _forget_mpower(self, folder:str):
        if not sys.stdin.isatty():
            print("[error]색인 지우기는 터미널에서만 할 수 있습니다 (직접 확인해야 함)", file=sys.stderr)
            return

        # 1) 연결하지 않고 전체 => 누구의 색인인지 알 수 없으므로 모두. 로그인할 수 없게 된 뒤에도 지울 수 있게 둔 길
        if folder == "" and not self.app.mpower.state().is_connected:
            print("문서중앙화에 연결되어 있지 않습니다. 이 컴퓨터에 있는 문서중앙화 색인을 모두 지웁니다 (다른 계정으로 만든 것도).", file=sys.stderr)
            if not _read_yes("모두 지웁니까? 되돌릴 수 없습니다. [y/N] "):
                print("지우지 않았습니다.", file=sys.stderr)
                return
            count = self._run(self.app.drop_all_mpower_indexes())
            print(f'색인 {count}개를 지웠습니다.' if count > 0 else "지울 색인이 없습니다.", file=sys.stderr)
            return

        # 2) 연결했으면 내 색인에서 고른 폴더
        rows = self._run(self.app.find_indexed_folders(folder))
        if len(rows) == 0:
            print("색인한 폴더가 없습니다." if folder == "" else f'"{folder}" 는 색인한 폴더가 아닙니다. /mpower status 로 확인하세요',
                  file=sys.stderr)
            return
        if folder != "" and len(rows) > 1:
            print("이름이 같은 폴더가 여러 개입니다. 경로까지 적으세요: " + " · ".join(row["folder_path"] for row in rows), file=sys.stderr)
            return
        print("색인에서 지울 폴더 (문서중앙화의 파일은 그대로입니다):", file=sys.stderr)
        for row in rows:
            print(f'  {row["folder_path"]}', file=sys.stderr)
        if not _read_yes("저장한 글을 지웁니까? 되돌릴 수 없습니다. [y/N] "):
            print("지우지 않았습니다.", file=sys.stderr)
            return
        for row in rows:
            report = self._run(self.app.forget_mpower_folder(row))
            if report.stopped != "":
                print(f'[error]{row["folder_path"]}: {report.stopped}', file=sys.stderr)
                return
            print(f'지웠습니다: {row["folder_path"]}', file=sys.stderr)

    #------------------------------------------------------------------
    # 연결한 뒤 색인한 폴더에서 바뀐 것만 맞추기 (US4) => 못 맞춰도 연결은 그대로 쓴다
    #------------------------------------------------------------------
    def _sync_mpower(self):
        try:
            indexer, plan = self._run(self.app.plan_mpower_sync())
            if plan is None:
                return
            if plan.has_work():
                print("색인한 폴더에서 바뀐 것을 맞추는 중… (멈추려면 Ctrl+C)", file=sys.stderr)
            report = self._run(indexer.run(plan=plan, on_progress=self.notify))
        except (MpowerError, PortError) as e:
            print(f'[주의] 색인을 맞추지 못했습니다: {e.message}', file=sys.stderr)
            return
        except KeyboardInterrupt:
            print("\n맞추기를 멈췄습니다. 다음에 연결할 때 남은 것부터 합니다.", file=sys.stderr)
            return
        if report.stopped != "":
            print(f'[주의] 색인을 다 맞추지 못했습니다: {report.stopped}', file=sys.stderr)
        elif plan.has_work():
            print(f'색인을 맞췄습니다: 새로 {report.added} · 바뀜 {report.updated} · 위치만 {report.moved} · 지움 {report.removed} · '
                  f'실패 {len(report.failed)}', file=sys.stderr)
        else:
            print("색인한 폴더에 바뀐 것이 없습니다.", file=sys.stderr)

    def _index_mpower(self, folder:str):
        from da_tool_index import format_report

        if not sys.stdin.isatty():
            print("[error]문서중앙화 색인은 터미널에서만 할 수 있습니다 (허락을 직접 받아야 함)", file=sys.stderr)
            return
        indexer, plan = self._run(self.app.plan_mpower_index(folder))

        # 1) 무엇을 하게 되는지 알림
        print(f'폴더: {plan.folder_path}', file=sys.stderr)
        if plan.is_cut:
            print("[주의] 폴더가 너무 많아 일부만 확인했습니다", file=sys.stderr)
        for reason, count in plan.excluded.items():
            print(f'  색인하지 않음: {reason} {count}개', file=sys.stderr)
        if plan.done_count > 0:
            print(f'  벌써 색인했고 바뀌지 않음: {plan.done_count}개', file=sys.stderr)
        if len(plan.todo) == 0:
            print("새로 색인할 파일이 없습니다.", file=sys.stderr)
            if not plan.is_new_folder:                  # 처음 고른 폴더는 허락을 묻지 않았으므로 적어 두지 않음
                self._run(indexer.run(plan=plan, on_progress=self.notify))
            return
        size_text = "{:.1f}".format(plan.total_bytes() / 1024 / 1024)
        print(f'색인할 파일 {len(plan.todo)}개 ({size_text}MB). 파일에서 뽑은 글이 이 컴퓨터에 저장됩니다.', file=sys.stderr)
        print("다음부터는 연결할 때마다 이 폴더에서 새로 생기거나 바뀐 파일도 맞춥니다.", file=sys.stderr)

        # 2) 허락 (FR-019) => 할 때마다 묻는다
        if not _read_yes("회사의 허락을 받은 폴더입니까? [y/N] "):
            print("색인하지 않았습니다.", file=sys.stderr)
            return
        report = self._run(indexer.run(plan=plan, on_progress=self.notify))
        print(format_report(report), file=sys.stderr)

    #------------------------------------------------------------------
    # 아이디 · 비밀번호를 받아 문서중앙화에 연결
    # => 비밀번호는 보이지 않는 입력으로만 받는다. 명령줄 인자 · 환경변수 · 파이프로는 받지 않는다
    # -out: ok:bool
    #------------------------------------------------------------------
    def _connect_mpower(self)->bool:
        # [bong][2026-12-23] 쓸 수 있는 문서중앙화 도구가 하나도 없게 정책이 막았으면 연결하지 않음 (DA-014)
        can_save = "mpower_save" in self.config["tools"]["enabled"]
        if is_tool_blocked(config=self.config, name="mpower") and not can_save:
            print("[error]문서중앙화는 관리자 정책으로 꺼져 있습니다", file=sys.stderr)
            return False
        try:
            places = self._run(self.app.approve_mpower())
        except MpowerError as e:
            print(f'[error]{e.message}', file=sys.stderr)
            return False
        except KeyboardInterrupt:
            print("\n연결을 그만뒀습니다.", file=sys.stderr)
            return False
        return self._show_connected(places)

    def _show_connected(self, places:str)->bool:
        print(f'연결했습니다. 볼 수 있는 곳: {places}', file=sys.stderr)
        if self.app.mpower.link.can_index() and not is_tool_blocked(config=self.config, name="mpower"):       # [bong][2026-12-23] DA-014
            print("색인한 폴더는 본문에서도 찾습니다.", file=sys.stderr)
            self._sync_mpower()
        if self.app.mpower.link.can_save():                     # [bong][2026-12-20]
            print("내 폴더에 새 문서를 저장할 수 있습니다. 파일마다 브라우저에서 내용을 보여 주고 묻습니다.", file=sys.stderr)
        if is_tool_blocked(config=self.config, name="mpower"):
            print("[주의] 문서중앙화 읽기 도구는 관리자 정책으로 꺼져 있습니다", file=sys.stderr)
        elif not self._is_mpower_block_on():
            print("[주의] 문서중앙화 도구가 꺼져 있습니다. 설정 [tools].enabled 에 \"mpower\" 를 더하고 다시 시작하세요", file=sys.stderr)
        return True

    def _is_mpower_block_on(self)->bool:
        return "mpower" in self.config["tools"]["enabled"]

    #------------------------------------------------------------------
    # status · tools · doctor
    #------------------------------------------------------------------
    def status(self)->int:
        documents = self._run(self.app.store.list_documents())
        rows:list = []
        total_chunks = 0
        for doc_id, document in sorted(documents.items(), key=lambda item: item[1].get("path", "")):
            rows.append({"doc_id": doc_id, "title": document.get("title", ""), "status": document.get("status", ""),
                         "chunks": document.get("chunks", 0), "groups": document.get("acl_groups") or [],
                         "path": document.get("path", ""), "error": document.get("error")})
            total_chunks += document.get("chunks", 0)
        if self.args.json:
            print(json.dumps({"db": self.app.store.db_name, "chunks": total_chunks, "documents": rows},
                             ensure_ascii=False, indent=2))
            return EXIT_OK
        print(f'DB {self.app.store.db_name} — 문서 {len(rows)}건, 청크 {total_chunks}개')
        for row in rows:
            mark = "실패" if row["status"] == "failed" else f'청크 {row["chunks"]}'
            print(f'  [{row["doc_id"]}] {row["title"]} · {mark} · {",".join(row["groups"])} · {row["path"]}')
            if row["error"]:
                print(f'      이유: {row["error"]}')
        return EXIT_OK

    #------------------------------------------------------------------
    # [bong][2026-12-29] acl check (DA-033) — 문서마다 왜 보이나 · 안 보이나
    # - 에이전트 · 모델은 만들지 않음. 허용 화면은 --connect 를 붙였을 때만 엶
    # -out: 종료 코드 0 = 모두 확인됨 · 1 = 번호 모양 · 설정 오류 · 2 = 하나라도 확인 못 함
    #------------------------------------------------------------------
    def acl(self)->int:
        import uuid

        from .acl_check import AclIdError, acl_check_settings, check_ids, clean_ids, format_row, rows_as_json
        from .app import view_groups

        # 1) 설정 · 번호 검사
        try:
            settings = acl_check_settings(self.config)
            if not settings["enabled"]:
                raise ConfigError("권한 진단이 꺼져 있습니다 ([acl_check].enabled = false)" + locked_mark(config=self.config, full_key="acl_check.enabled"))
            ids = clean_ids(self.args.ids, max_ids=settings["max_ids"])
        except (AclIdError, ConfigError) as e:
            print(f'[error]{e}', file=sys.stderr)
            return EXIT_ERROR

        # 2) 연결 (시켰을 때만) => 실패해도 진단은 계속함 ('확인 못 함' 으로 나옴)
        started = datetime.now().astimezone()
        is_blocked = is_tool_blocked(config=self.config, name="mpower")
        if self.args.connect and not is_blocked:
            try:
                self._run(self.app.mpower.connect_for_index())
            except MpowerError as e:
                print(f'[주의] 문서중앙화에 연결하지 못했습니다: {e.message}', file=sys.stderr)

        # 3) 판정 · 출력
        groups = view_groups(self.config.get("acl", {}).get("groups", ["all"]))
        rows = self._run(check_ids(app=self.app, ids=ids, view_groups=groups, is_mpower_blocked=is_blocked))
        result = rows_as_json(rows)
        if self.args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            for row in rows:
                print(format_row(row=row, slow_sec=settings["slow_sec"]))

        # 4) 기록
        if not self._make_recorder().write_acl_check(run_id=uuid.uuid4().hex[:12], ids=ids, rows=result["rows"], started=started):
            print("[주의] 실행 기록을 남기지 못했습니다", file=sys.stderr)
        has_unknown = any(row.verdict == "unknown" for row in rows)
        return EXIT_CONNECTION if has_unknown else EXIT_OK

    def tools(self)->int:
        rows:list = []
        for loaded in self.app.load_blocks():
            description_by_name = {tool.name: tool.description for tool in loaded.tools}     # 도구 이름 → 설명
            for spec in loaded.info.tools:
                first_line = description_by_name[spec.name].strip().split("\n")[0]
                rows.append({"block": loaded.info.name, "tool": spec.name, "side_effect": spec.side_effect,
                             "description": first_line})
            # [bong][2026-12-25] 등록한 양식 · 못 쓰는 양식 (DA-009 US5) => 블록의 마지막 도구 아래에, 없으면 줄이 늘지 않음
            details = loaded.block.detail_lines() + [f'주의: {problem}' for problem in loaded.block.problems()]
            if len(details) > 0:
                rows[-1]["details"] = details
        # [bong][2026-12-29] 도구마다의 인자 제약 (DA-034 FR-009) => 정책이 없으면 줄이 늘지 않음
        constraints = constraint_lines(self.config)
        for row in rows:
            if row["tool"] in constraints:
                row["details"] = [constraints[row["tool"]]] + row.get("details", [])
        # [bong][2026-12-23] 관리자 정책이 막은 블록 (DA-014 FR-012) => 정책이 없으면 줄이 늘지 않음
        report = policy_report(self.config)
        if report is not None:
            reasons = {item["name"]: item["reason"] for item in report.removed_tools}
            for name in STANDARD_BLOCKS:                # 켜지 않은 것도, 켜도 소용없음을 미리 알림
                if name not in reasons and is_tool_blocked(config=self.config, name=name):
                    reasons[name] = "관리자가 끈 도구"
            for name, reason in reasons.items():
                rows.append({"block": name, "tool": name, "side_effect": "", "description": reason, "locked": True})
        if self.args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return EXIT_OK
        for row in rows:
            if row.get("locked", False):                # [bong][2026-12-23] DA-014
                print(f'{row["tool"]}  (정책으로 잠김 — {row["description"]})')
                continue
            print(f'{row["tool"]}  (블록 {row["block"]}, {row["side_effect"]})\n    {row["description"]}')
            for detail in row.get("details", []):
                print(f'    {detail}')
        return EXIT_OK

    #------------------------------------------------------------------
    # [bong][2027-01-02] 화면의 [예약] 에서 질문 예약 하나를 지금 돌림 (DA-051) => 터미널의 schedule run 과 똑같이 따로 돎
    # -in : item = 예약. 결과는 예약의 지난 결과에 적힘
    #------------------------------------------------------------------
    async def _run_question_schedule(self, item:dict):
        from .schedule_cli import program_argv

        argv = program_argv(["schedule", "run", item["id"], "--quiet"], config_path=self.args.config or "")
        process = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            await process.wait()
        except asyncio.CancelledError:                  # [멈추기]
            process.terminate()
            await process.wait()
            raise

    #------------------------------------------------------------------
    # [bong][2026-12-21] web (DA-010) — 브라우저 화면 서버를 띄우고 Ctrl+C 까지 기다림
    # - 에이전트는 모든 탭이 함께 쓰고(대화는 탭마다 따로), 승인은 화면 버튼으로 받음
    # - 진행 알림은 main 이 탭으로 보내는 함수(make_routed_notify)로 바꿔 App 에 넘김
    #------------------------------------------------------------------
    def web(self)->int:
        import secrets
        import webbrowser

        import uvicorn                                  # pip install uvicorn==0.55.0

        from .app import view_groups
        from .compare_setup import compare_settings
        from .recipes.store import maker_settings
        from .recording_setup import make_note_desk, missing_program, recording_settings
        from da_recording import Listener
        from .web import Attachments, CareDesk, CompareDesk, MediaDesk, RecipeDesk, Recordings, RunTemplates, SchedulePage, Voice, WebHub, WebRecipes, WorkPage, build_web_app, find_free_port, make_evidence_reader, voice_settings, web_settings

        # 1) 설정 · 포트 · 토큰
        settings = web_settings(self.config)
        compare_settings(self.config)                   # [bong][2026-12-25] 틀린 값이면 서버를 띄우기 전에 알림 (DA-027)
        maker_settings(self.config)                     # [bong][2026-12-31] 위와 같음 (DA-044)
        recording = recording_settings(self.config)     # [bong][2027-01-01] 회의 녹음 붙이기 (DA-047). 꺼져 있으면 None
        # [bong][2027-01-02] 기본으로 켜져 있으므로, 모자란 프로그램이 있으면 웹을 멈추지 않고 녹음 붙이기만 뺌
        if recording is not None:
            missing = missing_program(recording)
            if missing != "":
                print(f'[info]회의 녹음 붙이기를 쓸 수 없습니다: {missing}', file=sys.stderr)
                recording = None
        voice = voice_settings(self.config)             # [bong][2027-01-01] 말로 입력하기 (DA-010 US5). 꺼져 있으면 None
        if self.args.port is not None:
            refuse_locked_argument(config=self.config, full_key="web.port", argument="--port")       # [bong][2026-12-23] DA-014
        host = settings["host"]
        start_port = settings["port"] if self.args.port is None else self.args.port
        port = find_free_port(host=host, start=start_port)
        token = secrets.token_urlsafe(24)               # 실행마다 새로 (파일에 쓰지 않음)
        url = f'http://{host}:{port}/?t={token}'
        hub = WebHub(approval_timeout_sec=settings["approval_timeout_sec"], recorder=self._make_recorder(),
                     connection_of=self._mpower_connection, stream_answer=stream_enabled(self.config))

        async def serve()->int:
            # 2) 에이전트 · 앱 만들기 (DB 연결이 이 루프에 묶여 있어 같은 루프에서)
            groups = view_groups(self.config.get("acl", {}).get("groups", ["all"]))
            desk = MediaDesk(store=self.app.store, config=self.config, groups=groups, recorder=hub.recorder, parser=self.app.parser, scanner=self.app.scanner_for("web"))       # [bong][2026-12-24] 찾기 · 색인 탭 (DA-024)
            hub.agent = self.app.make_agent(approver=hub.approve, use_memory=not self.args.no_memory, shows_pictures=desk.can_show_pictures())      # [bong][2026-12-29] FR-025
            hub.saved_files.parser = self.app.parser    # [bong][2027-01-01] 저장한 문서 미리보기 (DA-010 FR-026)
            hub.find_named = desk.named_in              # [bong][2026-12-29] 답에 이름만 적힌 도면 · 동영상 (FR-027)
            # [bong][2026-12-24] 레시피 에이전트 => 대화 · 근거 · 모델 호출 자리를 보통 에이전트와 함께 씀 (DA-013 2단계)
            def make_recipe_agent(recipe):
                if is_mail_recipe(recipe) or is_work_recipe(recipe):              # [bong][2027-01-02] 메일 · 장부의 글이 보통 대화에 섞이지 않게 기억을 따로 둠 (DA-050 FR-013 · DA-052)
                    return self.app.make_agent(approver=hub.approve, use_memory=not self.args.no_memory, recipe=recipe,
                                               checkpointer=hub.mail_memory, model_slots=hub.agent.model_slots)
                agent = self.app.make_agent(approver=hub.approve, use_memory=not self.args.no_memory, recipe=recipe,
                                            checkpointer=hub.agent.memory, model_slots=hub.agent.model_slots)
                agent.share_evidence(hub.agent)
                return agent
            hub.recipes = WebRecipes(config=self.config, make_agent=make_recipe_agent)
            read_evidence = make_evidence_reader(doc_search=self.app.retriever, groups=groups)
            compare_desk = CompareDesk(config=self.config, recorder=hub.recorder)       # [bong][2026-12-25] 비교 탭 (DA-027)
            recipe_desk = RecipeDesk(config=self.config, recorder=hub.recorder, parser=self.app.parser, model_slots=hub.agent.model_slots)     # [bong][2026-12-31] 레시피 탭 (DA-044)
            run_templates = RunTemplates(config=self.config, parser=self.app.parser, store=self.app.store, groups=groups, model_slots=hub.agent.model_slots, embedder=self.app.embedder)     # [bong][2026-12-31] DA-044 US8
            attachments = Attachments(config=self.config, parser=self.app.parser, scanner=self.app.scanner_for("web"))       # [bong][2026-12-31] 채팅에 붙인 파일 (DA-010 US4)
            recordings = None
            if recording is not None:                   # [bong][2027-01-01] DA-047
                recordings = Recordings(settings=recording, attachments=attachments, listener=Listener(recording), scanner=self.app.scanner_for("web"))
                hub.note_desk = make_note_desk(config=self.config, settings=recording, slots=hub.agent.model_slots)
            care_desk = CareDesk(config=self.config, recorder=hub.recorder, config_path=self.args.config or "")      # [bong][2027-01-02] 챙김 탭 (DA-050)
            hub.on_busy = care_desk.mark_chat           # 채팅 중이면 살피기가 잠깐 기다림
            hub.find_mail = care_desk.mail_link
            if care_desk.is_enabled and worklog_settings(self.config)["enabled"]:        # [bong][2027-01-02] [한 일] 칸 (DA-052)
                care_desk.work = WorkPage(config=self.config, hub=hub, attachments=attachments, cards=care_desk.store, config_path=self.args.config or "")
            hub.worklog = desk.worklog = WorkLog(self.config)                    # [bong][2027-01-02] 한 일을 장부에 (DA-052). 켜고 허락한 뒤에만 적음
            schedule_page = SchedulePage(config=self.config, recorder=hub.recorder, config_path=self.args.config or "", run_question=self._run_question_schedule, attachments=attachments)         # [bong][2027-01-02] 예약 탭 (DA-051)
            web_app = build_web_app(hub=hub, token=token, read_evidence=read_evidence, desk=desk, compare_desk=compare_desk, care_desk=care_desk, schedule_page=schedule_page,
                                    recipe_desk=recipe_desk, run_templates=run_templates, attachments=attachments, voice=None if voice is None else Voice(voice))
            server_config = uvicorn.Config(web_app, host=host, port=port, log_level="warning", access_log=False,
                                           lifespan="off", timeout_graceful_shutdown=2)
            # Ctrl+C 를 받으면 화면 연결부터 닫게 (열린 SSE 를 기다리다 오류 글이 남지 않게)
            class WebServer(uvicorn.Server):
                def handle_exit(self, sig, frame):
                    hub.close()
                    super().handle_exit(sig, frame)
            server = WebServer(server_config)

            # 3) 서버 시작을 기다린 뒤 주소 알리기
            task = asyncio.create_task(server.serve())
            while not server.started and not task.done():
                await asyncio.sleep(0.05)
            if task.done():                             # 포트를 못 열었음 등
                try:
                    task.result()
                except SystemExit:
                    pass
                print(f'[error]웹 서버를 시작하지 못했습니다 ({host}:{port})', file=sys.stderr)
                return EXIT_ERROR
            print(f'{url}  (이 컴퓨터에서만 열립니다. 끝내려면 Ctrl+C)', file=sys.stderr, flush=True)
            if settings["open_browser"] and not self.args.no_browser:
                webbrowser.open(url)
            await task
            await care_desk.aclose()                    # [bong][2027-01-02] DA-050
            await schedule_page.aclose()                # [bong][2027-01-02] 만들던 보고서를 멈춤 (DA-051)
            await compare_desk.aclose()
            if recordings is not None:                  # [bong][2027-01-01] 받아쓰던 녹음을 멈추고 지움 (DA-047)
                await recordings.aclose()
            attachments.aclose()
            await run_templates.aclose()                # [bong][2026-12-31] 붙이려고 올린 템플릿을 지움 (DA-044 US8)
            await recipe_desk.aclose()                  # [bong][2026-12-31] 돌던 시험을 멈추고 올린 문서를 지움 (DA-044)
            if desk.is_indexing():                      # [bong][2026-12-24] DA-024
                print("색인하던 파일까지만 끝내고 닫습니다…", file=sys.stderr, flush=True)
            await desk.aclose()
            return EXIT_OK

        # Ctrl+C => 서버를 끔 (대화는 메모리에만 있어 사라짐)
        # => uvicorn 이 신호를 받아 스스로 끝나는 길과, 끝난 뒤 다시 올린 신호로 KeyboardInterrupt 가 나는 길이 있음
        try:
            exit_code = self._run(serve())
        except KeyboardInterrupt:
            exit_code = EXIT_OK
        if exit_code == EXIT_OK:
            print("\n웹 화면을 껐습니다.", file=sys.stderr)
        return exit_code

    def doctor(self)->int:
        rows = self._run(run_doctor(app=self.app, tracing_before=self.tracing_before))
        if self.args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for row in rows:
                print(f'{"정상" if row["ok"] else "실패"}  {row["name"]}: {row["detail"]}')
        is_all_ok = all(row["ok"] for row in rows)
        return EXIT_OK if is_all_ok else EXIT_CONNECTION


#----------------------------------------------------------------------
# 시작점
# -option : argv = 명령줄 인자 (default=None → sys.argv)
# -out: exit_code:int
#----------------------------------------------------------------------
#----------------------------------------------------------------------
# [bong][2026-12-21] deepagent history (DA-008) — 기록 파일을 읽어 보여 주기만 한다 (FR-007)
# -in : config = 설정 ([trace].dir), args = 명령줄 인자
# -out: 종료 코드 (0 = 결과 있음/없음 모두, 1 = 인자 오류 · --run 을 못 찾음)
#----------------------------------------------------------------------
def run_history(config:dict, args)->int:
    folder = config.get("trace", {}).get("dir", "logs")

    # 1) 인자 검사
    is_short_run = args.run != "" and len(args.run.strip()) < MIN_RUN_PREFIX
    if is_short_run:
        print(f'[error]--run 은 앞 {MIN_RUN_PREFIX}자 이상 적어 주세요', file=sys.stderr)
        return EXIT_ERROR
    if args.since != "":
        try:
            datetime.strptime(args.since, "%Y-%m-%d")
        except ValueError:
            print(f'[error]--since 는 YYYY-MM-DD 모양으로 적어 주세요: {args.since}', file=sys.stderr)
            return EXIT_ERROR
    if args.limit < 0:
        print("[error]--limit 은 0 이상", file=sys.stderr)
        return EXIT_ERROR

    # 2) 읽기 (깨진 줄은 건너뛰고 알림)
    rows, broken = read_runs(folder)
    if broken > 0:
        print(f'[알림] 깨진 줄 {broken}개 건너뜀', file=sys.stderr)
    if len(rows) == 0:
        print(f'기록이 없습니다 ([trace].dir = {folder})')
        return EXIT_OK

    #==============================================================
    # 3-1) 실행 하나 자세히
    #==============================================================
    if args.run != "":
        row, candidates = find_run(rows=rows, prefix=args.run)
        if row is None and len(candidates) == 0:
            print(f'[error]run_id 가 {args.run} 로 시작하는 실행이 없습니다', file=sys.stderr)
            return EXIT_ERROR
        if row is None:
            print(f'[error]run_id 가 {args.run} 로 시작하는 실행이 {len(candidates)}개입니다. 더 길게 적어 주세요:', file=sys.stderr)
            print(format_candidates(candidates), file=sys.stderr)
            return EXIT_ERROR
        if args.json:
            print(as_json_lines([row]))
            return EXIT_OK
        uses, broken_uses = read_mpower_uses(folder)
        if broken_uses > 0:
            print(f'[알림] 문서중앙화 열람 기록의 깨진 줄 {broken_uses}개 건너뜀', file=sys.stderr)
        print(format_run(row=row, uses=uses))
        return EXIT_OK

    #==============================================================
    # 3-2) 목록 (새것부터)
    #==============================================================
    picked = filter_runs(rows=rows, since=args.since, tool=args.tool, status=args.status, rejected=args.rejected, volume=args.volume, hook=args.hook,
                         limit=args.limit, schedule=args.schedule, source=args.source)
    if args.json:
        if len(picked) > 0:
            print(as_json_lines(picked))
        return EXIT_OK
    if len(picked) == 0:
        print("조건에 맞는 실행이 없습니다")
        return EXIT_OK
    print(format_list(picked))
    return EXIT_OK


# [bong][2026-12-21] schedule add · list · rm (DA-011)
#----------------------------------------------------------------------
# [bong][2026-12-21] deepagent sessions [rm 이름] (DA-001 T016) — 저장 파일만 봄 (서버 · DB 에 붙지 않음)
#----------------------------------------------------------------------
def run_sessions(config:dict, args)->int:
    from .session_store import check_session_name, list_sessions, remove_session

    path = config.get("session", {}).get("db_path", "logs/sessions.sqlite")
    if args.action == "rm":
        if args.name.strip() == "":
            print("[error]지울 대화 이름을 적어 주세요: deepagent sessions rm 이름", file=sys.stderr)
            return EXIT_ERROR
        name = check_session_name(args.name)
        if not remove_session(path=path, name=name):
            print(f'[error]저장된 대화가 없습니다: {name}', file=sys.stderr)
            return EXIT_ERROR
        print(f'지움: {name}')
        return EXIT_OK

    rows = list_sessions(path)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return EXIT_OK
    if len(rows) == 0:
        print(f'저장된 대화가 없습니다 ({path})')
        return EXIT_OK
    for row in rows:
        updated = row["updated"][:16].replace("T", " ")[5:]          # '12-21 14:05'
        note = "  (문서중앙화 글 — 다시 열면 새로 시작)" if row["mpower_read"] else ""
        print(f'{row["name"]:<16}  질문 {row["turns"]}개  {updated}{note}')
    return EXIT_OK


def _schedule_admin(config:dict, args)->int:
    from .schedule_cli import schedule_add, schedule_list, schedule_rm

    if args.schedule_command == "add":
        return schedule_add(config=config, args=args, read_yes=_read_yes)
    if args.schedule_command == "list":
        return schedule_list(config=config, args=args)
    return schedule_rm(config=config, args=args)


def main(argv:list[str] | None=None)->int:
    prepare_output(argv=sys.argv[1:] if argv is None else argv)     # [bong][2026-12-23] 윈도우에서 출력을 넘길 때 죽지 않게
    args = _make_parser().parse_args(argv)
    if getattr(args, "log_file", "") != "":             # [bong][2026-12-23] 창 없는 예약 실행 (DA-011)
        return run_with_log(path=args.log_file, run=functools.partial(_main, args))
    return _main(args)


def _main(args)->int:

    def notify(text:str):
        # [bong][2026-12-23] 저장할 글의 등급은 --quiet 여도 보임 (DA-015). [bong][2026-12-25] 이름 · 폴더의 출처 경고도 (DA-023)
        # [bong][2026-12-29] 정책으로 거부된 저장도 (DA-034)
        if not args.quiet or is_grade_line(text) or is_provenance_line(text) or is_policy_line(text) or is_hook_line(text):
            print(text, file=sys.stderr, flush=True)

    # [bong][2026-12-21] 웹 화면은 진행 알림을 질문한 탭으로 보냄 (탭 밖의 알림만 터미널로, DA-010)
    if args.command == "web":
        from .web import make_routed_notify
        notify = make_routed_notify(fallback=notify)

    try:
        config = load_config(args.config)
        for notice in find_old_settings(config):        # [bong][2026-12-19] DA-007
            notify(f'[알림] {notice}')
        _apply_arguments(config=config, args=args)
        if args.command in ["chat", "web"]:             # [bong][2026-12-23] 정책으로 빠진 도구 · 폴더 (DA-014 FR-012)
            for notice in policy_notices(config):
                notify(f'[알림] {notice}')
        if args.command == "history":                    # [bong][2026-12-21] 기록만 읽으므로 App(서버 · DB)을 만들지 않음 (DA-008)
            return run_history(config=config, args=args)
        if args.command == "sessions":                   # [bong][2026-12-21] 저장 파일만 봄 (DA-001 T016)
            return run_sessions(config=config, args=args)
        if args.command == "memory":                     # [bong][2026-12-23] 지침 파일만 봄 (DA-016)
            from .memory_cli import run_memory
            return run_memory(config=config, args=args, read_yes=_read_yes)
        if args.command == "parse":                      # [bong][2026-12-28] 파서만 엶 (DA-032)
            from .parse_cli import run_parse
            return run_parse(config=config, args=args, recorder=_make_recorder(config))
        if args.command == "care":                       # [bong][2027-01-02] 챙김 파일 · 메일 · 모델만 씀 (문서 DB 없이, DA-050)
            from .care_cli import run_care
            return run_care(config=config, args=args, recorder=_make_recorder(config))
        if args.command == "work":                       # [bong][2027-01-02] 작업 장부만 봄 (DA-052)
            from .worklog_cli import run_work
            return run_work(config=config, args=args, read_yes=_read_yes)
        if args.command == "mail":                       # [bong][2027-01-02] DA-050
            from .mail_cli import run_mail
            return run_mail(config=config, args=args)
        is_schedule_admin = args.command == "schedule" and args.schedule_command != "run"
        if is_schedule_admin:                           # [bong][2026-12-21] 등록 · 목록 · 지우기는 서버 · DB 가 필요 없음 (DA-011)
            return _schedule_admin(config=config, args=args)
        if args.command == "schedule":                  # [bong][2027-01-02] 조사 보고는 문서 DB · 에이전트 없이 돎 (DA-051)
            from .research_cli import is_research_item, run_research_item
            if is_research_item(config=config, schedule_id=args.schedule_id):
                return run_research_item(config=config, schedule_id=args.schedule_id, recorder=_make_recorder(config), is_scheduled=args.scheduled, notify=notify)
        tracing_before = _disable_tracing(config)
        if args.command == "recipe" and args.recipe_command == "make":     # [bong][2026-12-31] DA-044
            from .recipe_make_cli import run_make
            return run_make(config=config, text=args.text, template=args.template, recorder=_make_recorder(config))
        if args.command == "recipe" and args.recipe_command == "test":     # [bong][2026-12-31] DA-044
            from .recipe_make_cli import run_test
            return run_test(config=config, name=args.name, recorder=_make_recorder(config), as_json=args.json)
        if args.command == "recipe" and args.recipe_command != "run":      # [bong][2026-12-23] 파일만 봄 (DA-013)
            return run_recipe_files(config=config, args=args)
        if args.command == "recipe":                    # [bong][2026-12-25] 화면 레시피는 문서 DB · 에이전트 없이 따로 돎 (DA-026)
            recipe = find_recipe(config=config, name=args.name)
            if recipe.is_app_recipe:                    # [bong][2026-12-25] 프로그램 레시피도 따로 돎 (DA-029)
                from .app_recipe_cli import run_app_recipe
                return run_app_recipe(config=config, recipe=recipe, text=args.extra, recorder=_make_recorder(config), notify=notify)
            if recipe.is_web_form:
                from .web_form_cli import run_web_recipe
                return run_web_recipe(config=config, recipe=recipe, text=args.extra, recorder=_make_recorder(config), notify=notify)
        if args.command == "mcp":                        # [bong][2026-12-23] DA-017
            from .mcp_cli import run_mcp
            return run_mcp(config=config, recorder=_make_recorder(config), notify=notify)
        if args.command == "guide":                      # [bong][2026-12-25] 문서 DB 가 필요 없음 (DA-025)
            from .guide_cli import run_guide
            return run_guide(config=config, args=args, recorder=_make_recorder(config), notify=notify)
        if args.command == "eval":                       # [bong][2026-12-22] 측정은 하위 프로세스가 함 (DA-012)
            from .eval_cli import run_eval
            return run_eval(config=config, args=args, notify=notify)
        return Commands(config=config, args=args, notify=notify, tracing_before=tracing_before).run()
    except ConfigError as e:
        print(f'[error]설정 오류: {e}', file=sys.stderr)
        return EXIT_CONNECTION
    except RecipeError as e:                            # [bong][2026-12-23] DA-013
        print(f'[error]{e}', file=sys.stderr)
        return EXIT_RECIPE
    except PortError as e:
        print(f'[error]서버 연결 오류: {e}', file=sys.stderr)
        return EXIT_CONNECTION
    except KeyboardInterrupt:
        print("\n[중단] 사용자가 멈췄습니다", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
