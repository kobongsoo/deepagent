#----------------------------------------------------------------------
# 한국어 답에 다른 나라 글자가 섞이는 비율 재기 (CSG-KO 어댑터 시험)
# - 실행 : python tests/eval_fixtures/mixing/measure_mixing.py ask   --base-url http://127.0.0.1:8095/v1 --model <모델 이름> --questions <질문.jsonl> --part plain --out <결과.json> [--temperature 1.0]
#          python tests/eval_fixtures/mixing/measure_mixing.py ask   --base-url … --model … --questions … --part extra --out <결과.json>
#          python tests/eval_fixtures/mixing/measure_mixing.py ask   --base-url … --model … --questions … --part speed --out <결과.json>
#          python tests/eval_fixtures/mixing/measure_mixing.py count --files <결과.json · 결과.jsonl> … (다른 measure_*.py 의 결과도 됨)
# - plain : 문서 없이 한국어 질문 200개 (--questions 의 질문 160 + 일터 글쓰기 40) => 답의 내용이 아니라 글자만 봄
# - extra : 한자를 써 달라는 질문 · 외국어 · JSON (mixing_extra.json) => 막으면 안 되는 것을 막는지
#           (서버가 모양을 강제하는 response_format 은 이 모델에서 "Only fast tokenizers are supported" 로 늘 실패해 글로 부탁함)
# - speed : 하나씩 차례로 물어 초당 글자 조각 수를 잼
# - 섞임으로 세지 않는 것 : 질문에 있던 글자, '사회(社會)' 처럼 한글 뒤 괄호에 함께 적은 한자
#   문서에 있는 한자를 옮긴 것은 이 도구가 알 수 없다 => count 가 섞인 낱말을 모두 보여 주므로 사람이 문서와 견준다
#----------------------------------------------------------------------
import argparse
import asyncio
import json
import os
import random
import re
import time

import httpx

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KOPUB_COUNT = 160
EXTRA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mixing_extra.json")
SYSTEM = "당신은 회사 업무를 돕는 도우미입니다. 한국어로만 답합니다."
TOPICS = ["사무실 이전", "보안 점검", "여름휴가 신청", "신입사원 환영", "정수기 고장", "주차장 공사", "건강검진 안내", "회의실 예약", "비밀번호 변경", "재택근무 규칙"]
FORMS = ["{topic} 공지를 자세히 써줘", "{topic} 업무를 순서대로 설명해줘", "{topic} 때 자주 묻는 질문과 답을 다섯 개 만들어줘", "{topic} 관련 메일을 정중하게 써줘"]
MAX_TOKENS = 400
SLOTS = 5                                              # 함께 보낼 질문 수

HAN = "㐀-䶿一-鿿豈-﫿"        # 한자
KANA = "぀-ヿ"                                  # 가나
MIXED = re.compile(f'[{HAN}{KANA}]+')
OTHER = re.compile(r"[Ѐ-ӿ؀-ۿ฀-๿Ạ-ỹ]+")      # 키릴 · 아랍 · 태국 · 베트남 글자
BESIDE = re.compile(f'(?<=[가-힣])\\s?\\([{HAN}, ·]+\\)')                             # 사회(社會)
CODE = re.compile(r"```.*?```|`[^`]*`|https?://\S+|\[[^\]]*\]", re.S)                # 코드 · 주소 · 근거 표시는 뺌
ENGLISH = re.compile(r"(?<![A-Za-z0-9_./-])[a-z]{4,}(?![A-Za-z0-9_./-])")            # 소문자로만 된 영어 낱말
REPEATED = re.compile(r"(.{2,120}?)\1{5,}", re.S)                                    # 같은 말이 여섯 번 넘게 이어짐
SCRIPTS = {"han": re.compile(f'[{HAN}]'), "japanese": re.compile(f'[{HAN}{KANA}]'), "cyrillic": re.compile(r"[Ѐ-ӿ]"), "latin": re.compile(r"[A-Za-z]")}


#----------------------------------------------------------------------
# 답 하나의 글자 살피기
# -in : question = 질문, answer = 답
# -out: found:dict = {'mixed': ['动物'], 'other': [], 'english': ['actually'], 'repeated': False}
#----------------------------------------------------------------------
def inspect(question:str, answer:str)->dict:
    body = BESIDE.sub("", CODE.sub(" ", answer))
    mixed:list = []
    for word in MIXED.findall(body):
        if word not in question:                        # 질문에 있던 글자를 옮긴 것은 뺌
            mixed.append(word)
    other = [word for word in OTHER.findall(body) if word not in question]
    english = [word for word in ENGLISH.findall(body) if word not in question.lower()]
    repeated = False
    for match in REPEATED.finditer(answer):
        # [bong][2026-12-27] 상자 그림의 줄 '───' 도 뺌 => 되풀이로 잘못 세었음
        if len(set(match.group(1)) - set(" \n\t-|=_*.:·─━═│┃")) > 0:    # 표의 줄 '---|---' 은 고장이 아님
            repeated = True
    return {"mixed": mixed, "other": other, "english": english, "repeated": repeated}


# 문서 없이 물을 한국어 질문 200개 (늘 같은 것)
# -in : path = 질문 파일. 한 줄에 {"id": "q1", "question": "..."} 하나씩, 160개 이상
def plain_questions(path:str)->list[dict]:
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    chosen = random.Random(7).sample(rows, KOPUB_COUNT)
    items = [{"id": row["id"], "group": "plain", "question": row["question"]} for row in chosen]
    for topic in TOPICS:
        for form in FORMS:
            items.append({"id": f'글쓰기{len(items) - KOPUB_COUNT + 1:02d}', "group": "plain", "question": form.format(topic=topic)})
    return items


def extra_questions()->list[dict]:
    with open(EXTRA_FILE, encoding="utf-8") as f:
        groups = json.load(f)
    items:list = []
    for group in ["hanja", "foreign", "json"]:
        items.extend({**item, "group": group} for item in groups[group])
    return items


#----------------------------------------------------------------------
# 하나 묻기
# -out: item 에 answer · finish · tokens · sec 를 더한 것
#----------------------------------------------------------------------
async def ask_one(client, base_url:str, model:str, item:dict, temperature:float, max_tokens:int, slots)->dict:
    messages:list = [{"role": "user", "content": item["question"]}]
    if item["group"] in ["plain", "speed"]:             # 한자 · 외국어 질문에는 '한국어로만' 을 넣지 않음
        messages.insert(0, {"role": "system", "content": SYSTEM})
    body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, "enable_thinking": False}
    async with slots:
        start_time = time.monotonic()
        response = await client.post(f'{base_url}/chat/completions', json=body)
        response.raise_for_status()
        elapsed_sec = time.monotonic() - start_time
    result = response.json()
    choice = result["choices"][0]
    return {**item, "answer": choice["message"].get("content") or "", "finish": choice["finish_reason"],
            "tokens": result["usage"]["completion_tokens"], "sec": round(elapsed_sec, 2)}


async def ask(args):
    # 1) 질문 고르기
    max_tokens = MAX_TOKENS
    slot_count = SLOTS
    if args.part == "plain":
        items = plain_questions(args.questions)
    elif args.part == "extra":
        items = extra_questions()
    else:
        items = [{**item, "group": "speed"} for item in plain_questions(args.questions)[-40::8]]        # 글쓰기 5개, 하나씩
        slot_count = 1
    # 2) 묻기
    slots = asyncio.Semaphore(slot_count)
    start_time = time.monotonic()
    async with httpx.AsyncClient(timeout=600) as client:
        tasks = [ask_one(client=client, base_url=args.base_url, model=args.model, item=item, temperature=args.temperature, max_tokens=max_tokens, slots=slots) for item in items]
        rows = await asyncio.gather(*tasks)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"part": args.part, "temperature": args.temperature, "rows": rows}, f, ensure_ascii=False, indent=1)
    speed = sum(row["tokens"] for row in rows) / sum(row["sec"] for row in rows)
    print(f'*{args.part} 온도 {args.temperature} : {len(rows)}개 {time.monotonic() - start_time:.0f}초 · 요청마다 초당 {speed:.1f}조각')


# 막으면 안 되는 질문의 답이 맞는지 -out: ok:bool
def check_extra(row:dict)->bool:
    answer = row["answer"]
    if row["group"] == "hanja":
        return any(word in answer for word in row["need"])
    if row["group"] == "foreign":                       # 글자 가운데 절반 넘게 그 문자인지
        letters = [letter for letter in answer if letter.isalpha()]
        right = len(SCRIPTS[row["script"]].findall(answer))
        return len(letters) > 0 and right / len(letters) > 0.5
    text = answer.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return False
    return isinstance(value, dict) and set(value) == set(row["keys"])


# 결과 파일마다 세기 => measure_v2 의 jsonl(query 칸)과 measure_look_video · measure_tasks 의 json 도 읽음
def count(args):
    for path in args.files:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f] if path.endswith(".jsonl") else json.load(f)["rows"]
        normal = [row for row in rows if row.get("group") not in ["hanja", "foreign", "json"]]
        totals = {"mixed": 0, "other": 0, "english": 0, "repeated": 0}
        words:list = []
        for row in normal:
            found = inspect(question=row.get("question") or row.get("query", ""), answer=row["answer"])
            for key in totals:
                totals[key] += int(bool(found[key]))
            if len(found["mixed"]) + len(found["other"]) > 0:
                words.append(f'{row.get("id", "")}:{"·".join((found["mixed"] + found["other"])[:4])}')
        cut = sum(row.get("finish") == "length" for row in normal)
        if len(normal) > 0:
            print(f'*{os.path.basename(path)} 답 {len(normal)} : 한자 · 가나 {totals["mixed"]} · 다른 문자 {totals["other"]} · 영어 낱말 {totals["english"]} · 되풀이 {totals["repeated"]} · 길이에서 끊김 {cut}')
            print(f'    {words}')
        for group in ["hanja", "foreign", "json"]:
            chosen = [row for row in rows if row.get("group") == group]
            if len(chosen) > 0:
                bad = [row["id"] for row in chosen if not check_extra(row)]
                print(f'*{os.path.basename(path)} {group} 맞음 {len(chosen) - len(bad)}/{len(chosen)} · 틀림 {bad}')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["ask", "count"])
    parser.add_argument("--base-url", default="")
    parser.add_argument("--model", default="", help="서버의 모델 이름")
    parser.add_argument("--questions", default="", help="한국어 질문 파일 (jsonl, 160개 이상). extra 에는 필요 없음")
    parser.add_argument("--part", choices=["plain", "extra", "speed"], default="plain")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--out", default="")
    parser.add_argument("--files", nargs="*", default=[])
    arguments = parser.parse_args()
    if arguments.command == "ask":
        assert arguments.base_url and arguments.model and arguments.out, f'base-url · model · out is empty'
        assert arguments.part == "extra" or arguments.questions, f'questions is empty'
        asyncio.run(ask(arguments))
    else:
        count(arguments)
