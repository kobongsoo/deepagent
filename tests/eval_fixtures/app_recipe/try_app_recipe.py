#----------------------------------------------------------------------
# 프로그램 레시피 직접 해 보기 (DA-029) — 지어낸 프로그램을 띄워 진짜 명령과 같은 길로 한 번 돌림. 설정 파일은 바꾸지 않음
# - 실행 : 맥의 터미널에서
#          PYTHONPATH=$(ls -d packages/* | paste -sd: -) .venv/bin/python tests/eval_fixtures/app_recipe/try_app_recipe.py 메신저글쓰기 "김민지에게 내일 회의는 3시로 바뀌었습니다 라고 적어줘"
#          … try_app_recipe.py 비품신청쓰기 "개발팀에서 쓸 무선 마우스 5개 신청서 써줘. 사유는 기존 마우스 고장이야"
#          … try_app_recipe.py 메신저글쓰기 "…" dup       # 같은 이름이 둘인 화면 => 멈추는 것 보기
# - 준비 : 모델 서버(8085), 터미널에 [손쉬운 사용] · [화면 기록] 권한, 명령줄 개발 도구(swiftc)
# - 끝나면 띄운 프로그램을 그대로 둔다. 다 봤으면 직접 닫는다
#----------------------------------------------------------------------
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [TESTS_DIR, os.path.join(TESTS_DIR, "eval_fixtures", "app_recipe")]

from app_recipe_kit import SAID, copy_samples, fake_programs  # noqa: E402
from build import build_apps  # noqa: E402
from da_adapters import JsonlRecorder  # noqa: E402
from da_app.app_recipe_cli import run_app_recipe  # noqa: E402
from da_app.config import load_config  # noqa: E402
from da_app.recipes import find_recipe  # noqa: E402

if __name__ == "__main__":
    recipe_name = sys.argv[1] if len(sys.argv) > 1 else ""
    if recipe_name not in SAID:
        sys.exit(f'레시피 이름을 적어 주세요: {" · ".join(SAID)}')
    said = sys.argv[2] if len(sys.argv) > 2 else SAID[recipe_name]
    variant = sys.argv[3] if len(sys.argv) > 3 else "normal"
    folder = os.path.join(tempfile.gettempdir(), "deepagent_app_recipe")

    # 설정은 메모리에서만 바꿈
    config = load_config(None)
    config["llm"]["model"] = os.environ.get("DA_MODEL", config["llm"]["model"])
    config["recipes"] = {"dirs": [copy_samples(folder)]}
    programs = fake_programs(build_apps(os.path.join(folder, "apps")), ["--log", os.path.join(folder, "events.log"), "--variant", variant])
    config["app_recipe"] = {"enabled": True, "folders": [], "step_timeout_sec": 5, "programs": programs}
    sys.exit(run_app_recipe(config=config, recipe=find_recipe(config=config, name=recipe_name), text=said, recorder=JsonlRecorder(folder=os.path.join(folder, "runs")), notify=print))
