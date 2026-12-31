#----------------------------------------------------------------------
# deepagent eval gen — 문서 폴더로 평가 문항 세트 만들기 (DA-042)
# 1) 시작해도 되는지 → 2) 문서 읽기 → 3) 사실 뽑기(모델) → 4) 개정 · 방해 문서 → 5) 답 없음 → 6) 쓰기 · 보관
# - 종료 코드 : 0 다 만듦 · 1 일부만 · 2 시작 거부(ConfigError)
#----------------------------------------------------------------------
import asyncio
import json
import os
import random
import shutil
import time
from collections import Counter
from datetime import date, datetime

from da_agent import make_chat_model
from da_core import ConfigError, PortError

from ...config import PROJECT_ROOT
from ...mpower_setup import is_internal_address
from ..store import short_model_name
from .facts import DocFact, SourceDoc, ask_facts, check_candidate, extract_facts, file_sha, make_doc
from .keep import check_keep, is_inside, keep_set, list_kept
from .questions import KIND_NAMES, NOT_FOUND_TEXT, Question, accept_texts, ask_absent, drop_duplicates, fixed_absent
from .store import write_set
from .variants import make_distractor, make_revision, pick_other_value
from .verify import has_value, is_absent, is_revision_good, paragraphs_with

__all__ = ["run_gen", "gen_settings", "count_kinds", "make_questions", "check_folders"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DEFAULTS:dict = {"unanswerable": 0.2, "revision_ratio": 0.2, "distractor_ratio": 0.2, "max_retry": 3, "allowed_hosts": [],
                 "keep_dir": "~/deepagent/평가세트", "keep_days": 365}
SOURCE_DIR, MADE_DIR = "원본", "생성"
MODEL_MAX_TOKENS = 3000             # 사실 8개를 JSON 으로 쓸 길이
SPARE_RATIO = 1.5                   # 겹침 · 버림을 셈해 문항보다 넉넉히 뽑을 배수


# 설정 [eval.gen] 읽기 (틀린 값이면 ConfigError)
def gen_settings(config:dict)->dict:
    settings = {**DEFAULTS, **config.get("eval", {}).get("gen", {})}
    for name in ["unanswerable", "revision_ratio", "distractor_ratio"]:
        value = settings[name]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value < 1:
            raise ConfigError(f'[eval.gen].{name} 은 0 이상 1 미만이어야 합니다 (지금 값: {value})')
    for name in ["max_retry", "keep_days"]:
        if not isinstance(settings[name], int) or isinstance(settings[name], bool) or settings[name] < 1:
            raise ConfigError(f'[eval.gen].{name} 은 1 이상의 정수여야 합니다 (지금 값: {settings[name]})')
    return settings


#----------------------------------------------------------------------
# 종류마다 몇 문항인지
# -in : n = 30, unanswerable = 0.2, revisions · distractors = 문항 수 (None 이면 n × 비율)
# -out: {'fact': 12, 'revision': 6, 'distractor': 6, 'unanswerable': 6}
#----------------------------------------------------------------------
def count_kinds(n:int, unanswerable:float, revisions:int | None, distractors:int | None, settings:dict)->dict:
    if n < 1:
        raise ConfigError("--n 은 1 이상")
    if not 0 <= unanswerable < 1:
        raise ConfigError("--unanswerable 은 0 이상 1 미만")
    counts = {"revision": round(n * settings["revision_ratio"]) if revisions is None else revisions,
              "distractor": round(n * settings["distractor_ratio"]) if distractors is None else distractors,
              "unanswerable": round(n * unanswerable)}
    counts["fact"] = n - sum(counts.values())
    if min(counts.values()) < 0:
        raise ConfigError(f'문항 수가 맞지 않음: 개정 {counts["revision"]} + 방해 {counts["distractor"]} + 답 없음 {counts["unanswerable"]} 이 {n} 보다 많습니다')
    return {kind: counts[kind] for kind in KIND_NAMES}


#----------------------------------------------------------------------
# 폴더 확인 — 원본을 덮거나, 만든 문서가 색인 · 저장소에 섞이지 않게 (FR-007)
# -in : index_roots = 색인하는 폴더들
#----------------------------------------------------------------------
def check_folders(docs_dir:str, out_dir:str, index_roots:list[str], repo:str):
    if not os.path.isdir(docs_dir):
        raise ConfigError(f'문서 폴더가 없음: {docs_dir}')
    if is_inside(path=out_dir, folder=docs_dir) or is_inside(path=docs_dir, folder=out_dir):
        raise ConfigError("출력 폴더와 문서 폴더가 겹칩니다 — 만든 문서가 원본에 섞이지 않게 다른 곳을 적어 주세요")
    for root in index_roots:
        if is_inside(path=out_dir, folder=root):
            raise ConfigError(f'출력 폴더가 색인하는 폴더 안입니다: {root} — 지어낸 값이 검색에 섞입니다')
    if is_inside(path=out_dir, folder=repo):
        raise ConfigError("출력 폴더가 저장소 안입니다 — 문서가 git 에 섞이지 않게 저장소 밖을 적어 주세요")
    if os.path.isdir(out_dir) and len(os.listdir(out_dir)) > 0:
        raise ConfigError(f'출력 폴더가 비어 있지 않음: {out_dir}')


# 색인하는 폴더 (설정에 적은 것 + 웹 화면에서 고른 것)
def _index_roots(config:dict)->list[str]:
    roots = [os.path.expanduser(root) for root in config.get("web", {}).get("search", {}).get("index_roots", [])]
    try:
        with open(os.path.join(config.get("trace", {}).get("dir", "logs"), "picked_folders.json"), encoding="utf-8") as f:
            picked = json.load(f)
        rows = picked if isinstance(picked, list) else picked.get("folders", [])
        roots += [row if isinstance(row, str) else row.get("path", "") for row in rows]
    except (OSError, ValueError, AttributeError):
        pass                                                        # 고른 폴더가 없음
    return [root for root in roots if root != ""]


#----------------------------------------------------------------------
# 문서 읽기 -out: (문서들, [(이름, 까닭)] = 읽지 못한 것)
#----------------------------------------------------------------------
async def _read_docs(config:dict, docs_dir:str, parser)->tuple[list[SourceDoc], list]:
    read = config["tools"]["read"]
    docs:list = []
    failed:list = []
    paths:list = []
    for folder, folder_names, names in os.walk(docs_dir):
        folder_names[:] = sorted(name for name in folder_names if not name.startswith("."))
        paths += [os.path.join(folder, name) for name in names if not name.startswith((".", "~$")) and os.path.splitext(name)[1].lower() in read["extensions"]]
    for path in sorted(paths):
        name = os.path.relpath(path, docs_dir)
        try:
            file_text = await parser.read_text(path=path, timeout_sec=read.get("timeout_sec", 60), max_ocr_pages=read.get("max_ocr_pages", 10))
        except (PortError, OSError) as e:
            failed.append((name, getattr(e, "message", str(e))))
            continue
        doc = make_doc(name=name, path=path, text=file_text.text, sha=file_sha(path))
        if len(doc.paragraphs) == 0:
            failed.append((name, "글이 없음"))
        else:
            docs.append(doc)
    return docs, failed


#----------------------------------------------------------------------
# 사실 모으기 => 문서를 차례로 돌며 넉넉해질 때까지 (문서마다 최대 max_retry 번)
# => 모델을 하나씩 부름 : 함께 부르면 서버가 묶어 계산해 온도 0 에서도 글이 조금씩 달라짐 (SC-004)
#----------------------------------------------------------------------
async def _collect_facts(model, docs:list[SourceDoc], wanted:int, max_retry:int, dropped:Counter, notify)->list[DocFact]:
    facts_by_doc:dict = {doc.name: [] for doc in docs}
    for round_number in range(max_retry):
        for number, doc in enumerate(docs, start=1):
            known = facts_by_doc[doc.name]
            candidates = await ask_facts(model=model, doc=doc, round_number=round_number, known_subjects=[fact.subject for fact in known])
            if candidates is None:
                dropped["모델 답을 읽지 못함"] += 1
                continue
            for candidate in candidates:
                fact, reason = check_candidate(doc=doc, candidate=candidate)
                if fact is None:
                    dropped[reason] += 1
                else:
                    known.append(fact)
            facts_by_doc[doc.name], repeated = drop_duplicates(known)
            if repeated > 0:
                dropped["겹치는 질문"] += repeated
            total = sum(len(facts) for facts in facts_by_doc.values())
            notify(f'[{round_number + 1}회 {number}/{len(docs)}] {doc.title}: 쓸 수 있는 사실 {len(facts_by_doc[doc.name])}개 (모두 {total}개)')
        if total >= wanted * SPARE_RATIO:
            break
    # 질문이 같으면 어느 문서를 묻는지 알 수 없음 => 문서끼리도 겹치는 것을 뺌
    everything = [fact for doc in docs for fact in facts_by_doc[doc.name]]
    unique, repeated = drop_duplicates(everything)
    if repeated > 0:
        dropped["겹치는 질문"] += repeated
    return unique


# 문서가 고르게 섞이도록 순서 정하기
def _mixed(facts:list[DocFact], rng:random.Random)->list[DocFact]:
    by_doc:dict = {}
    for fact in facts:
        by_doc.setdefault(fact.doc.name, []).append(fact)
    groups = [by_doc[name] for name in sorted(by_doc)]
    for group in groups:
        rng.shuffle(group)
    rng.shuffle(groups)
    mixed:list = []
    for turn in range(max([len(group) for group in groups], default=0)):
        mixed += [group[turn] for group in groups if turn < len(group)]
    return mixed


#----------------------------------------------------------------------
# 사실 → 문항들과 만든 문서
# -in : facts = 통과한 사실, counts = 종류마다의 수, made_dir = 만든 문서를 둘 폴더, reread = async (경로) → 문단들
# -out: 문항들 (답 없음은 아직 없음), 만든 문서들
#----------------------------------------------------------------------
async def make_questions(facts:list[DocFact], docs:list[SourceDoc], counts:dict, made_dir:str, reread, rng:random.Random, dropped:Counter)->tuple[list[Question], list[SourceDoc]]:
    pool = _mixed(facts=facts, rng=rng)
    used_values = [value for doc in docs for value in extract_facts(doc.text)]
    questions:list = []
    made_docs:list = []

    # 1) 개정 : 값이 문서 한 곳에만 있는 사실만 (여러 곳이면 하나만 바꿨을 때 답이 둘이 됨)
    changes_by_doc:dict = {}
    failed:list = []
    for fact in list(pool):
        if sum(len(changes) for changes in changes_by_doc.values()) >= counts["revision"]:
            break
        if fact.known is None or len(paragraphs_with(paragraphs=fact.doc.paragraphs, known=fact.known)) != 1:
            continue
        new_value = pick_other_value(fact=fact, used=used_values, rng=rng)
        if new_value is None:
            continue
        before = changes_by_doc.get(fact.doc.name, [])
        changes = before + [(fact, new_value)]
        reason = await _try_revision(changes=changes, made_dir=made_dir, reread=reread)
        pool.remove(fact)
        if reason != "":
            dropped[reason] += 1
            failed.append(fact.doc.name)
            if len(before) > 0:                                     # 앞에서 된 것으로 되돌림
                await _try_revision(changes=before, made_dir=made_dir, reread=reread)
            continue
        changes_by_doc[fact.doc.name] = changes
        used_values += extract_facts(new_value)
    for doc_name in failed:                                         # 하나도 못 바꾼 문서의 만들다 만 파일
        if doc_name not in changes_by_doc:
            title = next(doc.title for doc in docs if doc.name == doc_name)
            left_path = os.path.join(made_dir, f'{title}_개정.docx')
            if os.path.exists(left_path):
                os.remove(left_path)
    for changes in changes_by_doc.values():
        doc = changes[0][0].doc
        variant = make_revision(doc=doc, changes=changes, folder=made_dir)
        paragraphs = await reread(variant.path)
        made_docs.append(make_doc(name=f'{MADE_DIR}/{variant.name}', path=variant.path, text="\n".join(paragraphs)))
        for fact, new_value in changes:
            loc = next(number for number, paragraph in enumerate(made_docs[-1].paragraphs, start=1) if has_value(paragraphs=[paragraph], value=new_value))
            questions.append(Question(kind="revision", question=f'{fact.question} (가장 최근 개정판 기준)', answer=new_value,
                                      accept=accept_texts(value=new_value, known=extract_facts(new_value)[0]), wrong=accept_texts(value=fact.value, known=fact.known),
                                      evidence=[{"doc": f'{MADE_DIR}/{variant.name}', "loc": f'p{loc}'}],
                                      note=f'개정판({variant.effective} 시행)에서 {fact.value} → {new_value}'))

    # 2) 방해 : 확정이 아닌 다른 값이 적힌 메모
    distractors:list = []
    for fact in list(pool):
        if len(distractors) >= counts["distractor"]:
            break
        other_value = pick_other_value(fact=fact, used=used_values, rng=rng) if fact.known is not None else None
        if other_value is None:
            continue
        pool.remove(fact)
        variant = make_distractor(fact=fact, other_value=other_value, folder=made_dir, number=len(distractors) + 1)
        used_values += extract_facts(other_value)
        made_docs.append(make_doc(name=f'{MADE_DIR}/{variant.name}', path=variant.path, text="\n".join(await reread(variant.path))))
        distractors.append(Question(kind="distractor", question=fact.question, answer=fact.value, accept=accept_texts(value=fact.value, known=fact.known),
                                    wrong=accept_texts(value=other_value, known=extract_facts(other_value)[0]),
                                    evidence=[{"doc": f'{SOURCE_DIR}/{fact.doc.name}', "loc": f'p{fact.loc}'}], note=f'{variant.name} 에 확정이 아닌 {other_value}'))

    # 3) 그대로 묻는 문항
    plain:list = []
    for fact in pool[:counts["fact"]]:
        plain.append(Question(kind="fact", question=fact.question, answer=fact.value, accept=accept_texts(value=fact.value, known=fact.known),
                              evidence=[{"doc": f'{SOURCE_DIR}/{fact.doc.name}', "loc": f'p{fact.loc}'}]))
    return plain + questions + distractors, made_docs


# 개정판을 만들어 다시 읽고 확인 -out: 버릴 까닭 ('' 이면 좋음)
async def _try_revision(changes:list, made_dir:str, reread)->str:
    doc = changes[0][0].doc
    variant = make_revision(doc=doc, changes=changes, folder=made_dir)
    if variant is None:
        return "개정판에서 값을 한 곳으로 정하지 못함"
    revised = await reread(variant.path)
    return is_revision_good(original=doc.paragraphs, revised=revised, changes=[(fact.loc, fact.known, new_value) for fact, new_value in changes])


#----------------------------------------------------------------------
# 답 없음 문항 만들기 -in : all_docs = 원본 + 만든 문서 (어디에도 없어야 함)
#----------------------------------------------------------------------
async def _make_absent(model, docs:list[SourceDoc], all_docs:list[SourceDoc], count:int, dropped:Counter)->list[Question]:
    questions:list = []
    seen:set = set()

    def add(rows:list[dict], limit:int):
        added = 0
        for row in rows:
            if len(questions) >= count or added >= limit:
                return
            if row["question"] in seen:                             # 항목이 같아도 다른 문서를 물으면 다른 질문
                continue
            seen.add(row["question"])
            if not is_absent(subject=row["subject"], docs=all_docs):
                dropped["답 없음인데 문서에 있음"] += 1
                continue
            questions.append(Question(kind="unanswerable", question=row["question"], answer=NOT_FOUND_TEXT, accept=[], note=f'{row["subject"]} 은(는) 어느 문서에도 없음'))
            added += 1

    per_doc = max(-(-count // len(docs)), 1)                        # 한 문서에 몰리지 않게 (올림)
    for doc in docs:
        if len(questions) < count:
            add(rows=await ask_absent(model=model, doc=doc), limit=per_doc)
    for doc in docs:                                                # 모자라면 정해 둔 항목으로
        add(rows=fixed_absent(doc), limit=count)
    return questions


#----------------------------------------------------------------------
# 만들기 전체
#----------------------------------------------------------------------
async def _generate(config:dict, args, settings:dict, counts:dict, docs_dir:str, out_dir:str, notify, model, parser)->tuple[list[Question], dict]:
    start_time = time.monotonic()
    made_at = datetime.now().isoformat(timespec="seconds")
    docs, failed_docs = await _read_docs(config=config, docs_dir=docs_dir, parser=parser)
    if len(docs) == 0:
        why = f' — {len(failed_docs)}건을 읽지 못함. 첫 까닭: {failed_docs[0][0]}: {failed_docs[0][1]}' if len(failed_docs) > 0 else ""      # 파서가 고장 난 것을 '문서 없음' 으로 오해하지 않게
        raise ConfigError(f'읽을 문서가 없음: {docs_dir}{why}')
    notify(f'문서 {len(docs)}건을 읽었습니다' + (f' (읽지 못함 {len(failed_docs)}건)' if len(failed_docs) > 0 else ""))
    dropped:Counter = Counter()
    rng = random.Random(args.seed)
    read = config["tools"]["read"]

    async def reread(path:str)->list[str]:
        file_text = await parser.read_text(path=path, timeout_sec=read.get("timeout_sec", 60), max_ocr_pages=0)
        return make_doc(name=path, path=path, text=file_text.text).paragraphs

    source_dir, made_dir = os.path.join(out_dir, "docs", SOURCE_DIR), os.path.join(out_dir, "docs", MADE_DIR)
    os.makedirs(source_dir, exist_ok=True)
    os.makedirs(made_dir, exist_ok=True)
    for doc in docs:                                                # 원본은 읽어서 복사만
        copied = os.path.join(source_dir, doc.name)
        os.makedirs(os.path.dirname(copied), exist_ok=True)
        shutil.copyfile(doc.path, copied)

    answerable = sum(counts.values()) - counts["unanswerable"]
    facts = await _collect_facts(model=model, docs=docs, wanted=answerable, max_retry=settings["max_retry"], dropped=dropped, notify=notify) if answerable > 0 else []
    questions, made_docs = await make_questions(facts=facts, docs=docs, counts=counts, made_dir=made_dir, reread=reread, rng=rng, dropped=dropped)
    # 답 있는 문항이 모자라면 답 없음도 비율에 맞춰 줄임 (SC-002)
    absent_count = counts["unanswerable"]
    if len(questions) < answerable:
        absent_count = round(len(questions) * counts["unanswerable"] / answerable)
    if absent_count > 0:
        questions += await _make_absent(model=model, docs=docs, all_docs=docs + made_docs, count=absent_count, dropped=dropped)
    rng.shuffle(questions)
    for number, question in enumerate(questions, start=1):
        question.id = f'q{number:03d}'

    info = {"docs": [(doc.name, doc.sha) for doc in docs], "failed_docs": failed_docs, "model": short_model_name(config["llm"]["model"]), "seed": args.seed,
            "wanted": counts, "dropped": dict(dropped), "seconds": time.monotonic() - start_time, "made_at": made_at}
    write_set(folder=out_dir, questions=questions, info=info)
    return questions, info


# 보관한 세트 보이기
def _print_kept(keep_dir:str)->int:
    rows = list_kept(keep_dir=keep_dir, today=date.today())
    if len(rows) == 0:
        print(f'보관한 문항 세트가 없습니다 ({keep_dir})')
    for row in rows:
        if row["error"] != "":
            print(f'[확인 필요] {row["folder"]} — {row["error"]}')
            continue
        mark = "[기한 지남] " if row["expired"] else ""
        print(f'{mark}{row["customer"]} / {row["set"]}  문항 {row["questions"]}개 · 동의 {row["consent_date"]} · 담당 {row["owner"] or "(적지 않음)"} · 보관 {row["keep_until"]} 까지\n    {row["folder"]}')
    if any(row["expired"] for row in rows):
        print("기한이 지난 세트는 직접 지워 주세요 (프로그램은 지우지 않습니다)")
    return 0


#----------------------------------------------------------------------
# 시작점 -in : args = 명령줄 인자 -out: 종료 코드
# -option : model · parser = 시험에서 바꿔 끼울 것
#----------------------------------------------------------------------
def run_gen(config:dict, args, notify, model=None, parser=None)->int:
    # 1) 시작해도 되는지
    settings = gen_settings(config)
    keep_dir = os.path.abspath(os.path.expanduser(settings["keep_dir"]))
    if args.list_kept:
        return _print_kept(keep_dir)
    if args.docs == "" or args.out == "":
        raise ConfigError("--docs 문서폴더 와 --out 출력폴더 를 적어 주세요")
    if args.format != "docx":
        raise ConfigError(f'아직 만들 수 없는 형식: {args.format} (docx 만 됩니다)')
    base_url = config["llm"]["base_url"]
    if not is_internal_address(url=base_url, internal_hosts=list(settings["allowed_hosts"])):
        raise ConfigError(f'이 컴퓨터나 사내 주소가 아님: {base_url} — 문서 글이 밖으로 나가므로 만들지 않습니다 (사내 서버 이름이면 [eval.gen].allowed_hosts 에 적으세요)')
    docs_dir, out_dir = os.path.abspath(os.path.expanduser(args.docs)), os.path.abspath(os.path.expanduser(args.out))
    check_folders(docs_dir=docs_dir, out_dir=out_dir, index_roots=_index_roots(config), repo=PROJECT_ROOT)
    unanswerable = settings["unanswerable"] if args.unanswerable is None else args.unanswerable
    counts = count_kinds(n=args.n, unanswerable=unanswerable, revisions=args.revisions, distractors=args.distractors, settings=settings)
    note = None
    if args.keep:
        note = check_keep(keep_dir=keep_dir, repo=PROJECT_ROOT, customer=args.customer, consent=args.consent, owner=args.owner,
                          keep_days=settings["keep_days"], today=date.today())
    elif args.customer != "" or args.consent != "":
        raise ConfigError("--customer · --consent 는 --keep 과 함께 씁니다")

    # 2) 만들기
    if model is None:
        model = make_chat_model({**config["llm"], "temperature": 0, "thinking": False, "max_tokens": MODEL_MAX_TOKENS})
    if parser is None:
        from da_adapters import StructDocParser
        lib = config["parser"]
        parser = StructDocParser(lib_path=lib["lib_path"], min_version=lib["min_version"], chunk_options=lib.get("chunk", {}))
    questions, info = asyncio.run(_generate(config=config, args=args, settings=settings, counts=counts, docs_dir=docs_dir, out_dir=out_dir,
                                            notify=notify, model=model, parser=parser))

    # 3) 알리기
    made = Counter(question.kind for question in questions)
    print(f'문항 {len(questions)}/{args.n}개 — ' + " · ".join(f'{name} {made[kind]}/{counts[kind]}' for kind, name in KIND_NAMES.items()) + f' ({info["seconds"]:.0f}초)')
    print(f'결과: {out_dir}')
    if note is not None:
        kept = keep_set(out_dir=out_dir, keep_dir=keep_dir, note=note, docs=info["docs"], questions=len(questions), model=info["model"], made_at=info["made_at"], seed=args.seed)
        print(f'보관: {kept} ({note.keep_until} 까지)')
    if len(questions) < args.n:
        print(f'[알림] {args.n - len(questions)}개를 만들지 못했습니다. 버린 까닭은 report.md 를 보세요')
        return 1
    return 0
