#----------------------------------------------------------------------
# 화면 레시피의 날짜 · 값 시험 (DA-026) — 서버 · 브라우저 없이
#----------------------------------------------------------------------
import os
from datetime import date, timedelta

import pytest

from da_app.config import PROJECT_ROOT
from da_web_form import RecipeFileError, StepStopped, ValueMaker, count_workdays, format_date, make_periods, parse_date, parse_days, parse_until, read_holidays
from test_web_form import parse

TODAY = date(2026, 12, 25)                              # 금요일
HOLIDAYS_DIR = os.path.join(PROJECT_ROOT, "config", "holidays")


@pytest.mark.parametrize("text, expected", [
    ("낼부터", date(2026, 12, 26)), ("내일", date(2026, 12, 26)), ("오늘부터", TODAY), ("모레", date(2026, 12, 27)), ("내일 모레", date(2026, 12, 27)), ("글피부터", date(2026, 12, 28)),
    ("1월 9일", date(2027, 1, 9)), ("1/9부터", date(2027, 1, 9)), ("12월 30일", date(2026, 12, 30)), ("2027-01-09", date(2027, 1, 9)), ("2027년 1월 9일에", date(2027, 1, 9)),
    ("다음 주 월요일부터", date(2026, 12, 28)), ("다음주 금", date(2027, 1, 1)), ("이번 주 목요일", date(2026, 12, 24)),
    ("2월 30일", None), ("연말쯤", None), ("월요일", None), ("며칠", None), ("", None), ("13/1", None)])
def test_parse_date(text, expected):
    assert parse_date(text, today=TODAY) == expected


@pytest.mark.parametrize("text, expected", [("3일간", 3), ("3일", 3), ("3 일 동안", 3), ("하루만", 1), ("이틀", 2), ("사흘간", 3), ("나흘", 4), ("열흘", 10),
                                            ("0일", None), ("99일", None), ("며칠", None), ("일주일", None), ("1.5일", None), ("-2일", None)])
def test_parse_days(text, expected):
    assert parse_days(text) == expected


@pytest.mark.parametrize("text, expected", [("1월 5일까지", date(2027, 1, 5)), ("30일까지", date(2026, 12, 30)), ("다음 주 수요일까지", date(2026, 12, 30)), ("3일간", None),
                                            ("20일까지", None), ("12월 1일까지", None)])
def test_parse_until(text, expected):
    assert parse_until(text, start=date(2026, 12, 28), today=TODAY) == expected


def test_periods():
    holidays = read_holidays(HOLIDAYS_DIR, years=[2026, 2027]).days
    calendar, workdays = make_periods(start=date(2026, 12, 26), days=3, off_days=holidays)
    assert (calendar.start, calendar.end, calendar.workdays) == (date(2026, 12, 26), date(2026, 12, 28), 1)
    assert (workdays.start, workdays.end, workdays.workdays) == (date(2026, 12, 28), date(2026, 12, 30), 3)
    assert len(make_periods(start=date(2026, 12, 28), days=3, off_days=holidays)) == 1
    over = make_periods(start=date(2026, 12, 30), days=3, off_days=holidays)[1]       # 신정 · 주말을 건너 해를 넘김
    assert over.end == date(2027, 1, 4)
    assert format_date(date(2027, 1, 4), "yyyy.mm.dd") == "2027.01.04"


# 정부가 발표한 2027년 '주 5일 근무자의 쉬는 날 119일' 과 맞는지
def test_holiday_tables():
    holidays = read_holidays(HOLIDAYS_DIR, years=[2026, 2027, 2031])
    assert holidays.missing_years == [2031]
    first = date(2027, 1, 1)
    assert 365 - count_workdays(start=first, end=first + timedelta(days=364), off_days=holidays.days) == 119


def test_broken_holiday_table(tmp_path):
    for text in ["year = 2026", 'year = 2026\n[days]\n"2027-01-01" = "신정"', 'year = 2026\n[days]\n"2026-13-01" = "?"']:
        (tmp_path / "2026.toml").write_text(text, encoding="utf-8")
        with pytest.raises(RecipeFileError):
            read_holidays(str(tmp_path), years=[2026])


#######################################################################################################
# 값 정하기
#######################################################################################################
def make(answers, phrases, text="", today=TODAY, holidays_dir=HOLIDAYS_DIR, profile=None)->tuple:
    left, shown = list(answers), []
    maker = ValueMaker(recipe=parse(), profile={"부서": "개발", "이름": "홍길동"} if profile is None else profile, holidays_dir=holidays_dir, today=today,
                       read_line=lambda prompt: (shown.append(prompt), left.pop(0))[1], show=shown.append)
    values = maker.make(text=text, phrases=phrases)
    assert left == [], "묻지 않은 답이 남음"
    return {name: value.text for name, value in values.items()}, "\n".join(shown), maker


def test_no_question_when_clear():
    values, shown, maker = make([], {"시작일": "12월 28일", "일수": "3일간", "사유": "가사일"})
    assert values == {"시작일": "2026.12.28", "일수": "3", "종료일": "2026.12.30", "연차": "3", "사유": "가사", "부서": "개발", "이름": "홍길동"}
    assert shown == "" and maker.asked == 0


def test_asks_what_is_missing():
    values, shown, _ = make(["언젠가", "1월 4일", "이틀", "", "병원"], {}, profile={"부서": "개발", "이름": "홍길동"})
    assert (values["시작일"], values["종료일"], values["연차"], values["사유"]) == ("2027.01.04", "2027.01.05", "2", "병원") and "날짜를 읽지 못했습니다" in shown
    assert make(["영업", "김철수"], {"시작일": "12월 28일", "일수": "하루", "사유": "가사"}, profile={})[0]["이름"] == "김철수"


def test_calendar_or_workdays():
    phrases = {"시작일": "낼부터", "일수": "3일간", "사유": "가사"}
    assert make(["1"], phrases)[0]["연차"] == "1"
    values, shown, _ = make(["2"], phrases)
    assert (values["시작일"], values["종료일"], values["연차"]) == ("2026.12.28", "2026.12.30", "3") and "주말이나 공휴일" in shown
    values, _, _ = make([], {"시작일": "12월 28일", "일수": "1월 5일까지", "사유": "가사"})       # 끝나는 날을 말하면 셀 방법이 하나
    assert (values["종료일"], values["연차"]) == ("2027.01.05", "6")


@pytest.mark.parametrize("answers, phrases, text", [
    ([], {"시작일": "내일"}, "내일 반차 쓸래"), ([], {}, "내일 2시간 휴가"), ([], {}, "1.5일 휴가"),
    (["1"], {"시작일": "낼부터", "일수": "이틀"}, ""),                         # 달력으로 세면 근무일이 없음
    (["2"], {"시작일": "12월 28일", "일수": "11일"}, ""),                      # 연차 칸은 10일까지
    (["n"], {"시작일": "2026-12-21", "일수": "하루"}, "")])                    # 지난 날짜
def test_stops_instead_of_guessing(answers, phrases, text):
    with pytest.raises(StepStopped):
        make(answers, phrases, text=text)


def test_missing_holiday_table_is_told(tmp_path):
    phrases = {"시작일": "12월 28일", "일수": "하루", "사유": "가사"}
    assert "휴일 표가 없어" in make(["y"], phrases, holidays_dir=str(tmp_path))[1]
    with pytest.raises(StepStopped):
        make([""], phrases, holidays_dir=str(tmp_path))


def test_reason_endings_and_split_leave():
    phrases = {"시작일": "12월 28일", "일수": "하루"}
    assert make([], {**phrases, "사유": "가사일로"})[0]["사유"] == "가사"
    assert make([], {**phrases, "사유": "진로"})[0]["사유"] == "진로"          # 모르는 말은 자르지 않음
    said = "1월 6일이랑 1월 8일 이틀 휴가"
    phrases = {"시작일": "1월 6일", "일수": "이틀", "사유": "병원"}
    with pytest.raises(StepStopped, match="나눠"):
        make([""], phrases, text=said)
    with pytest.raises(StepStopped, match="나눠"):      # 모델이 둘째 날짜를 일수에 붙여 옮긴 때
        make(["n"], {**phrases, "일수": "1월 8일 이틀"}, text=said)
    assert make([], {**phrases, "일수": "1월 8일까지"}, text="1월 6일부터 1월 8일까지 3일간")[0]["연차"] == "3"
