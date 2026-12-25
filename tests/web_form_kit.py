#----------------------------------------------------------------------
# 화면 레시피 시험에서 함께 쓰는 것 (DA-026) — 레시피 만들기 · 실제 브라우저 찾기
#----------------------------------------------------------------------
import importlib.util
import os

from da_app.config import load_config
from da_core import ConfigError

SITE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_fixtures", "web_form", "site.py")
_spec = importlib.util.spec_from_file_location("fake_form_site", SITE_FILE)
fake_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_site)

TEST_LOGIN = f"id: {fake_site.TEST_ID}\npassword: '{fake_site.TEST_PASSWORD}'\n"        # 지어낸 계정의 로그인.yaml
NAME = "휴가신청시험"
SKILL = f"""---
name: {NAME}
description: 휴가신청서를 채움
allowed-tools: fill_web_form
---
휴가신청서를 채운다. 결재요청은 사람이 누른다.
"""
STEPS = """version: 1
start: http://LOGIN/
sites: [LOGIN, APP]
login:
  site: LOGIN
  id_field: 아이디 또는 회사 이메일
  password_field: Password
  button: 로그인
  done_site: APP
values:
  시작일: {kind: date}
  일수: {kind: days}
  종료일: {kind: end_date}
  연차: {kind: workdays}
  사유: {kind: text, max: 50, replace: {가사일: 가사}}
  부서: {kind: profile}
  이름: {kind: profile}
date_format: yyyy.mm.dd
steps:
  - login
  - open: http://APP/list
  - click: {name: 휴가신청서, within: table}
  - expect: {row: 휴가사유}
  - fill: {label: 문서제목, value: "휴가신청서({부서}_{이름})"}
  - select: {row: 연차, value: "{연차}"}
  - fill: {row: 휴가사유, value: "{사유}"}
  - fill: {row: 휴가기간, index: 1, of: 4, value: "{시작일}"}
  - fill: {row: 휴가기간, index: 2, of: 4, value: "{종료일}"}
  - hand_over:
      - "[결재선]에서 결재자를 지정하세요. 빠뜨리면 자가결재로 바로 최종승인됩니다"
      - 내용을 확인하고 [결재요청]을 누르세요
"""


# 시험용 레시피 폴더 만들기 -out: 폴더 경로
def write_web_recipe(folder, login_site:str="127.0.0.1:1", app_site:str="127.0.0.1:2", steps:str=STEPS, skill:str=SKILL, login:str | None=None)->str:
    path = os.path.join(str(folder), NAME)
    os.makedirs(path, exist_ok=True)
    files = {"SKILL.md": skill, "화면단계.yaml": steps.replace("LOGIN", login_site).replace("APP", app_site)}
    if login is not None:
        files["로그인.yaml"] = login
    for name, text in files.items():
        with open(os.path.join(path, name), "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(os.path.join(path, name), 0o600)
    return path


# 시험에 쓸 브라우저 => 이 컴퓨터 설정의 [web_form].browser (없으면 auto)
def browser_path()->str:
    try:
        return os.path.expanduser(load_config().get("web_form", {}).get("browser", "auto"))
    except ConfigError:
        return "auto"
