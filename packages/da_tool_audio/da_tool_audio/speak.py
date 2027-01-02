#----------------------------------------------------------------------
# 대본 조각마다 소리 만들기 (DA-049) — mlx-audio 를 깐 환경에서 도는 작은 프로그램
# - deepagent 는 이 파일을 import 하지 않고 프로그램으로 띄운다 => 끝나면 운영체제가 메모리를 모두 돌려받음
# - 실행 : echo '{"model_path": …, "voice": "sohee", "pieces": {"0": "안녕하세요."}, "folder": "/임시"}' | ~/mlx/.venv/bin/python speak.py
# - 조각 하나가 끝날 때마다 {"piece": 번호} 한 줄, 마지막 줄에 결과
# - 출처 : https://github.com/Blaizzy/mlx-audio (0.6.7 에서 확인)
#----------------------------------------------------------------------
import json
import os
import sys
import time
import wave

# 모델 파일이 모자라도 인터넷에 가지 않게 => mlx_audio 를 불러오기 전에 정해야 함 (FR-008)
os.environ["HF_HUB_OFFLINE"] = "1"

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CHARS_PER_SEC = 6.3                 # 1초에 읽는 글자 수 (script.py 와 같음)
TOKENS_PER_SEC = 12.5               # 이 모델이 소리 1초에 내놓는 토큰 수
MAX_TRIES = 3                       # 소리 길이가 이상하면 다시 만드는 횟수 (처음 것 포함)
TARGET_LEVEL = 0.08                 # 조각마다 맞출 소리 크기 (말하는 부분의 RMS)
SPEECH_LEVEL = 0.01                 # 이보다 작으면 쉬는 곳
BYTES_PER_GB = 1000 ** 3


# 소리 길이가 글에 비해 너무 길거나 짧은지 => 모델이 말을 되풀이하거나 중간에 그친 것
def is_odd_length(seconds:float, text:str)->bool:
    expected = len(text) / CHARS_PER_SEC
    return seconds > expected * 1.9 + 3 or seconds < expected * 0.45


# 조각마다 크기가 들쭉날쭉하지 않게 맞춤 -out: -1 ~ 1 사이의 소리
def level(sound, np):
    spoken = sound[np.abs(sound) > SPEECH_LEVEL]
    if len(spoken) == 0:
        return sound
    gain = TARGET_LEVEL / float(np.sqrt(np.mean(spoken ** 2)))
    gain = min(max(gain, 0.5), 2.0)                 # 지나치게 키우거나 줄이지 않음
    peak = float(np.max(np.abs(sound)))
    return sound * min(gain, 0.95 / peak)


#----------------------------------------------------------------------
# 조각들 만들기
# -in : request = {"model_path", "voice", "pieces": {"번호": 읽는 말}, "folder"} -option : "seed"
# -out: result:dict = {"ok": True, "load_sec", "made_sec", "peak_memory_gb", "odd": [이상한 채로 남은 조각 번호]}
#----------------------------------------------------------------------
def speak(request:dict)->dict:
    import mlx.core as mx
    import numpy as np
    from mlx_audio.tts.utils import load_model

    # 1) 모델 올리기
    start_time = time.time()
    model = load_model(request["model_path"])
    load_sec = time.time() - start_time
    mx.random.seed(int(request.get("seed", 0)))

    # 2) 조각마다 만들기 => 길이가 이상하면 다시
    start_time = time.time()
    odd:list = []
    for number, text in request["pieces"].items():
        max_tokens = int((len(text) / CHARS_PER_SEC * 2.2 + 5) * TOKENS_PER_SEC)       # 끝없이 이어지지 않게
        best, best_gap = None, None
        for _ in range(MAX_TRIES):
            parts:list = []
            for made in model.generate(text=text, voice=request["voice"], lang_code="korean", max_tokens=max_tokens):
                parts.append(np.array(made.audio, dtype=np.float32).reshape(-1))
                rate = int(made.sample_rate)
            sound = np.concatenate(parts)
            seconds = len(sound) / rate
            gap = abs(seconds - len(text) / CHARS_PER_SEC)
            if best is None or gap < best_gap:
                best, best_gap = sound, gap
            if not is_odd_length(seconds=seconds, text=text):
                break
        else:
            odd.append(int(number))
        # 3) 16비트 wav 로 저장
        data = (level(sound=best, np=np) * 32767).astype("<i2").tobytes()
        with wave.open(os.path.join(request["folder"], f'piece_{int(number):04d}.wav'), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(data)
        mx.clear_cache()                            # 조각마다 쓰고 남은 메모리를 돌려줌
        print(json.dumps({"piece": int(number)}), flush=True)
    return {"ok": True, "load_sec": round(load_sec, 2), "made_sec": round(time.time() - start_time, 2),
            "peak_memory_gb": round(mx.get_peak_memory() / BYTES_PER_GB, 2), "odd": odd}


#----------------------------------------------------------------------
# 시작 => 결과는 표준 출력의 마지막 줄에 JSON 한 줄로
#----------------------------------------------------------------------
def main()->int:
    try:
        request = json.loads(sys.stdin.read())
        result = speak(request=request)
    except Exception as e:                          # 까닭을 부른 쪽에 알리고 끝냄
        result = {"ok": False, "reason": f'{type(e).__name__}: {e}'[:500]}
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
