#----------------------------------------------------------------------
# 시험이 실제 작업 장부 · 메일을 켜지 않는지 (tests/conftest.py 확인)
# - 실행 : .venv/bin/python -m pytest tests/test_personal_settings_kept_out.py
#----------------------------------------------------------------------
import pytest

from da_app.config import load_config


# 개인 설정에서 켜 두었어도 시험에서는 꺼져 있어야 함
@pytest.mark.parametrize("name", ["care", "mail", "worklog", "research"])
def test_personal_features_are_off(name:str):
    assert load_config()[name]["enabled"] is False
