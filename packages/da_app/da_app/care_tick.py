#----------------------------------------------------------------------
# 살피기 한 번 (DA-050 T011 · T019 · T021) — OS 스케줄러가 몇 분마다 'deepagent care tick' 으로 부르거나, 웹의 [지금 살펴보기] 가 부름
# - 차례 : 겹침 막기 → 오래된 것 지우기 → 새 메일 줄 세우기 → 하나씩 거르기 · 모델에 묻기 → 카드 → 바로 알림 · 모음
# - 모델이나 메일함이 답하지 않으면 줄에 남겨 두고 다음에 다시 본다. 본 것은 표시해 두 번 알리지 않는다
# - 실행 기록에는 수와 시간만 남긴다 (보낸 사람 · 제목 · 요약 없음, FR-022)
#--------------------------------------------------------------------------------
# 호출 예시
# report = run_tick(config=config);  print(report.text())
#--------------------------------------------------------------------------------
import contextlib
import hashlib
import os
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta

from .research_run import RESEARCH_SOURCE             # [bong][2027-01-02] DA-051
from da_care import DIGEST_MANY, CardDraft, CareStore, choose_place, is_digest_time, parse_clock, parse_quiet, show_alert, sort_digest
from da_core import PortError
from da_mail import Mail, MailAuthError, Verdict, skip_reason

from .care_setup import BOX_LABELS, MAIL_BOX, box_of, care_now, care_settings, care_store, close_source, effective_settings, is_practice, make_judge, make_sources
from .schedule.runner import _try_lock, _unlock
from .care_work import WorkWatch                   # [bong][2027-01-02] 안 끝난 일 (DA-052)
from .worklog_setup import WORK_SOURCE
from .remind import REMIND_SOURCE, told_text       # [bong][2027-01-02] 미리 알림 (DA-052 US7)

__all__ = ["TickReport", "chat_mark_path", "due_text", "mark_chat_busy", "run_tick", "start_watching"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SOURCE = MAIL_BOX                               # 카드 · 그만 표시의 자료 이름 (두 메일함이 같이 씀)
LOGIN_TITLES = {"mail": "메일을 다시 연결해 주세요", "mail_imap": "회사 메일을 다시 연결해 주세요"}
ALWAYS_TAG = "늘 알림"                          # 사용자가 늘 알리라고 정한 사람의 카드 (FR-028)
LOGIN_KEYS = {"mail": "login", "mail_imap": "login-imap"}       # '다시 연결해 주세요' 카드의 key (메일함마다)
OVERLAP = timedelta(minutes=10)                 # 늦게 나타나는 메일이 있어 앞 살피기와 조금 겹쳐 봄 (본 것은 표시로 거름)
DRY_LOOK = timedelta(days=1)                    # 미리 보기를 처음 할 때 볼 기간
MAX_TRIES = 3                                   # 읽을 수 없는 메일은 이만큼 해 보고 넘어감
CHAT_WAIT_SEC = 120                             # 채팅 중이면 이만큼까지 기다렸다 살핌
CHAT_STALE_SEC = 900                            # 채팅 표시가 이보다 오래됐으면 남은 찌꺼기로 봄
STATUS_TEXTS = {"ok": "", "off": "알림 살피기가 꺼져 있습니다", "running": "앞 살피기가 아직 도는 중이라 건너뛰었습니다", "login": "메일 연결이 풀려 쉬고 있습니다. 다시 연결해 주세요",      # [bong][2027-01-02] 탭 이름을 [알림] 으로
                "model_down": "모델 서버가 답하지 않아 남은 메일은 다음에 봅니다", "mail_down": "메일함이 답하지 않아 다음에 다시 봅니다",
                # [bong][2027-01-02] 기다려도 낫지 않는 까닭은 할 일을 함께 알림
                "mail_api": "구글 콘솔에서 Gmail API 가 꺼져 있습니다. [사용]을 누르고 몇 분 뒤 다시 살펴보세요"}


@dataclass
class TickReport:
    status:str = "ok"                           # STATUS_TEXTS 의 이름
    looked:int = 0                              # 이번에 본 메일
    filtered:int = 0                            # 규칙 · 그만 · 이미 답함으로 거른 것
    quiet:int = 0                               # 모델이 '안알림' 으로 가른 것
    cards:int = 0                               # 만들거나 고친 카드
    alerts:int = 0                              # 띄운 PC 알림
    left:int = 0                                # 다음으로 넘긴 메일
    works:int = 0                               # [bong][2027-01-02] 안 끝난 일 카드 (DA-052)
    reminds:int = 0                             # [bong][2027-01-02] 정한 때가 되어 알린 것 (DA-052 US7)
    repeats:int = 0                             # [bong][2027-01-02] 권한 되풀이 (DA-052 US3)
    weeks:int = 0                               # [bong][2027-01-02] 한 주 모음 (DA-052 US5)
    has_mail:bool = True                        # 메일을 살피는 설정인지
    model_calls:int = 0
    where:str = ""                              # [bong][2027-01-02] 메일함이 둘일 때 어느 쪽 까닭인지 ('회사 메일')
    elapsed_sec:float = 0.0

    # 한 줄 글 (터미널 · 화면)
    def text(self)->str:
        counts = f'메일 {self.looked}통을 봄 · 거름 {self.filtered + self.quiet}통 · 카드 {self.cards}장 · 바로 알림 {self.alerts}번'
        if not self.has_mail:                           # [bong][2027-01-02] 장부만 켠 곳 (DA-052)
            counts = f'안 끝난 일 {self.works}건' if self.works > 0 else "새로 알릴 것이 없습니다"
            if self.repeats > 0 and self.works == 0:
                counts = f'되풀이하는 일 {self.repeats}건'
            elif self.repeats > 0:
                counts += f' · 되풀이하는 일 {self.repeats}건'
        else:
            counts += f' · 안 끝난 일 {self.works}건' if self.works > 0 else ""
            counts += f' · 되풀이하는 일 {self.repeats}건' if self.repeats > 0 else ""
        if self.weeks > 0:                              # [bong][2027-01-02] DA-052 US5
            counts = "한 주 모음" + ("" if counts == "새로 알릴 것이 없습니다" else f' · {counts}')
        if self.reminds > 0:                            # [bong][2027-01-02] DA-052 US7
            counts = f'정한 때가 된 알림 {self.reminds}건' + ("" if counts == "새로 알릴 것이 없습니다" else f' · {counts}')
        if self.left > 0:
            counts += f' · 다음에 볼 것 {self.left}통'
        reason = STATUS_TEXTS[self.status]
        if self.where != "" and reason != "":
            reason = f'{self.where}: {reason}'
        if self.status in ["off", "running"] or (self.status == "login" and self.looked == 0):
            return reason
        return counts if reason == "" else f'{reason} ({counts})'


# '오늘까지' · '내일까지' · '1월 8일까지' ('' = 기한 없음)
def due_text(due:str, today:date)->str:
    if due == "":
        return ""
    day = date.fromisoformat(due)
    near = {0: "오늘까지", 1: "내일까지"}.get((day - today).days)
    return near or (f'{day.month}월 {day.day}일까지' if day > today else f'{day.month}월 {day.day}일 기한 지남')


#----------------------------------------------------------------------
# 채팅 중이라는 표시 => 채팅이 먼저 모델을 쓰게 살피기가 잠깐 기다림 (웹이 켜고 끔)
#----------------------------------------------------------------------
def chat_mark_path(store:CareStore)->str:
    return os.path.join(os.path.dirname(store.path), "locks", "chat-busy")


def mark_chat_busy(store:CareStore, is_busy:bool):
    path = chat_mark_path(store)
    with contextlib.suppress(OSError):
        if is_busy:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            with open(path, "w"):
                pass
        elif os.path.exists(path):
            os.unlink(path)


def wait_for_chat(store:CareStore, sleep=time.sleep):
    path = chat_mark_path(store)
    for _ in range(CHAT_WAIT_SEC // 5):
        try:
            is_fresh = time.time() - os.stat(path).st_mtime < CHAT_STALE_SEC
        except OSError:
            return
        if not is_fresh:
            return
        sleep(5)


# 이때부터 온 메일만 봄 (처음 켤 때 · 연결할 때) => 그 전에 온 메일은 알리지 않음 (US1 4번)
# -option : boxes = 메일함 이름들 (default=모두) => 하나만 새로 연결할 때 다른 메일함이 보던 자리는 그대로 둠
def start_watching(store:CareStore, now:datetime, boxes:list[str] | None=None):
    for box in boxes if boxes is not None else list(BOX_LABELS):
        store.forget_source(box)
        store.set_memo(f'{box}.started', now.isoformat())


#######################################################################################################
# 살피기 한 번
#######################################################################################################
class _Tick:

    # -in : sources = {메일함 이름: 메일함}
    def __init__(self, store:CareStore, settings:dict, sources:dict, judge, now:datetime, alert, work=None, wait=None):        # wait = 채팅이 끝나기를 기다리는 함수 · [bong][2027-01-02] work = WorkWatch (DA-052)
        self.store = store
        self.work = work
        self.wait = wait
        self.care, self.mail = settings["care"], settings["mail"]
        self.sources, self.judge, self.now, self.alert = sources, judge, now, alert
        self.quiet = parse_quiet(self.care["quiet"])
        self.report = TickReport(has_mail=self.mail["enabled"])

    def run(self)->TickReport:
        # 1) 정리 · 미룬 것 깨우기
        self.store.purge(now=self.now, keep_days=self.care["keep_days"])
        fresh = self.store.wake_later(self.now)
        # [bong][2027-01-02] 사용자가 정한 시각의 것 먼저 => 채팅 · 메일 읽기를 기다리느라 늦지 않게 (DA-052 US7)
        promised = sorted([card for card in fresh if card["promised"] != ""], key=lambda card: card["promised"])
        fresh = [card for card in fresh if card["promised"] == ""]
        self._tell_promised(promised)
        if self.wait is not None:
            self.wait()
        # 2) 메일
        if self.mail["enabled"]:
            # [bong][2027-01-02] 메일함마다 따로 => 한쪽이 막혀도 다른 쪽은 봄 (US4)
            for box, source in self.sources.items():
                if self.store.memo(f'{box}.login_lost', False):
                    self._note(box=box, status="login")
                    continue
                try:
                    self._line_up(box=box, source=source)
                    fresh += self._look_at_mails(box=box, source=source)
                except MailAuthError as e:
                    fresh.append(self._lost_login(box=box, message=e.message))
                except PortError as e:
                    self._note(box=box, status="mail_api" if e.service == "mail_api" else "mail_down")
        # [bong][2027-01-02] 안 끝난 일 (DA-052) => 바로 띄우지 않고 모음에만
        if self.work is not None:
            self.report.works = self.work.look(now=self.now)
            self.report.repeats = self.work.repeats_made
            fresh += self.work.remind(now=self.now)     # [bong][2027-01-02] 알려 달라고 한 일의 제날 => 바로 (US3)
            week_cards = self.work.gather_week(now=self.now)        # [bong][2027-01-02] 금요일 오후의 한 주 모음 => 바로 (US5)
            self.report.weeks = len(week_cards)
            fresh += week_cards
        # 3) 알리기
        self._tell(fresh)
        self._make_digest()
        return self.report

    # 못 본 까닭 적기 => 메일함이 둘이면 어느 쪽인지도
    def _note(self, box:str, status:str):
        self.report.status = status
        self.report.where = BOX_LABELS[box] if len(self.sources) > 1 and status != "model_down" else ""

    #------------------------------------------------------------------
    # 새 메일을 줄 세우기 => 줄은 파일에 남으므로 도중에 꺼져도 잃지 않음
    #------------------------------------------------------------------
    def _line_up(self, box:str, source):
        started_text = self.store.memo(f'{box}.started')
        if started_text is None:
            started_text = self.now.isoformat()
            self.store.set_memo(f'{box}.started', started_text)
        self.started = datetime.fromisoformat(started_text)
        last_text = self.store.memo(f'{box}.checked')
        since = self.started if last_text is None else max(self.started, datetime.fromisoformat(last_text) - OVERLAP)
        refs = [ref for ref in source.new_refs(since=since, always_from=self._always_people()) if not self.store.has_seen(box, f'r:{ref}')]
        self.store.add_queue(box, refs)
        self.store.add_seen(box, [f'r:{ref}' for ref in refs], now=self.now)
        self.store.set_memo(f'{box}.checked', self.now.isoformat())

    # 늘 알릴 사람들의 주소 => 광고함으로 갈린 메일까지 찾으려고 메일함에 알려 줌
    def _always_people(self)->list[str]:
        return [mute["value"] for mute in self.store.mutes() if mute["source"] == SOURCE and mute["kind"] == "always"]

    # 줄에 선 메일을 차례로 -out: 새로 알릴 카드들
    def _look_at_mails(self, box:str, source)->list[dict]:
        cards:dict = {}                                 # 카드 번호 → 카드 (한 대화에 둘이 와도 한 번만)
        my_address = source.address()
        for ref, tries in self.store.queue(box)[:self.mail["max_per_tick"]]:
            try:
                card = self._look_at_one(ref=ref, source=source, my_address=my_address)
            except MailAuthError:
                raise
            except PortError as e:
                self._note(box=box, status={"llm": "model_down", "mail_api": "mail_api"}.get(e.service, "mail_down"))
                break
            except (ValueError, KeyError, TypeError, LookupError):       # 이 메일만 이상함 => 몇 번 해 보고 넘어감
                self.store.add_try(box, ref)
                if tries + 1 >= MAX_TRIES:
                    self.store.drop_queue(box, ref)
                continue
            self.store.drop_queue(box, ref)
            if card is not None:
                cards[card["id"]] = card
        self.report.cards += len(cards)
        self.report.left += len(self.store.queue(box))
        self.report.model_calls = self.judge.calls
        return list(cards.values())

    def _look_at_one(self, ref:str, source, my_address:str)->dict | None:
        mail = source.read(ref)
        if mail is None or mail.received < self.started:         # 지워졌거나 켜기 전에 온 것
            return None
        # 1) 이미 본 메일 (두 메일함에 같이 온 것)
        mark = "m:" + hashlib.sha256(mail.message_id.encode()).hexdigest()[:24]
        if self.store.has_seen(SOURCE, mark):
            return None
        self.report.looked += 1
        # 2) 규칙으로 거르기 (모델에 보내지 않음)
        is_always = self.store.is_muted(SOURCE, "always", mail.sender_address)
        is_skipped = (skip_reason(mail=mail, my_address=my_address, is_always=is_always) != "" or self.store.is_muted(SOURCE, "person", mail.sender_address)
                      or source.is_answered(thread=mail.thread, since=mail.received))
        if is_skipped:
            self.report.filtered += 1
            self.store.add_seen(SOURCE, [mark], now=self.now)
            return None
        # 3) 모델에 묻기 (서버가 답하지 않으면 여기서 예외 => 본 것으로 치지 않음)
        verdict = self.judge.ask(mail)
        self.store.add_seen(SOURCE, [mark], now=self.now)
        level = {"답필요": "reply", "참고": "info"}.get(verdict.kind, "")
        if is_always and not verdict.has_order:         # AI 에게 시키는 글이면 늘 알릴 사람이어도 바로 띄우지 않음 (주소는 꾸밀 수 있음)
            verdict.reason = " · ".join(part for part in ["늘 알림으로 정한 사람", verdict.reason] if part != "")
            card_id, _ = self.store.put_card(_draft_of(mail=mail, verdict=verdict, level=level or "info", tags=[ALWAYS_TAG]), now=self.now)
            return self.store.card(card_id)
        if level == "":
            self.report.quiet += 1
            return None
        if self.store.is_muted(SOURCE, "kind", level):
            self.report.filtered += 1
            return None
        card_id, _ = self.store.put_card(_draft_of(mail=mail, verdict=verdict, level=level), now=self.now)
        return self.store.card(card_id)

    # 로그인이 풀림 => 카드 하나만 만들고 다시 연결할 때까지 쉼
    def _lost_login(self, box:str, message:str)->dict:
        self._note(box=box, status="login")
        self.store.set_memo(f'{box}.login_lost', True)
        card_id, _ = self.store.put_card(CardDraft(source=SOURCE, key=LOGIN_KEYS[box], title=LOGIN_TITLES[box], level="notice", sender="deepagent", summary=message,
                                                   reason="연결이 풀려 새 메일을 볼 수 없음", actions=["connect"]), now=self.now)
        return self.store.card(card_id)

    #==================================================================
    # 알리기
    #==================================================================
    #------------------------------------------------------------------
    # [bong][2027-01-02] 사용자가 정한 시각이 된 것 => 밤 시간 · 하루 상한을 보지 않고, 상한에 세지도 않음 (DA-052 US7 3 · 4번)
    #------------------------------------------------------------------
    def _tell_promised(self, cards:list[dict]):
        for card in cards:
            text = told_text(card=card, now=self.now, every_min=self.care["every_min"])
            if card["source"] == REMIND_SOURCE:
                self.store.set_reason(card_id=card["id"], reason=text)
            self.store.set_place([card["id"]], "now")
            if len(cards) <= DIGEST_MANY:
                title = card["title"] if self.care["show_title"] else "알려 달라고 하신 일이 있습니다"
                self._alert(title=title, text=text, cards=[card], is_counted=False)
        if len(cards) > DIGEST_MANY:                    # PC 가 꺼진 동안 쌓인 것 => 한 장으로
            self._alert(title=f'알려 달라고 하신 일 {len(cards)}건', text="deepagent [알림] 에서 보세요", cards=cards, is_counted=False)      # [bong][2027-01-02] 탭 이름을 [알림] 으로
        self.report.reminds = len(cards)

    def _tell(self, cards:list[dict]):
        now_cards:list = []
        alerts_today = self.store.alerts_on(f'{self.now:%Y-%m-%d}')
        for card in cards:
            level = "reply" if ALWAYS_TAG in card["tags"] else card["level"]           # 늘 알릴 사람 => 참고 소식도 바로. 밤 · 상한은 그대로
            place = choose_place(level=level, now=self.now, quiet=self.quiet, alerts_today=alerts_today + len(now_cards), daily_alerts=self.care["daily_alerts"])
            self.store.set_place([card["id"]], place)
            if place == "now":
                now_cards.append(card)
        if len(now_cards) > DIGEST_MANY:                # 자던 동안 쌓인 것 => 한 장으로
            self._alert(title=f'새로 챙길 것 {len(now_cards)}건', text="deepagent [알림] 에서 보세요", cards=now_cards)      # [bong][2027-01-02] 탭 이름을 [알림] 으로
            return
        for card in now_cards:
            title, text = "새로 챙길 것 1건", "deepagent [알림] 에서 보세요"      # [bong][2027-01-02] 탭 이름을 [알림] 으로
            if self.care["show_title"]:
                title = card["title"]
                text = " · ".join(part for part in [card["sender"], due_text(due=card["due"], today=self.now.date())] if part != "")
            self._alert(title=title, text=text, cards=[card])

    def _alert(self, title:str, text:str, cards:list[dict], is_counted:bool=True):
        if self.alert(title=f'[연습] {title}' if self.mail["source"] == "practice" else title, text=text):
            self.report.alerts += 1
        self.store.add_alert([card["id"] for card in cards], now=self.now, is_counted=is_counted)     # 못 띄웠어도 셈 => 탭에는 보였으므로

    #------------------------------------------------------------------
    # 모음 (US2 4번) => 하루 한 번, 기다리던 카드를 한 장으로
    #------------------------------------------------------------------
    def _make_digest(self):
        digest_at = parse_clock(self.care["digest_at"])
        last_day = self.store.memo("digest_day")
        today = f'{self.now:%Y-%m-%d}'
        if last_day is None:                            # 켠 첫날 => 이미 지난 모음 시각은 오늘 치로 치지 않음
            last_day = today if self.now.time() >= digest_at else ""
            self.store.set_memo("digest_day", last_day)
        if not is_digest_time(now=self.now, digest_at=digest_at, quiet=self.quiet, last_day=last_day):
            return
        self.store.set_memo("digest_day", today)
        opened = [card for card in self.store.cards() if card["state"] != "later"]
        # 지난 모음의 참고 카드는 닫음 (쌓이기만 하지 않게). 답할 것은 사람이 닫을 때까지 둠
        for card in opened:
            if card["place"] == "morning" and card["level"] == "info":
                self.store.set_state(card_id=card["id"], state="done")
        # [bong][2027-01-02] 오늘 나온 조사 보고는 나올 때 이미 알렸으므로 건수만 더하고, 지난 날의 것은 닫음 (DA-051 T038)
        reports = 0
        for card in opened:
            if card["source"] != RESEARCH_SOURCE or card["level"] != "info":
                continue
            if card["updated"][:10] < today:
                self.store.set_state(card_id=card["id"], state="done")
            elif card["state"] == "new":
                reports += 1
        waiting = [card for card in opened if card["place"] == "digest" and not self._is_done_by_me(card)]
        if len(waiting) == 0:
            return
        waiting = sort_digest(waiting, today=self.now.date())
        self.store.set_place([card["id"] for card in waiting], "morning")
        works = sum(card["source"] == WORK_SOURCE for card in waiting)          # [bong][2027-01-02] 메일과 따로 셈 (DA-052)
        replies = sum(card["level"] != "info" and card["source"] != WORK_SOURCE for card in waiting)
        text = "deepagent [알림] 에서 한 번에 보세요"      # [bong][2027-01-02] 탭 이름을 [알림] 으로
        if self.report.status != "ok":                  # 못 본 것이 있으면 그렇다고 말함 => 메일이 없는 것으로 알지 않게 (FR-032)
            text = "새 메일은 아직 못 봤습니다 · " + text
        parts = [f'답할 것 {replies}건 · 참고 {len(waiting) - replies - works}건'] if len(waiting) > works else []
        if works > 0:
            parts.append(f'하던 일 {works}건')
        if reports > 0:
            parts.append(f'조사 보고 {reports}건')
        self._alert(title=f'모음: {" · ".join(parts)}', text=text, cards=waiting, is_counted=False)

    # 밤사이 이미 답한 대화 => 모음에서 빼고 닫음 (메일함이 답하지 않으면 그냥 보임)
    def _is_done_by_me(self, card:dict)->bool:
        source = self.sources.get(box_of(card["key"]))
        if card["level"] != "reply" or source is None or card["source"] != SOURCE:
            return False
        try:
            is_done = source.is_answered(thread=card["key"], since=datetime.fromisoformat(card["created"]))
        except PortError:
            return False
        if is_done:
            self.store.set_state(card_id=card["id"], state="done")
        return is_done


# 메일 + 판단 → 카드에 적을 것 (본문은 넣지 않음)
def _draft_of(mail:Mail, verdict:Verdict, level:str, tags:list | None=None)->CardDraft:
    return CardDraft(source=SOURCE, key=mail.thread, ref=mail.ref, title=mail.title[:200], sender=mail.sender[:100], sender_key=mail.sender_address, summary=verdict.summary,
                     reason=verdict.reason, due=verdict.due, level=level, link=mail.link, tags=(["회사 메일"] if mail.is_company else []) + (tags or []),
                     actions=(["open"] if mail.link != "" else []) + ["draft"])


#----------------------------------------------------------------------
# 살피기 한 번 돌리기
# -in : config = 설정
# -option : is_scheduled = OS 스케줄러가 불렀음 (채팅 중이면 기다림), is_dry = 아무것도 남기지 않고 무엇을 알릴지만
# -option : alert · source(메일함 하나 또는 {이름: 메일함}) · judge · now · same(SameWork, DA-052) = 시험에서 바꿔 넣음, recorder = 실행 기록
# -out: TickReport (is_dry 면 카드 목록도 : (TickReport, [카드]))
#----------------------------------------------------------------------
def run_tick(config:dict, is_scheduled:bool=False, is_dry:bool=False, alert=show_alert, source=None, judge=None, now:datetime | None=None, recorder=None, same=None):
    if not care_settings(config)["care"]["enabled"]:
        return (TickReport(status="off"), []) if is_dry else TickReport(status="off")
    store = care_store(config)
    if is_dry:
        return _dry_tick(config=config, store=store, source=source, judge=judge, now=now, same=same)
    if is_scheduled and not store.memo("on", False):
        return TickReport(status="off")
    if judge is None:
        judge = make_judge(config)                      # 밖에 있는 모델이면 여기서 ConfigError
    lock = _try_lock(os.path.join(os.path.dirname(store.path), "locks", f'{os.path.basename(store.path)}.lock'))
    if lock is None:
        return TickReport(status="running")
    try:
        report = _run_once(config=config, store=store, source=source, judge=judge, now=now, alert=alert, work=WorkWatch.open(config=config, cards=store, is_forced=not is_scheduled, same=same),
                           wait=(lambda: wait_for_chat(store)) if is_scheduled else None)       # [bong][2027-01-02] 미리 알림을 먼저 알린 뒤에 기다림
        store.set_memo("last_tick", {**asdict(report), "at": (now or care_now(config, store)).isoformat(timespec="seconds")})
    finally:
        _unlock(lock)
    if recorder is not None:
        recorder.write_care(event="tick", report=asdict(report), is_practice=is_practice(config))
    return report


def _run_once(config:dict, store:CareStore, source, judge, now:datetime | None, alert, work=None, wait=None)->TickReport:
    started = time.monotonic()
    settings = effective_settings(config=config, store=store)
    sources:dict = {}
    if source is not None:
        sources = source if isinstance(source, dict) else {MAIL_BOX: source}
    elif settings["mail"]["enabled"]:
        sources = make_sources(config=config, settings=settings, store=store)
    tick = _Tick(store=store, settings=settings, sources=sources, judge=judge, now=now or care_now(config, store), alert=alert, work=work, wait=wait)
    try:
        report = tick.run()
    finally:
        for opened in sources.values():
            close_source(opened)
    report.elapsed_sec = round(time.monotonic() - started, 1)
    return report


# 미리 보기 => 챙김 파일의 사본으로 돌리고 사본은 지움
def _dry_tick(config:dict, store:CareStore, source, judge, now:datetime | None, same=None)->tuple[TickReport, list[dict]]:
    store.memo("on")                                    # 파일이 없으면 만들어 둠
    folder = tempfile.mkdtemp(prefix="deepagent-care-")
    try:
        copied = CareStore(os.path.join(folder, "care.sqlite"))
        shutil.copyfile(store.path, copied.path)
        os.chmod(copied.path, 0o600)
        moment = now or care_now(config, store)
        for box in BOX_LABELS:
            if copied.memo(f'{box}.started') is None:
                copied.set_memo(f'{box}.started', (moment - DRY_LOOK).isoformat())
        before = {card["id"]: card["updated"] for card in copied.cards()}
        report = _run_once(config=config, store=copied, source=source, judge=judge or make_judge(config), now=moment, alert=lambda title, text: True,
                           work=WorkWatch.open(config=config, cards=copied, is_forced=True, same=same, copy_folder=folder))      # [bong][2027-01-02] 장부도 사본으로 (DA-052)
        return report, [card for card in copied.cards() if before.get(card["id"]) != card["updated"]]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
