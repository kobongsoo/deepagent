#----------------------------------------------------------------------
# 채울 값 정하기 (DA-026 FR-011 ~ 014) — 모자라거나 두 뜻이면 묻는다. 지어내지 않는다
#
# 호출 예시
# maker = ValueMaker(recipe=recipe, profile={'부서': '…'}, holidays_dir='config/holidays', today=date.today(), read_line=input, show=print)
# values = maker.make(text='낼부터 3일간 가사일로', phrases={'시작일': '낼부터', …})
#----------------------------------------------------------------------
import re
from datetime import date
from urllib.parse import quote

from .dates import Period, count_workdays, format_date, make_periods, parse_date, parse_days, parse_until, read_holidays, shown_date
from .types import FormValue, StepStopped, ValueRule, WebRecipe

__all__ = ["ValueMaker", "fill_text", "fill_url", "card_lines"]

WORD_ENDINGS = ("로", "으로", "때문에", " 때문에")
OTHER_DATE = re.compile(r"\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}")
MAX_TRIES = 3                           # 같은 것을 다시 묻는 횟수
MAX_LEAVE_DAYS = 10                     # 연차 칸에서 고를 수 있는 가장 큰 값
PART_DAY = re.compile(r"반차|반일|반나절|시간\s*(휴가|연차|차)|\d+\s*시간|\d\.\d+\s*일|0\.5|반반차|교대")     # 다루지 않는 휴가


# '휴가신청서({부서}_{이름})' 에 값 넣기 => 값 속의 {…} 는 다시 풀지 않음
def fill_text(pattern:str, values:dict[str, FormValue])->str:
    return re.sub(r"\{([^{}]*)\}", lambda matched: values[matched.group(1)].text, pattern)


# [bong][2026-12-27] 주소에 값 넣기 => 값의 / ? # 까지 모두 %2F 처럼 바꿔 다른 주소로 새지 않게 (DA-028 FR-012)
def fill_url(pattern:str, values:dict[str, FormValue])->str:
    return re.sub(r"\{([^{}]*)\}", lambda matched: quote(values[matched.group(1)].text, safe=""), pattern)


class ValueMaker:

    # -in : profile = 내 설정 {'부서': …}, read_line = 한 줄 받는 함수, show = 글 보이는 함수
    def __init__(self, recipe:WebRecipe, profile:dict[str, str], holidays_dir:str, today:date, read_line, show):
        self.recipe = recipe
        self.profile = profile
        self.holidays_dir = holidays_dir
        self.today = today
        self.read_line = read_line
        self.show = show
        self.period:Period | None = None                # 정해진 기간 (확인 카드에 보임)
        self.asked = 0                                  # 되물은 횟수

    #------------------------------------------------------------------
    # 모두 정하기
    # -in : text = 사용자의 말, phrases = 말에서 찾은 조각
    # -out: {'시작일': FormValue, …} (정할 수 없으면 StepStopped)
    #------------------------------------------------------------------
    def make(self, text:str, phrases:dict[str, str])->dict[str, FormValue]:
        has_period = any(rule.kind == "date" for rule in self.recipe.values)
        if has_period and PART_DAY.search(text) is not None:
            raise StepStopped("반차 · 시간 휴가 · 소수점 일수는 다루지 않습니다. 직접 올려 주세요")
        values:dict = {}
        if has_period:
            self._check_other_dates(text=text, phrases=phrases)
            self._make_period(phrases=phrases, values=values)
        for rule in self.recipe.values:
            if rule.kind == "text":
                values[rule.name] = self._make_text(rule=rule, phrase=phrases.get(rule.name, ""))
            elif rule.kind == "profile":
                values[rule.name] = self._make_profile(rule)
        return values

    # 쓴 조각 말고도 날짜가 더 있으면 확인 => '1월 6일이랑 1월 8일' 을 이어진 이틀로 채우지 않게
    def _check_other_dates(self, text:str, phrases:dict):
        left = text
        for phrase in sorted(phrases.values(), key=len, reverse=True):
            is_other = phrase == phrases.get(self._rule("days").name) and "까지" not in phrase and OTHER_DATE.search(phrase) is not None
            if not is_other:                            # 일수 조각에 '까지' 없이 날짜가 있으면('1월 8일 이틀') 다른 날짜로 봄
                left = left.replace(phrase, " ", 1)
        others = [found.group(0) for found in OTHER_DATE.finditer(left)]
        if len(others) > 0 and not self._ask_yes(f'말에 다른 날짜도 있습니다: {", ".join(others)}. 이어진 기간 하나로 채워도 되나요? [y/N] '):
            raise StepStopped("나눠 쓰는 휴가는 다루지 않습니다. 직접 올려 주세요")

    # 한 줄 묻기 (빈 줄 · 읽지 못한 답은 다시, 세 번 안 되면 멈춤) => read(answer) 가 None 이 아니면 그 값
    def _ask(self, prompt:str, read, hint:str):
        for _ in range(MAX_TRIES):
            self.asked += 1
            found = read(self.read_line(prompt).strip())
            if found is not None:
                return found
            self.show(hint)
        raise StepStopped("값을 정하지 못해 그만둡니다")

    def _ask_yes(self, prompt:str)->bool:
        self.asked += 1
        return self.read_line(prompt).strip().lower() in ["y", "yes", "예", "네"]

    def _rule(self, kind:str)->ValueRule | None:
        for rule in self.recipe.values:
            if rule.kind == kind:
                return rule
        return None

    #------------------------------------------------------------------
    # 기간 => 시작일 · 일수 · 종료일 · 근무일 수
    #------------------------------------------------------------------
    def _make_period(self, phrases:dict, values:dict):
        # 1) 시작일
        date_rule = self._rule("date")
        date_said = phrases.get(date_rule.name, "")
        date_source = "말"
        start = parse_date(date_said, today=self.today) if date_said != "" else None
        if start is None:
            date_source = "되물음"
            start = self._ask(f'{date_rule.name}은(는) 언제인가요? (예: 내일, 1월 9일): ', read=lambda answer: parse_date(answer, today=self.today),
                              hint="날짜를 읽지 못했습니다. 1월 9일처럼 적어 주세요")

        # 2) 일수 또는 끝나는 날
        days_rule = self._rule("days")
        days_said = phrases.get(days_rule.name, "")
        days_source = "말"
        length = self._read_length(days_said, start=start) if days_said != "" else None
        if length is None:
            days_source = "되물음"
            length = self._ask(f'{shown_date(start)}부터 며칠인가요? (예: 3일, 1월 12일까지): ', read=lambda answer: self._read_length(answer, start=start),
                               hint="기간을 읽지 못했습니다. 3일이나 1월 12일까지처럼 적어 주세요")

        # 3) 쉬는 날을 보고 어떻게 셀지 정함
        self.period = self._choose_period(start=start, length=length, said=days_said)
        if self.period.start < self.today and not self._ask_yes(f'{shown_date(self.period.start)}은(는) 지난 날짜입니다. 맞나요? [y/N] '):
            raise StepStopped("날짜가 달라 그만둡니다")
        if self.period.workdays == 0:
            raise StepStopped("고른 기간에 근무일이 없습니다")
        if self.period.workdays > MAX_LEAVE_DAYS and self._rule("workdays") is not None:
            raise StepStopped(f'연차 칸에서 {MAX_LEAVE_DAYS}일까지만 고를 수 있습니다. 직접 올려 주세요')

        # 4) 값으로
        pattern = self.recipe.date_format
        values[date_rule.name] = FormValue(name=date_rule.name, text=format_date(self.period.start, pattern), said=date_said if date_source == "말" else "", source=date_source)
        all_days = (self.period.end - self.period.start).days + 1
        values[days_rule.name] = FormValue(name=days_rule.name, text=str(all_days), said=days_said if days_source == "말" else "", source=days_source)
        for kind, value_text in [("end_date", format_date(self.period.end, pattern)), ("workdays", str(self.period.workdays))]:
            rule = self._rule(kind)
            if rule is not None:
                values[rule.name] = FormValue(name=rule.name, text=value_text, source="계산")

    # '3일간' → 3, '1월 12일까지' → 그 날짜
    def _read_length(self, text:str, start:date)->int | date | None:
        until = parse_until(text, start=start, today=self.today)
        if until is None and OTHER_DATE.search(text) is not None:       # '1월 8일 이틀' 은 며칠인지 모름
            return None
        return until if until is not None else parse_days(text)

    # 휴일 표는 기간이 걸친 해를 모두 봄 (근무일로 세면 늘어나므로 다음 해까지 넉넉히)
    def _holidays(self, start:date, last:date)->dict:
        holidays = read_holidays(self.holidays_dir, years=list(range(start.year, last.year + 1)))
        if len(holidays.missing_years) > 0:
            years = ", ".join(str(year) for year in holidays.missing_years)
            if not self._ask_yes(f'{years}년 휴일 표가 없어 주말만 압니다. 공휴일이 끼지 않은 것이 맞나요? [y/N] '):
                raise StepStopped(f'{years}년 휴일 표가 없어 그만둡니다 ({self.holidays_dir})')
        return holidays.days

    def _choose_period(self, start:date, length:int | date, said:str)->Period:
        if isinstance(length, date):                    # 끝나는 날을 말했으면 셀 방법이 하나뿐
            off_days = self._holidays(start=start, last=length)
            return Period(label="", start=start, end=length, workdays=count_workdays(start=start, end=length, off_days=off_days))
        first_end = make_periods(start=start, days=length, off_days={})[-1].end
        off_days = self._holidays(start=start, last=first_end)
        periods = make_periods(start=start, days=length, off_days=off_days)
        if periods[-1].end.year > first_end.year:       # 근무일로 세다 다음 해로 넘어감
            off_days = self._holidays(start=start, last=periods[-1].end)
            periods = make_periods(start=start, days=length, off_days=off_days)
        if len(periods) == 1:
            return periods[0]

        self.show(f'"{said if said != "" else f"{length}일"}"에 주말이나 공휴일이 끼어 있습니다. 어느 쪽인가요?')
        for number, period in enumerate(periods, start=1):
            self.show(f'  {number}. {period.label} {length}일   {shown_date(period.start)} ~ {shown_date(period.end)}, 근무일 {period.workdays}일')
        number = self._ask("번호: ", read=lambda answer: int(answer) if answer in ["1", "2"] else None, hint="1 이나 2 를 적어 주세요")
        return periods[number - 1]

    # 글 => 말에 없으면 묻고, 레시피에 적은 말은 바꿔 적음
    def _make_text(self, rule:ValueRule, phrase:str)->FormValue:
        source = "말"
        if phrase == "" or len(phrase) > rule.max_chars:
            source = "되물음"
            phrase = self._ask(f'{rule.name}은(는) 무엇인가요? ({rule.max_chars}자까지): ', read=lambda answer: answer if 0 < len(answer) <= rule.max_chars else None,
                               hint=f'1 ~ {rule.max_chars}자로 적어 주세요')
        # 모델이 말끝까지 옮겼어도 레시피에 적은 말이면 바꿈 ('가사일로' → '가사일' → '가사'). 그 밖의 말은 자르지 않음
        text = rule.replace.get(phrase, phrase)
        for before, after in rule.replace.items():
            if any(phrase == before + ending for ending in WORD_ENDINGS):
                text = after
        return FormValue(name=rule.name, text=text, said=phrase if source == "말" else "", source=source)

    def _make_profile(self, rule:ValueRule)->FormValue:
        text = self.profile.get(rule.name, "").strip()
        if text != "":
            return FormValue(name=rule.name, text=text, source="내 설정")
        text = self._ask(f'{rule.name}은(는)? (config/config.local.toml 파일의 [web_form.profile] 에 적어 두면 다음부터 묻지 않습니다): ', read=lambda answer: answer if 0 < len(answer) <= rule.max_chars else None,
                         hint="빈 값은 안 됩니다")
        return FormValue(name=rule.name, text=text, source="되물음")


#----------------------------------------------------------------------
# 승인 앞에 보일 카드 => 실제로 칸에 넣을 글을 단계 순서로 모두 보임
# -in : values = 정한 값, login_text = '자동 (…)' | '직접'
#----------------------------------------------------------------------
def card_lines(recipe:WebRecipe, values:dict[str, FormValue], period:Period | None, login_text:str)->list[str]:
    rows:list = []
    for step in recipe.steps:
        if step.kind in ("fill", "select"):
            number = f' {step.target.index}' if step.target.of > 1 else ""
            names = re.findall(r"\{([^{}]*)\}", step.value)
            notes = [f'"{values[name].said}"' for name in names if values[name].said != ""]
            sources = {values[name].source for name in names} - {"말"}
            note_text = " ".join(notes + sorted(sources))
            rows.append((step.target.text + number, fill_text(step.value, values) + (f'   ← {note_text}' if note_text != "" else "")))
        elif step.kind == "open":                       # [bong][2026-12-27] 주소에 넣는 값도 보임
            rows += [(name, values[name].text + (f'   ← "{values[name].said}"' if values[name].said != "" else "")) for name in re.findall(r"\{([^{}]*)\}", step.value)]
    if period is not None:
        rows.append(("기간 확인", f'{shown_date(period.start)} ~ {shown_date(period.end)}, 근무일 {period.workdays}일'))
    is_shop = any(step.kind == "choose" for step in recipe.steps)       # [bong][2026-12-25] DA-028
    if not is_shop:
        rows.append(("확인 못 함", "남은 연차, 같은 기간에 이미 올린 문서" if period is not None else "같은 문서를 이미 올렸는지"))
    if login_text != "":
        rows.append(("로그인", login_text))
    lines = ["이렇게 채웁니다. 올리지는 않습니다."]
    if is_shop:
        lines = ["이렇게 찾아 견줍니다. 고른 것만 장바구니에 담고, 결제하지는 않습니다."]
        if not any(step.kind == "cart" for step in recipe.steps):       # [bong][2026-12-27] 장바구니가 없는 곳
            lines = ["이렇게 찾아 견줍니다. 고른 상품의 화면만 열고, 담거나 결제하지는 않습니다."]
    lines += [f'  {name}: {text}' for name, text in rows]
    lines.append("  직접 할 것:")
    lines += [f'    {number}. {line}' for number, line in enumerate(recipe.steps[-1].lines, start=1)]
    return lines
