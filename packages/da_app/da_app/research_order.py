#----------------------------------------------------------------------
# 조사 보고를 허락받은 내용 (DA-051 FR-001 · FR-002) — 카드에 보인 것 = 예약에 적힌 것 = 돌리는 것
# - order : 레시피 · 이름 · 주제와 범위 · 형식 · 음성 길이 · 폴더 · 주기 · 늦어도. 이 값들의 지문(sha)에 허락이 묶인다
# - 돌릴 때마다 지금 적힌 내용과 레시피 파일로 지문을 다시 만들어, 허락할 때와 다르면 돌리지 않는다
#--------------------------------------------------------------------------------
# 호출 예시
# order = make_order(config, {'name': '아침소식', 'every': '매일 06:00', 'topics': [{'name': '경제', 'keywords': ['한국 경제']}], 'outputs': ['html', 'audio']})
# sha = order_sha(order)
# reason = why_not_allowed(config, item)          # '' 이면 허락한 그대로
#--------------------------------------------------------------------------------
import hashlib
import json
import os
from dataclasses import asdict

from da_core import ConfigError
from da_research import RANGES, is_known_source, known_label, site_host, site_label, topic_from_dict

from .recipes import RecipeError, find_recipe
from .research_setup import is_site_allowed, research_settings
from .schedule.timing import parse_every

__all__ = ["DEFAULT_RECIPE", "OUTPUTS", "RANGE_LABELS", "last_clock", "make_order", "order_lines", "order_sha", "result_folder", "why_not_allowed"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DEFAULT_RECIPE = "조사보고"
OUTPUTS = ["html", "audio"]
OUTPUT_LABELS = {"html": "보고서(.html)", "audio": "음성(.m4a)"}
RANGE_LABELS = {"web": "웹 전체", "web+sites": "웹 전체 + 꼭 볼 사이트", "sites": "고른 사이트만"}
MAX_TOPICS = 6
MAX_NAME_CHARS = 30
MINUTES = (1, 10)


#----------------------------------------------------------------------
# 결과 폴더 => [research].output_dir, 비면 [schedule].output_dir 아래 보고서 이름의 폴더
#----------------------------------------------------------------------
def result_folder(config:dict, name:str)->str:
    from da_tool_document.write_file import resolve_output_dir

    from .policy import check_output_dir, policy_report
    from .schedule_cli import protected_paths, schedule_settings

    raw = research_settings(config)["output_dir"].strip()
    folder = resolve_output_dir(raw) if raw != "" else schedule_settings(config, reads_folders=False)["output_dir"]
    found = protected_paths(config={"tools": {}}, output_dir=folder)
    if len(found) > 0:
        raise ConfigError("맥의 예약 실행은 문서 · 데스크탑 · 다운로드 · iCloud 폴더에 저장할 수 없습니다. [research].output_dir 를 다른 폴더로 바꿔 주세요")
    check_output_dir(report=policy_report(config), output_dir=folder, label="[research].output_dir")
    return os.path.join(folder, name)


#----------------------------------------------------------------------
# 늦어도 이때까지는 돌리는 시각 => 예약 시각이 그보다 늦으면(저녁 예약) 쓰지 않음
#----------------------------------------------------------------------
def last_clock(config:dict, every:str, late_until)->str:
    clock = str(late_until) if late_until not in [None, ""] else research_settings(config)["late_until"]
    hour, _, minute = clock.partition(":")
    if not (hour.isdigit() and minute.isdigit() and int(hour) < 24 and int(minute) < 60 and len(minute) == 2):
        raise ConfigError("늦어도 몇 시까지인지는 12:00 처럼 적어 주세요")
    clock = f'{int(hour):02d}:{minute}'
    if every == "":
        return ""
    when = parse_every(every)
    return clock if f'{when.hour:02d}:{when.minute:02d}' < clock else ""


#----------------------------------------------------------------------
# 적은 값 → 허락받을 내용 (틀리면 ConfigError, 사용자에게 보여도 되는 글)
# -in : values = {'name', 'every'('' = 한 번만), 'topics', 'outputs', 'minutes', 'late_until', 'recipe'} (화면이나 모델이 준 것 => 모르는 칸은 버림)
#----------------------------------------------------------------------
def make_order(config:dict, values:dict)->dict:
    # 1) 레시피 => 고르는 기준과 기본값
    recipe = _open_recipe(config, str(values.get("recipe") or DEFAULT_RECIPE))
    defaults = recipe.research

    # 2) 주제
    given = values.get("topics") or defaults["topics"]
    if not isinstance(given, list) or len(given) == 0:
        raise ConfigError("무엇을 찾을지 주제를 하나 이상 적어 주세요")
    if len(given) > MAX_TOPICS:
        raise ConfigError(f'주제는 {MAX_TOPICS}개까지입니다')
    topics = [asdict(topic_from_dict(topic)) for topic in given]
    names = [topic["name"] for topic in topics]
    if len(set(names)) < len(names):
        raise ConfigError("같은 이름의 주제가 둘 있습니다")
    allowed = research_settings(config)["allowed_ranges"]
    for topic in topics:
        if topic["range"] not in allowed:
            raise ConfigError(f'{topic["name"]}: 관리자가 허락한 범위는 {" · ".join(RANGE_LABELS[one] for one in allowed)} 입니다')
        for site in topic["sites"] if topic["range"] != "web" else []:
            if not is_known_source(site) and site_host(site) == "":
                raise ConfigError(f'{topic["name"]}: 사이트 주소를 알 수 없습니다 ({site}). https:// 로 시작하는 주소를 적어 주세요')
            if not is_site_allowed(config, site):
                raise ConfigError(f'{topic["name"]}: 관리자가 정한 사이트가 아닙니다 ({site})')
        if topic["range"] == "web":
            topic["sites"] = []

    # 3) 이름 · 형식 · 길이 · 시각
    name = " ".join(str(values.get("name") or " · ".join(names)).split())[:MAX_NAME_CHARS].strip(" .")
    name = "".join("_" if letter in '/\\:*?"<>|' or not letter.isprintable() else letter for letter in name).lstrip(".")
    if name == "":
        raise ConfigError("보고서 이름을 적어 주세요")
    outputs = values.get("outputs", defaults["outputs"])
    if not isinstance(outputs, list) or "html" not in outputs or any(one not in OUTPUTS for one in outputs):
        raise ConfigError("형식은 html 과 음성 가운데에서 고르고, html 은 늘 만듭니다")
    minutes = values.get("minutes", defaults["minutes"])
    if type(minutes) is not int or not MINUTES[0] <= minutes <= MINUTES[1]:
        raise ConfigError(f'음성 길이는 {MINUTES[0]} ~ {MINUTES[1]}분입니다')
    every = str(values.get("every") or "")
    if every != "":
        try:
            every = parse_every(every).text()
        except ValueError as e:
            raise ConfigError(str(e)) from None
    return {"recipe": {"name": recipe.name, "sha": recipe.sha}, "name": name, "topics": topics, "outputs": [one for one in OUTPUTS if one in outputs], "minutes": minutes,
            "every": every, "late_until": last_clock(config, every=every, late_until=values.get("late_until")), "output_dir": result_folder(config, name=name)}


def _open_recipe(config:dict, name:str):
    try:
        recipe = find_recipe(config=config, name=name)
    except RecipeError as e:
        raise ConfigError(str(e)) from None
    if not recipe.is_research:
        raise ConfigError(f'{name} 은(는) 조사 보고 레시피가 아닙니다')
    return recipe


# 허락의 지문 => 내용이 한 글자라도 다르면 달라짐
def order_sha(order:dict)->str:
    text = json.dumps(order, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#----------------------------------------------------------------------
# 예약이 허락한 그대로인지 -in : item = 예약 -out: '' | 돌리지 않는 까닭
# => 예약 파일이 바뀐 것, 레시피가 바뀐 것, 관리자가 범위를 좁힌 것 모두 걸림
#----------------------------------------------------------------------
def why_not_allowed(config:dict, item:dict)->str:
    order, consent = item.get("order"), item.get("consent")
    if not isinstance(order, dict) or not isinstance(consent, dict):
        return "허락한 내용이 적혀 있지 않습니다"
    try:
        if item.get("every") != order["every"] or order_sha(order) != consent.get("sha"):
            return "허락한 뒤 예약 내용이 바뀌었습니다"
        recipe = _open_recipe(config, order["recipe"]["name"])
        if recipe.sha != order["recipe"]["sha"]:
            return f'허락한 뒤 레시피가 바뀌었습니다: {recipe.name}'
        again = make_order(config, {**order, "recipe": recipe.name})
    except ConfigError as e:
        return str(e)
    except (KeyError, TypeError, AttributeError):
        return "예약 내용을 읽을 수 없습니다"
    if again["output_dir"] != order["output_dir"]:
        return "저장 폴더 설정이 바뀌었습니다"
    return "" if order_sha(again) == consent["sha"] else "허락한 뒤 설정이나 예약 내용이 바뀌었습니다"


# 터미널에서 보일 확인 글 (화면의 카드와 같은 내용)
def order_lines(order:dict)->list[str]:
    late = f' · 늦어도 {order["late_until"]}' if order["late_until"] != "" else ""
    lines = [f'이름       {order["name"]}', f'언제       {order["every"] or "지금 한 번"}{late}']
    for number, topic in enumerate(order["topics"], start=1):
        lines.append(f'주제 {number}     {topic["name"]} — {RANGE_LABELS[topic["range"]]} · {topic["pick"]}개')
        if topic["range"] != "sites":
            lines.append(f'           찾는 말(검색 서비스로 나감): {", ".join(topic["keywords"])}')
        if len(topic["sites"]) > 0:
            lines.append(f'           사이트: {", ".join(known_label(site) if is_known_source(site) else site_label(site_host(site)) for site in topic["sites"])}')
    lines.append(f'형식       {" + ".join(OUTPUT_LABELS[one] for one in order["outputs"])}' + (f' 약 {order["minutes"]}분' if "audio" in order["outputs"] else ""))
    lines.append(f'저장       {order["output_dir"]}')
    lines.append(f'레시피     {order["recipe"]["name"]} (지문 {order["recipe"]["sha"]})')
    return lines
