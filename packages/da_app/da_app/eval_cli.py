#----------------------------------------------------------------------
# deepagent eval · eval compare · eval list (DA-012) · eval gen (DA-042)
# - 측정 전에 모델 이름 · 서버 · DB 를 확인하고, 하나라도 안 되면 시작하지 않는다
#   => 임베딩 서버가 꺼진 채 재면 모델이 나빠진 것처럼 보이기 때문
# - 종료 코드 : 0 정상 · 1 측정 오류 또는 회귀 · 2 시작 못 함 · 130 사용자가 중단
#----------------------------------------------------------------------
import asyncio
import json
import os
import sys
from datetime import datetime

import httpx

from da_core import ConfigError

from .config import DEFAULT_CONFIG_PATH, LOCAL_CONFIG_NAME, PROJECT_ROOT
from .eval import (DEFAULT_REGRESS_PT, DEFAULT_REGRESS_REQUERY, DEFAULT_SUITE, compare_runs, files_fingerprint, format_compare, git_state, list_runs, percent,
                   pick_measures, read_run, reserve_run_name, run_measures, script_path, short_model_name)
from .memory_file import memory_settings, read_memory_file
from .mpower_setup import is_internal_address
from .policy import policy_report, refuse_locked_argument

__all__ = ["run_eval", "resolve_model"]

SCRIPT_DIR = os.path.join(PROJECT_ROOT, "tests", "eval")
MODELS_TIMEOUT_SEC = 20


# 결과를 둘 폴더 (상대경로면 저장소 기준)
def _out_dir(eval_config:dict)->str:
    return os.path.normpath(os.path.join(PROJECT_ROOT, os.path.expanduser(eval_config.get("out_dir", "report/eval"))))


#----------------------------------------------------------------------
# 서버가 알려 주는 모델 중에서 고르기
# => 로컬 서버는 '/모델폴더/qwen4-35b' 처럼 경로를 이름으로 주므로 끝 이름만 써도 찾음
# -in : available = ['/모델폴더/qwen4-35b', 'bge'], wanted = 'qwen4-35b'
# -out: model:str = 서버가 아는 이름 그대로 (없으면 ConfigError)
#----------------------------------------------------------------------
def resolve_model(available:list[str], wanted:str)->str:
    if wanted in available:
        return wanted
    same_short_name = [name for name in available if short_model_name(name) == wanted]
    if len(same_short_name) == 1:
        return same_short_name[0]
    known = ", ".join(short_model_name(name) for name in available)
    raise ConfigError(f'서버에 없는 모델: {wanted} (있는 것: {known})')


# 서버의 모델 목록
def _available_models(base_url:str, api_key:str)->list[str]:
    headers:dict = {}
    if api_key:
        headers["Authorization"] = f'Bearer {api_key}'
    try:
        response = httpx.get(base_url.rstrip("/") + "/models", headers=headers, timeout=MODELS_TIMEOUT_SEC)
        response.raise_for_status()
        return [item["id"] for item in response.json()["data"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise ConfigError(f'모델 서버에서 목록을 받지 못함: {base_url} — {type(e).__name__}: {e}') from e


#----------------------------------------------------------------------
# 검색에 쓰는 서버 · DB 확인
# -out: index_text:str = 'DB deepagent — 문서 12건' (안 되는 것이 있으면 ConfigError)
#----------------------------------------------------------------------
def _check_search(config:dict)->str:
    from .app import App
    from .doctor import check_search_servers

    async def check()->list[dict]:
        app = App(config=config, notify=lambda text: None)
        try:
            return await check_search_servers(app)
        finally:
            await app.aclose()
    rows = asyncio.run(check())
    broken = [f'{row["name"]}({row["detail"]})' for row in rows if not row["ok"]]
    if len(broken) > 0:
        raise ConfigError(f'검색에 쓰는 서버가 안 됨: {" · ".join(broken)}')
    return rows[-1]["detail"]


#----------------------------------------------------------------------
# eval — 묶음 재기
#----------------------------------------------------------------------
def _measure(config:dict, args, notify)->int:
    eval_config = config.get("eval", {})
    llm = config["llm"]

    # 1) 무엇을 어디에 물을지 정하고, 안 되면 시작하지 않음
    if args.repeat < 1:
        raise ConfigError("--repeat 은 1 이상")
    measures = pick_measures(eval_config=eval_config, suite=args.suite, only=args.only)
    for measure in measures:
        script_path(script_dir=SCRIPT_DIR, measure=measure)
    # [bong][2026-12-23] 관리자가 고정한 모델 · 주소는 인자로 바꾸지 못함 (DA-014)
    if args.model:
        refuse_locked_argument(config=config, full_key="llm.model", argument="--model")
    if args.base_url:
        refuse_locked_argument(config=config, full_key="llm.base_url", argument="--base-url")
    base_url = args.base_url or llm["base_url"]
    internal_hosts = config.get("mpower", {}).get("internal_hosts", [])
    is_inside = is_internal_address(url=base_url, internal_hosts=internal_hosts)
    report = policy_report(config)
    is_external_locked = report is not None and report.eval_allow_external is False
    if not is_inside and is_external_locked:            # [bong][2026-12-23] --allow-external 을 붙여도 (FR-010)
        raise ConfigError(f'관리자 정책으로 외부 모델 평가를 막았습니다 ([eval].allow_external = false, 주소: {base_url})')
    if not is_inside and not args.allow_external:
        raise ConfigError(f'이 컴퓨터나 사내 주소가 아님: {base_url} — 사내 문서 글이 밖으로 나갑니다. 그래도 재려면 --allow-external')
    # [bong][2026-12-23] 지침을 읽게 하고 재기 (DA-016) => 읽을 것이 없으면 지침 없이 잰 것을 지침 결과로 오해하므로 시작하지 않음
    memory_path = os.path.abspath(os.path.expanduser(args.memory)) if args.memory else ""
    memory_text = ""
    if memory_path != "":
        memory = read_memory_file(path=memory_path, max_chars=memory_settings(config)["max_chars"])
        for notice in memory.notices:
            notify(f'[알림] {notice}')
        if memory.text == "":
            raise ConfigError(f'--memory 파일에 읽을 지침이 없음: {memory_path}')
        memory_text = f'{len(memory.text)}자 {memory.digest}'
    model = resolve_model(available=_available_models(base_url=base_url, api_key=llm.get("api_key", "")), wanted=args.model or llm["model"])
    index_text = _check_search(config)

    # 2) 머리 정보
    config_paths = [DEFAULT_CONFIG_PATH, os.path.join(os.path.dirname(DEFAULT_CONFIG_PATH), LOCAL_CONFIG_NAME)]
    fingerprint = files_fingerprint(config_paths)
    commit, is_dirty = git_state(PROJECT_ROOT)
    started = datetime.now()
    names = [measure.name for measure in measures]
    run = {"model": short_model_name(model), "base_url": base_url, "commit": commit, "dirty": is_dirty, "config": fingerprint,
           "index": index_text, "suite": ",".join(names) if args.only else args.suite, "label": args.label,
           "started": started.isoformat(timespec="seconds"), "repeat": args.repeat}
    if memory_text != "":
        run["memory"] = memory_text

    # 3) 재기
    out_dir = _out_dir(eval_config)
    run_name = reserve_run_name(out_dir=out_dir, stamp=started.strftime("%Y%m%d-%H%M"), model=model)
    log_dir = os.path.join(config.get("trace", {}).get("dir", "logs"), "eval")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f'{run_name}.log')
    notify(f'모델 {run["model"]} · 측정 {" · ".join(names)} (실제 모델을 부릅니다)')
    notify(f'자세한 진행: {log_path}')
    result = run_measures(measures=measures, run=run, script_dir=SCRIPT_DIR, out_dir=out_dir, run_name=run_name, log_path=log_path,
                          notify=notify, model=model if args.model or args.base_url else "", base_url=args.base_url,
                          repeat=args.repeat, keep_answers=not args.no_answers, memory_path=memory_path)

    # 4) 알리기
    if files_fingerprint(config_paths) != fingerprint:
        notify("[주의] 재는 동안 설정 파일이 바뀌었습니다. 측정마다 설정이 달랐을 수 있습니다")
    print(f'결과: {os.path.join(out_dir, run_name)}.json')
    print(f'표:   {os.path.join(out_dir, run_name)}.md')
    if result["run"]["status"] == "partial":
        print("[중단] 끝난 측정까지만 남겼습니다", file=sys.stderr)
        return 130
    return 1 if result["run"]["status"] == "error" else 0


#----------------------------------------------------------------------
# eval compare A B — 회귀나 견주지 못한 오류가 있으면 1
#----------------------------------------------------------------------
def _compare(config:dict, args)->int:
    eval_config = config.get("eval", {})
    if len(args.names) != 2:
        raise ConfigError("견줄 결과 두 개를 적어 주세요: deepagent eval compare 앞결과 뒤결과")
    out_dir = _out_dir(eval_config)
    name_a, before = read_run(out_dir=out_dir, name=args.names[0])
    name_b, after = read_run(out_dir=out_dir, name=args.names[1])
    compared = compare_runs(before=before, after=after, regress_pt=float(eval_config.get("regress_pt", DEFAULT_REGRESS_PT)),
                            regress_requery=float(eval_config.get("regress_requery", DEFAULT_REGRESS_REQUERY)))      # [bong][2026-12-31] DA-040
    if args.json:
        print(json.dumps(compared, ensure_ascii=False, indent=2))
    else:
        print(format_compare(name_a=name_a, name_b=name_b, compared=compared))
    return 1 if compared["failed"] else 0


# eval list — 새것부터
def _list(config:dict, args)->int:
    out_dir = _out_dir(config.get("eval", {}))
    rows = list_runs(out_dir)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if len(rows) == 0:
        print(f'평가 결과가 없습니다 ({out_dir})')
        return 0
    for row in rows:
        if row["error"]:
            print(f'{row["name"]}  읽지 못함')
            continue
        scores:list = []
        for measure in row["measures"]:
            if measure["status"] == "ok":
                scores.append(f'{measure["name"]} {percent(measure["good"], measure["total"]):.1f}%')
            else:
                scores.append(f'{measure["name"]} —')
        label = f'  [{row["run"]["label"]}]' if row["run"].get("label") else ""
        print(f'{row["name"]}  {row["run"]["suite"]}  {row["run"]["status"]}{label}\n    {" · ".join(scores)}')
    return 0


#----------------------------------------------------------------------
# 시작점
# -in : config = 설정, args = 명령줄 인자, notify = 진행을 알릴 함수
#----------------------------------------------------------------------
def run_eval(config:dict, args, notify)->int:
    if args.action == "compare":
        return _compare(config=config, args=args)
    if args.action != "gen":                        # [bong][2026-12-31] 문항 만들기에만 쓰는 인자를 다른 일에 붙였으면 (DA-042)
        if args.keep or args.list_kept or args.docs or args.out:
            raise ConfigError("--docs · --out · --keep · --list-kept 는 deepagent eval gen 에만 씁니다")
    if len(args.names) > 0:
        raise ConfigError(f'모르는 인자: {" ".join(args.names)}')
    if args.action == "gen":                        # [bong][2026-12-31] 내 문서로 평가 문항 만들기 (DA-042)
        from .eval.gen import run_gen

        return run_gen(config=config, args=args, notify=notify)
    if args.action == "list":
        return _list(config=config, args=args)
    return _measure(config=config, args=args, notify=notify)
