#----------------------------------------------------------------------
# 예약 파일 (DA-011) — [schedule].file (기본 ~/.deepagent/schedules.json, 본인만 읽음)
# - 질문 글은 여기에만 둔다. OS 스케줄러에는 예약 ID 만 넣는다 (FR-007)
# - 쓸 때는 임시 파일에 쓴 뒤 바꿔 끼운다 => 쓰다 꺼져도 예약 파일이 반만 남지 않음
#
# 호출 예시
# store = ScheduleStore('~/.deepagent/schedules.json')
# item = store.add(question='이번 주 바뀐 규정을 요약해줘', every='매주 월 09:00', output_dir='/…/예약결과', os_name='launchd')
# store.items() / store.get('sch_01') / store.remove('sch_01') / store.set_last('sch_01', {...})
#----------------------------------------------------------------------
import contextlib
import json
import os
import sys
import tempfile
from datetime import datetime

__all__ = ["ScheduleStore", "STORE_SCHEMA"]

STORE_SCHEMA = 1                             # 예약 파일 판
ID_PREFIX = "sch_"
MAX_HISTORY = 60                             # [bong][2027-01-02] 예약마다 남기는 지난 결과 수 (DA-051)


class ScheduleStore:

    # -in : path = '~/.deepagent/schedules.json' (없어도 됨)
    def __init__(self, path:str):
        assert path, f'path is empty'
        self.path = os.path.abspath(os.path.expanduser(path))

    #------------------------------------------------------------------
    # 읽기 => 파일이 없으면 빈 예약, 깨졌으면 ValueError (지우고 새로 쓰지 않음 — 사용자의 예약을 잃지 않게)
    # -out: {'schema': 1, 'next_number': 1, 'items': [...]}
    #------------------------------------------------------------------
    def _load(self)->dict:
        if not os.path.exists(self.path):
            return {"schema": STORE_SCHEMA, "next_number": 1, "items": []}
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise ValueError(f'예약 파일을 읽을 수 없습니다: {self.path} ({e})') from e
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError(f'예약 파일 모양이 다릅니다: {self.path}')
        data.setdefault("next_number", len(data["items"]) + 1)
        return data

    # 쓰기 (임시 파일 → 바꿔 끼우기, 본인만 읽게 0o600)
    def _save(self, data:dict):
        folder = os.path.dirname(self.path)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(prefix=".schedules-", suffix=".tmp", dir=folder)   # mkstemp 는 0o600 으로 만듦
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(temp_path, self.path)
        except BaseException:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise

    # [bong][2027-01-02] 읽고 고쳐 쓰는 동안 다른 프로그램을 기다리게 함 (DA-051)
    # => 웹 화면과 OS 가 부른 실행이 같은 때 쓰면 한쪽이 적은 것이 사라지던 것을 막음
    @contextlib.contextmanager
    def _turn(self):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        with open(self.path + ".lock", "a+") as handle:
            if sys.platform.startswith("win"):
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if sys.platform.startswith("win"):
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def items(self)->list[dict]:
        return self._load()["items"]

    # 예약 하나 (없으면 None)
    def get(self, schedule_id:str)->dict | None:
        for item in self.items():
            if item.get("id") == schedule_id:
                return item
        return None

    #------------------------------------------------------------------
    # 예약 더하기 => 번호는 지운 번호를 다시 쓰지 않음 (옛 결과 파일 이름과 섞이지 않게)
    # -in : question = 질문, every = Every.text() 글, output_dir = 결과 폴더, os_name = 'launchd' | 'cron' | 'schtasks'
    # [bong][2026-12-24] -option : recipe = {'name', 'sha'} 면 그 레시피로 돌림. 이때 question 은 덧붙일 말 ('' 도 됨, DA-013)
    # [bong][2027-01-02] -option : extra = 조사 보고의 칸 {'order', 'consent', 'is_on', …} (DA-051)
    # -out: item:dict = 만든 예약
    #------------------------------------------------------------------
    def add(self, question:str, every:str, output_dir:str, os_name:str, recipe:dict | None=None, extra:dict | None=None)->dict:
        with self._turn():
            return self._add(question=question, every=every, output_dir=output_dir, os_name=os_name, recipe=recipe, extra=extra)

    def _add(self, question:str, every:str, output_dir:str, os_name:str, recipe:dict | None, extra:dict | None)->dict:
        assert question.strip() or recipe is not None, f'question is empty'
        data = self._load()
        number = int(data["next_number"])
        item = {"id": f'{ID_PREFIX}{number:02d}', "question": question, "every": every, "output_dir": output_dir,
                "created": datetime.now().astimezone().isoformat(timespec="seconds"), "os": os_name, "last": None}
        if recipe is not None:
            item["recipe"] = recipe
        item.update(extra or {})
        data["items"].append(item)
        data["next_number"] = number + 1
        self._save(data)
        return item

    # 지우기 -out: 지웠으면 True
    def remove(self, schedule_id:str)->bool:
        with self._turn():
            return self._remove(schedule_id)

    def _remove(self, schedule_id:str)->bool:
        data = self._load()
        kept:list = []
        for item in data["items"]:
            if item.get("id") != schedule_id:
                kept.append(item)
        if len(kept) == len(data["items"]):
            return False
        data["items"] = kept
        self._save(data)
        return True

    # 마지막 실행 적기 -in : last = {'time', 'status', 'run_id', 'file'}
    def set_last(self, schedule_id:str, last:dict):
        self.change(schedule_id, {"last": last})

    #------------------------------------------------------------------
    # [bong][2027-01-02] 몇 칸만 고치기 (DA-051)
    # -in : values = {'is_on': False} => 적은 칸만 바뀜
    # -option : result = 지난 결과에 더할 한 줄 {'time', 'status', 'files', …}
    # -out: 고친 예약 (그사이 지웠으면 None)
    #------------------------------------------------------------------
    def change(self, schedule_id:str, values:dict, result:dict | None=None)->dict | None:
        with self._turn():
            data = self._load()
            changed = None
            for item in data["items"]:
                if item.get("id") == schedule_id:
                    item.update(values)
                    if result is not None:
                        item["results"] = (item.get("results", []) + [result])[-MAX_HISTORY:]
                    changed = item
            if changed is not None:
                self._save(data)
            return changed
