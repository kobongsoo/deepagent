#----------------------------------------------------------------------
# 문항 세트를 정해 둔 폴더에 보관하기 (DA-042 v2, FR-010~012)
# - 보관 폴더는 저장소 밖이어야 한다 (문서가 git 에 섞이지 않게)
# - 세트마다 keep.json : 누구 문서인지(코드) · 사용 동의 날짜 · 담당자 · 보관 기한. 동의 날짜가 없으면 보관하지 않음
# - 지우기는 사람이 한다. 여기서는 기한이 지났다고 알리기만 함
#----------------------------------------------------------------------
import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from da_core import ConfigError

__all__ = ["KEEP_FILE", "KeepNote", "check_keep", "keep_set", "list_kept", "is_inside"]

KEEP_FILE = "keep.json"
CUSTOMER_CODE = re.compile(r"[0-9A-Za-z가-힣_-]{1,40}")          # 폴더 이름으로 쓰므로 '/' · '..' 는 안 됨


@dataclass
class KeepNote:
    customer:str
    consent_date:str
    owner:str
    keep_until:str
    set:str = ""
    docs_fingerprint:str = ""
    questions:int = 0
    model:str = ""
    made_at:str = ""


# path 가 folder 이거나 그 아래인지 (바로가기를 풀고 봄)
def is_inside(path:str, folder:str)->bool:
    real_path, real_folder = os.path.realpath(path), os.path.realpath(folder)
    try:
        return os.path.commonpath([os.path.normcase(real_path), os.path.normcase(real_folder)]) == os.path.normcase(real_folder)
    except ValueError:                                              # 윈도우에서 드라이브가 다름
        return False


#----------------------------------------------------------------------
# 보관해도 되는지 — 문항을 만들기 전에 봄 (다 만들고 나서 거부하지 않게)
# -in : keep_dir = 보관 폴더, repo = 저장소 폴더, consent = '2026-12-31', keep_days = 365
# -out: KeepNote (안 되면 ConfigError)
#----------------------------------------------------------------------
def check_keep(keep_dir:str, repo:str, customer:str, consent:str, owner:str, keep_days:int, today:date)->KeepNote:
    if is_inside(path=keep_dir, folder=repo):
        raise ConfigError(f'보관 폴더가 저장소 안입니다: {keep_dir} — [eval.gen].keep_dir 를 저장소 밖으로 바꾸세요')
    if CUSTOMER_CODE.fullmatch(customer) is None:
        raise ConfigError("--customer 에 보관할 이름(글자 · 숫자 · _ · - 40자까지)을 적어 주세요")
    if consent == "":
        raise ConfigError("--consent 에 문서 사용 동의를 받은 날짜를 적어 주세요 (예: 2026-12-31). 동의 없이는 보관하지 않습니다")
    try:
        consent_date = date.fromisoformat(consent)
    except ValueError:
        raise ConfigError(f'--consent 는 2026-12-31 모양이어야 합니다 (지금 값: {consent})') from None
    if consent_date > today:
        raise ConfigError(f'--consent 가 오늘보다 뒤입니다: {consent}')
    return KeepNote(customer=customer, consent_date=consent, owner=owner, keep_until=(today + timedelta(days=keep_days)).isoformat())


#----------------------------------------------------------------------
# 세트를 보관 폴더에 복사하고 keep.json 쓰기
# -in : out_dir = 만든 세트, note = check_keep 결과, docs = [(이름, 지문)]
# -out: 보관한 폴더
#----------------------------------------------------------------------
def keep_set(out_dir:str, keep_dir:str, note:KeepNote, docs:list[tuple[str, str]], questions:int, model:str, made_at:str, seed:int)->str:
    base_name = f'{made_at[:10]}-s{seed}'
    folder = os.path.join(keep_dir, note.customer, base_name)
    number = 2
    while os.path.exists(folder):                                   # 같은 날 또 만들었으면 덮지 않고 번호를 붙임
        folder = os.path.join(keep_dir, note.customer, f'{base_name}-{number}')
        number += 1
    shutil.copytree(out_dir, folder)
    joined = "\n".join(f'{name}:{sha}' for name, sha in sorted(docs))
    note.set, note.questions, note.model, note.made_at = os.path.basename(folder), questions, model, made_at
    note.docs_fingerprint = "sha256:" + hashlib.sha256(joined.encode()).hexdigest()[:16]
    with open(os.path.join(folder, KEEP_FILE), "w", encoding="utf-8") as f:
        json.dump(asdict(note), f, ensure_ascii=False, indent=1)
    return folder


#----------------------------------------------------------------------
# 보관한 세트들 -out: [{'folder', 'expired': bool, 'error': '', **keep.json}] (keep.json 이 없거나 깨졌으면 error)
#----------------------------------------------------------------------
def list_kept(keep_dir:str, today:date)->list[dict]:
    rows:list = []
    if not os.path.isdir(keep_dir):
        return rows
    for customer in sorted(os.listdir(keep_dir)):
        customer_dir = os.path.join(keep_dir, customer)
        if not os.path.isdir(customer_dir):
            continue
        for name in sorted(os.listdir(customer_dir)):
            folder = os.path.join(customer_dir, name)
            if not os.path.isdir(folder):
                continue
            try:
                with open(os.path.join(folder, KEEP_FILE), encoding="utf-8") as f:
                    note = json.load(f)
                is_expired = date.fromisoformat(note["keep_until"]) < today
                rows.append({**note, "folder": folder, "expired": is_expired, "error": ""})
            except (OSError, ValueError, KeyError, TypeError) as e:
                rows.append({"folder": folder, "expired": False, "error": f'{KEEP_FILE} 을 읽지 못함 ({type(e).__name__})'})
    return rows
