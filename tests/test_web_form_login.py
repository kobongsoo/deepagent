#----------------------------------------------------------------------
# 저장된 로그인 시험 (DA-026) — 로그인.yaml 을 읽어도 되는지, 어디에도 새지 않는지
#----------------------------------------------------------------------
import copy
import os
import pickle
import subprocess
import sys

import pytest

from da_adapters import read_runs
from da_app.config import PROJECT_ROOT
from da_web_form import LoginSecret, read_login
from test_web_form import FakeBrowser, make_config, run_command
from web_form_kit import STEPS, write_web_recipe


def read(tmp_path, text:str, **options)->tuple:
    folder = write_web_recipe(tmp_path, login=text)
    return read_login(folder=folder, **{"read_roots": [], "home": str(tmp_path), **options})


# YAML 이라면 잘리거나 바뀔 글자도 적은 그대로
@pytest.mark.parametrize("password", ["0123", "yes", "a#b", "a #b", "!abc", "@ab:c", "*x&y", "a: b", "%p", "비번77", "{a}", "a'b\"c", "| x"])
def test_password_is_taken_as_written(tmp_path, password):
    secret, reason = read(tmp_path, f'# 메모\nid: user01\npassword: {password}\n')
    assert reason == "" and (secret.id, secret.password) == ("user01", password)


def test_quotes_env_and_empty(tmp_path, monkeypatch):
    assert read(tmp_path, "id: a\npassword: ' x '\n")[0].password == " x "
    monkeypatch.setenv("DA_TEST_PW", "환경값")
    assert read(tmp_path, "id: a\npassword: env:DA_TEST_PW\n")[0].password == "환경값"
    assert "환경변수가 없습니다" in read(tmp_path, "id: a\npassword: env:DA_NONE\n")[1]
    assert read(tmp_path, "id:\npassword:\n") == (None, "")                   # 비어 있으면 사람이 로그인
    assert read(tmp_path, "id: a\npassword:\n")[0].password == ""             # 아이디만
    assert read(tmp_path, "password: b\n") == (None, "id 가 비어 있습니다")
    assert read_login(folder=str(tmp_path / "없음"), read_roots=[]) == (None, "")


def test_errors_do_not_show_the_text(tmp_path):
    for text in ["id: a\nabcd1234\n", "id: a\npassword: x\npassword: abcd1234\n", "id: a\npw: abcd1234\n"]:
        secret, reason = read(tmp_path, text)
        assert secret is None and "번째 줄" in reason and "abcd1234" not in reason


def test_place_and_permission(tmp_path):
    text = "id: a\npassword: b\n"
    assert "사용자 폴더 밖" in read(tmp_path, text, home=str(tmp_path / "home"))[1]
    assert "프로그램 폴더" in read(tmp_path, text, shared_folder=str(tmp_path))[1]
    assert "모델이 읽을 수 있는" in read(tmp_path, text, read_roots=[str(tmp_path)])[1]
    folder = write_web_recipe(tmp_path, login=text)
    path = os.path.join(folder, "로그인.yaml")
    if sys.platform != "win32":
        os.chmod(path, 0o644)
        secret, reason = read_login(folder=folder, read_roots=[], home=str(tmp_path))
        assert secret is None and f"chmod 600 '{path}'" in reason
        os.chmod(path, 0o600)
        os.rename(path, tmp_path / "진짜")
        os.symlink(tmp_path / "진짜", path)
        assert "보통 파일이 아닙니다" in read_login(folder=folder, read_roots=[], home=str(tmp_path))[1]


def test_secret_does_not_print():
    secret = LoginSecret("user01", "pw-1234")
    assert "user01" not in f'{secret} {secret!r} {[secret]}' and "pw-1234" not in f'{secret} {secret!r} {[secret]}'
    for save in [pickle.dumps, copy.copy]:
        with pytest.raises(TypeError):
            save(secret)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name in ["DEBUG", "PWDEBUG", "DEBUG_FILE"]:
        monkeypatch.delenv(name, raising=False)
    return tmp_path


# 명령까지 이어서 => 저장된 계정으로 들어가고, 보인 글 · 기록에 없음
def test_command_uses_the_saved_login(home, capsys):
    write_web_recipe(home / "recipes", login="id: user01\npassword: pw-1234\n")
    config = make_config(home)
    code, shown, browser = run_command(config, home, save_text=True)
    assert code == 0 and ("login", "user01") in browser.log and "자동 (저장된 계정)" in shown
    assert read_runs(config["trace"]["dir"])[0][0]["web_form"]["login"] == "auto"
    everything = shown + capsys.readouterr().err + "".join(path.read_text(encoding="utf-8") for path in (home / "logs").iterdir())
    assert "pw-1234" not in everything and "user01" not in everything


@pytest.mark.parametrize("section, env, words", [({"allow_saved_login": False}, "", "allow_saved_login"), ({}, "pw:api", "DEBUG")])
def test_saved_login_is_not_used(home, monkeypatch, section, env, words):
    write_web_recipe(home / "recipes", login="id: user01\npassword: pw-1234\n")
    if env != "":
        monkeypatch.setenv("DEBUG", env)
    code, shown, browser = run_command(make_config(home, **section), home)
    assert code == 0 and "login" not in [entry[0] for entry in browser.log] and words in shown and "브라우저에서 직접" in shown


def test_password_in_the_other_file_stops(home, capsys):
    write_web_recipe(home / "recipes", login="id: user01\npassword: pw-1234\n", steps=STEPS.replace("name: 휴가신청서,", "name: pw-1234,"))
    code, shown, browser = run_command(make_config(home), home, answers=())
    error = capsys.readouterr().err
    assert code == 2 and browser.log == [] and "로그인.yaml 에만" in error and "pw-1234" not in error + shown


def test_git_ignores_the_login_file():
    result = subprocess.run(["git", "check-ignore", "config/recipes/아무거나/로그인.yaml"], cwd=PROJECT_ROOT, capture_output=True)
    assert result.returncode == 0


# 관리자가 저장된 로그인을 금지하면 사용자 설정보다 앞섬 (US2-6)
def test_policy_forbids_the_saved_login(home, monkeypatch):
    from da_app import config as config_module
    from da_app.config import DEFAULT_CONFIG_PATH, load_config
    write_web_recipe(home / "recipes", login="id: user01\npassword: pw-1234\n")
    policy = home / "policy.toml"
    policy.write_text('version = 1\n[fixed]\n"web_form.allow_saved_login" = false\n"web_form.allowed_sites" = ["127.0.0.1:1", "127.0.0.1:2"]\n', encoding="utf-8")
    monkeypatch.setattr(config_module, "default_policy_path", lambda: str(policy))
    (home / "config").mkdir()
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        (home / "config" / "config.toml").write_text(f.read(), encoding="utf-8")
    (home / "config" / "config.local.toml").write_text('[web_form]\nenabled = true\nallow_saved_login = true\nallowed_sites = ["other.com"]\n', encoding="utf-8")
    loaded = load_config(str(home / "config" / "config.toml"))
    config = make_config(home)
    config["_policy"] = loaded["_policy"]
    config["web_form"] = {**config["web_form"], "allowed_sites": loaded["web_form"]["allowed_sites"], "allow_saved_login": loaded["web_form"]["allow_saved_login"]}
    code, shown, browser = run_command(config, home)
    assert code == 0 and "login" not in [entry[0] for entry in browser.log] and "브라우저에서 직접" in shown and "관리자" in shown
