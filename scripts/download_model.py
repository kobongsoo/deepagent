#----------------------------------------------------------------------
# 허깅페이스 모델을 여러 연결로 나누어 받기 (DA-045 T001)
# - 왜 : 이 회선에서는 한 연결이 초당 0.66MB 라 16GB 에 약 7시간. 16개로 나누면 초당 약 4.3MB (2027-01-01 잼)
#        hf download 는 67MB 에서 멈춰 쓰지 못함
# - 조각마다 파일로 남겨 끊기면 이어서 받고, 다 받으면 허깅페이스가 알려 주는 sha256 과 견줌
# - 설치 : pip install requests
# - 실행 : python download_model.py <저장소> <판> <받을 폴더> [--skip 파일이름 …]
#----------------------------------------------------------------------
import argparse
import hashlib
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests                     # pip install requests

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
HOST = "https://huggingface.co"
PART_BYTES = 64 * 1024 * 1024       # 조각 하나의 크기 (작을수록 끊겼을 때 덜 잃음)
CONNECTIONS = 16                    # 32개로 늘려도 빨라지지 않았음
MAX_TRIES = 8                       # 조각 하나를 다시 받아 볼 횟수
REPORT_SEC = 60                     # 진행을 적는 간격


#----------------------------------------------------------------------
# 조각 하나 받기 => 다 받은 것만 제 이름을 갖게 해서, 있으면 건너뜀
# -in : url = 'https://…/a.safetensors', start = 0, end = 67108863 (끝 자리 포함), part_path = '/…/a.safetensors.parts/00000'
# -out: size:int = 받은 크기 (이미 있으면 0)
#----------------------------------------------------------------------
def fetch_part(url:str, start:int, end:int, part_path:str)->int:
    size = end - start + 1
    if os.path.isfile(part_path) and os.path.getsize(part_path) == size:
        return 0
    last_error = ""
    for try_count in range(MAX_TRIES):
        try:
            response = requests.get(url, headers={"Range": f'bytes={start}-{end}'}, timeout=(15, 60))
            response.raise_for_status()
            is_whole_part = response.status_code == 206 and len(response.content) == size
            if is_whole_part:
                with open(part_path + ".tmp", "wb") as file:
                    file.write(response.content)
                os.replace(part_path + ".tmp", part_path)
                return size
            last_error = f'status {response.status_code}, {len(response.content)} bytes'
        except requests.RequestException as e:
            last_error = f'{type(e).__name__}'
        time.sleep(min(30, 2 ** try_count))         # 1, 2, 4 … 초 쉬고 다시
    raise RuntimeError(f'조각을 받지 못함:{os.path.basename(part_path)} ({last_error})')


#----------------------------------------------------------------------
# 조각들을 합치고 지문 확인
# -in : sha256 = '9f29f9…' ('' 이면 크기만 봄)
#----------------------------------------------------------------------
def join_parts(part_paths:list, target:str, size:int, sha256:str):
    digest = hashlib.sha256()
    with open(target + ".joining", "wb") as joined:
        for part_path in part_paths:
            with open(part_path, "rb") as part:
                data = part.read()
            digest.update(data)
            joined.write(data)
    is_same_size = os.path.getsize(target + ".joining") == size
    is_same_hash = sha256 == "" or digest.hexdigest() == sha256
    if not (is_same_size and is_same_hash):
        raise RuntimeError(f'받은 파일이 원본과 다름:{target}')
    os.replace(target + ".joining", target)
    for part_path in part_paths:
        os.remove(part_path)
    os.rmdir(os.path.dirname(part_paths[0]))


def main()->int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo"); parser.add_argument("revision"); parser.add_argument("folder")
    parser.add_argument("--skip", nargs="*", default=[])
    args = parser.parse_args()

    # 1) 파일 목록 => 크기와 지문이 함께 옴
    response = requests.get(f'{HOST}/api/models/{args.repo}/revision/{args.revision}', params={"blobs": "true"}, timeout=30)
    response.raise_for_status()
    files:list = []
    for item in response.json()["siblings"]:
        name = item["rfilename"]
        is_safe_name = not name.startswith("/") and ".." not in name.split("/")      # 받을 폴더 밖으로 나가지 않게
        if is_safe_name and name not in args.skip and not name.endswith(".jpg"):
            files.append(item)

    # 2) 받을 조각 만들기 (이미 완성된 파일은 뺌)
    jobs:list = []                  # [(url, start, end, part_path)]
    waiting:list = []               # [(조각 경로들, 완성 경로, 크기, 지문)]
    for item in files:
        target = os.path.join(args.folder, item["rfilename"])
        size = item["size"]
        if os.path.isfile(target) and os.path.getsize(target) == size:
            continue
        parts_dir = target + ".parts"
        os.makedirs(parts_dir, exist_ok=True)
        url = f'{HOST}/{args.repo}/resolve/{args.revision}/{item["rfilename"]}'
        part_paths:list = []
        for number, start in enumerate(range(0, size, PART_BYTES)):
            part_path = os.path.join(parts_dir, f'{number:05d}')
            part_paths.append(part_path)
            jobs.append((url, start, min(start + PART_BYTES, size) - 1, part_path))
        waiting.append((part_paths, target, size, item.get("lfs", {}).get("sha256", "")))
    total = sum(end - start + 1 for _, start, end, _ in jobs)
    print(f'*받을 것:{len(waiting)}개 파일 · {total / 1e9:.1f}GB', flush=True)

    # 3) 나누어 받기
    start_time = time.time()
    last_report = start_time
    got, already = 0, 0
    with ThreadPoolExecutor(max_workers=CONNECTIONS) as pool:
        future_sizes = {pool.submit(fetch_part, *job): job[2] - job[1] + 1 for job in jobs}
        for future in as_completed(future_sizes):
            size = future.result()
            got += size
            if size == 0:
                already += future_sizes[future]
            if time.time() - last_report >= REPORT_SEC:
                last_report = time.time()
                speed = got / (last_report - start_time)
                left_min = (total - already - got) / max(speed, 1) / 60
                print(f'*받는 중:{(already + got) / 1e9:.2f} / {total / 1e9:.1f}GB · 초당 {speed / 1e6:.1f}MB · 남은 시간 약 {left_min:.0f}분', flush=True)

    # 4) 합치고 확인
    for part_paths, target, size, sha256 in waiting:
        join_parts(part_paths=part_paths, target=target, size=size, sha256=sha256)
        print(f'*확인함:{os.path.relpath(target, args.folder)}', flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
