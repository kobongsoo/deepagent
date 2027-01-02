#----------------------------------------------------------------------
# 시험이 이 컴퓨터의 실제 기록에 닿지 않게 (모든 시험에 저절로 걸림)
# - 설치 : 없음 (pytest 가 tests/ 를 모을 때 먼저 읽음)
# - 실행 : .venv/bin/python -m pytest tests
# - 까닭 : 개인 설정(config/config.local.toml)에서 메일 · 작업 장부를 켜 두면, 그 설정을 읽는 시험이
#          ~/.deepagent 의 진짜 장부에 "사과 사 줘" 같은 시험 글을 적었음 (2027-01-02, 50건)
# - 막는 법 : 개인 설정을 읽을 때 아래 절만 빼고 읽음 => 저장소의 기본값(꺼짐)이 됨. 파일은 고치지 않음
#----------------------------------------------------------------------
import os

from da_app import config as app_config

# 실제 메일함 · 카드 · 장부 · 예약 · 보고서 기록에 닿는 절들
PERSONAL_SECTIONS = ["care", "mail", "worklog", "research", "schedule"]
REAL_LOCAL_PATH = os.path.realpath(os.path.join(os.path.dirname(app_config.DEFAULT_CONFIG_PATH), app_config.LOCAL_CONFIG_NAME))

_read_real_toml = app_config._read_toml                 # 바꾸기 전의 원래 함수


#----------------------------------------------------------------------
# 설정 파일 읽기 => 이 컴퓨터의 개인 설정이면 위의 절들을 뺌
# -in : path = 'config/config.local.toml'
# -out: 설정 dict. 시험이 임시 폴더에 만든 설정 파일은 그대로
#----------------------------------------------------------------------
def _read_toml_without_personal(path:str)->dict:
    data = _read_real_toml(path)
    if os.path.realpath(path) == REAL_LOCAL_PATH:
        for name in PERSONAL_SECTIONS:
            data.pop(name, None)
    return data


app_config._read_toml = _read_toml_without_personal
