#----------------------------------------------------------------------
# 조사 보고 시험의 바탕 (DA-051) — 임시 폴더의 설정 · 가짜 사이트 · 가짜 모델 · 가짜 음성
#----------------------------------------------------------------------
import os

from da_app.research_order import make_order
from da_app.research_cli import put_schedule
from da_app.research_run import ResearchHands
from da_app.research_setup import ResearchParts, research_settings
from da_app.schedule import ScheduleStore
from da_research import PageFetcher, SeenStore, make_search
from fake_sites import FakeLlm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ECONOMY = {"name": "경제", "keywords": ["한국 경제"], "range": "web+sites", "sites": ["https://econ.test/"], "pick": 2}
BASEBALL = {"name": "프로야구", "keywords": ["프로야구"], "range": "web", "sites": [], "pick": 2}


# 운영체제 스케줄러 흉내
class FakeScheduler:
    name = "fake"

    def __init__(self):
        self.installed:dict = {}

    def install(self, schedule_id, every, argv, workdir, log_path):
        self.installed[schedule_id] = (every.text(), argv)

    def remove(self, schedule_id):
        self.installed.pop(schedule_id, None)

    def is_installed(self, schedule_id):
        return schedule_id in self.installed


# 실행 기록 흉내
class Notebook:
    def __init__(self):
        self.rows:list = []

    def write_research(self, **values):
        self.rows.append(values)

    def write(self, **values):
        pass


def research_config(tmp_path, **research)->dict:
    return {"llm": {"base_url": "http://127.0.0.1:9/v1", "model": "fake"}, "tools": {"enabled": ["audio"], "audio": {}},
            "recipes": {"dirs": [os.path.join(ROOT, "레시피")], "index_file": False}, "care": {"enabled": True, "file": str(tmp_path / "care.sqlite")},
            "mail": {"enabled": False}, "schedule": {"file": str(tmp_path / "schedules.json"), "output_dir": str(tmp_path / "결과")},
            "research": {"enabled": True, "file": str(tmp_path / "research.sqlite"), "search": "searxng", "search_url": "http://127.0.0.1:1", **research}}


# 밖의 일을 모두 가짜로 -option : llm · has_search · audio(함수)
class Hands(ResearchHands):
    def __init__(self, sites, llm=None, has_search=True, audio=None):
        self.alerts:list = []
        self.waits:list = []
        self.llm = llm or FakeLlm()

        def parts(config):
            store = SeenStore(research_settings(config)["file"])
            fetcher = PageFetcher(practice_port=sites.port, is_practice_only=True, default_gap_sec=0)
            search = make_search(kind="searxng" if has_search else "", fetcher=fetcher, store=store, monthly_limit=300, url=f'http://127.0.0.1:{sites.port}')
            return ResearchParts(store=store, fetcher=fetcher, search=search, llm=self.llm)

        async def make_sound(settings, text, out_path, notify):
            with open(out_path, "wb") as file:
                file.write(b"SOUND" + text.encode())
            return 60.0

        async def sleep(seconds):
            self.waits.append(seconds)

        def alert(title, text):
            self.alerts.append((title, text))
            return True
        super().__init__(parts=parts, audio=audio or make_sound, alert=alert, sleep=sleep)


def make_store(config)->ScheduleStore:
    return ScheduleStore(config["schedule"]["file"])


# 허락한 예약 하나 -out: (store, item)
def add_schedule(config, scheduler=None, **values):
    order = make_order(config, {"name": "아침소식", "every": "매일 06:00", "topics": [BASEBALL, ECONOMY], **values})
    store = make_store(config)
    return store, put_schedule(config, store=store, order=order, scheduler=scheduler or FakeScheduler())
