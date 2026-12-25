#----------------------------------------------------------------------
# 프로그램 레시피 시험 · 측정에서 함께 쓰는 것 (DA-029) — 레시피 놓기, 지어낸 프로그램의 설정, 진짜 명령 돌리기
#----------------------------------------------------------------------
import os
import shutil

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_DIR = os.path.join(PROJECT_DIR, "레시피")
FIXTURE_DIR = os.path.join(PROJECT_DIR, "tests", "eval_fixtures", "app_recipe")
CHECKED = "2026-12-25 시험 (지어낸 프로그램)"
SAID = {"메신저글쓰기": "김민지에게 내일 회의는 3시로 바뀌었습니다 라고 적어줘",
        "비품신청쓰기": "개발팀에서 쓸 무선 마우스 5개 신청서 써줘. 사유는 기존 마우스 고장이야"}


# 예시 레시피를 시험 폴더에 복사 -out: 레시피들이 있는 폴더
def copy_samples(folder:str)->str:
    target = os.path.join(folder, "recipes")
    for name in ["메신저글쓰기", "비품신청쓰기", "VSCode메모쓰기"]:
        shutil.copytree(os.path.join(SAMPLE_DIR, name), os.path.join(target, name), dirs_exist_ok=True)
    return target


# 지어낸 프로그램의 설정 -in : app_paths = {'가온톡': '….app'}, args = 프로그램에 줄 인자
def fake_programs(app_paths:dict, args:list[str])->list[dict]:
    return [{"name": name, "path": path, "args": args, "new_instance": True, "terms_checked": CHECKED} for name, path in app_paths.items()]


# 프로그램이 적은 기록 (눌린 것들) -out: ['start', 'open 김민지', …]
def read_events(log_path:str)->list[str]:
    if not os.path.isfile(log_path):
        return []
    with open(log_path, encoding="utf-8") as f:
        return [line.rstrip("\n") for line in f]
