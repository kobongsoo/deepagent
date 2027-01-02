#----------------------------------------------------------------------
# 그림 한 장 그리기 (DA-045) — mflux 전용 환경에서 도는 작은 프로그램
# - deepagent 는 이 파일을 import 하지 않고 프로그램으로 띄운다 => 끝나면 운영체제가 메모리를 모두 돌려받음
# - 설치 : bash scripts/setup_image_model.sh
# - 실행 : echo '{"model_path": …, "prompt": …, …}' | ~/mlx/.venv-mflux/bin/python draw.py
# - 부탁을 표준 입력으로 받는 까닭 : 명령 인자로 받으면 설명 글이 프로세스 목록에 보임
# - 출처 : https://github.com/mflux-community/mflux (0.25.0 에서 확인)
#----------------------------------------------------------------------
import json
import os
import sys
import time

# 모델 파일이 모자라도 인터넷에 가지 않게 => mflux 를 불러오기 전에 정해야 함 (FR-008)
os.environ["HF_HUB_OFFLINE"] = "1"

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
GUIDANCE = 1.0                      # 이 모델은 1.0 으로 쓰게 만들어짐 (모델 카드)
BYTES_PER_GB = 1000 ** 3


#----------------------------------------------------------------------
# 그림 한 장 그려 PNG 로 저장
# -in : request = {"model_path": "/…/flux2-klein-4b-4bit", "prompt": "Flat illustration …", "width": 1024, "height": 1024,
#                  "steps": 4, "seed": 48213, "out": "/임시폴더/a.png"}
# -out: result:dict = {"ok": True, "load_sec": …, "draw_sec": …, "peak_memory_gb": …, "bits": 4}
#----------------------------------------------------------------------
def draw(request:dict)->dict:
    import mlx.core as mx
    from mflux.models.common.config.model_config import ModelConfig
    from mflux.models.flux2.variants.txt2img.flux2_klein import Flux2Klein

    # 1) 모델 올리기 => 이미 4비트로 저장한 폴더라 quantize 를 따로 주지 않음 (저장된 비트를 읽음)
    start_time = time.time()
    model = Flux2Klein(model_config=ModelConfig.flux2_klein_4b(), model_path=request["model_path"])
    mx.eval(model.parameters())                     # 실제로 메모리에 올라온 뒤까지 잼
    load_sec = time.time() - start_time

    # 2) 그리기
    start_time = time.time()
    generated = model.generate_image(seed=request["seed"], prompt=request["prompt"], num_inference_steps=request["steps"],
                                     width=request["width"], height=request["height"], guidance=GUIDANCE)
    draw_sec = time.time() - start_time

    # 3) 저장 => mflux 의 save 는 파일 정보에 설명 글을 남기므로 그림만 꺼내 저장함 (FR-010)
    generated.image.save(request["out"], format="PNG")
    return {"ok": True, "load_sec": round(load_sec, 2), "draw_sec": round(draw_sec, 2),
            "peak_memory_gb": round(mx.get_peak_memory() / BYTES_PER_GB, 2), "bits": model.bits}


#----------------------------------------------------------------------
# 시작 => 결과는 표준 출력의 마지막 줄에 JSON 한 줄로 (진행 막대는 표준 오류로 나감)
#----------------------------------------------------------------------
def main()->int:
    try:
        request = json.loads(sys.stdin.read())
        result = draw(request=request)
    except Exception as e:                          # 까닭을 부른 쪽에 알리고 끝냄
        result = {"ok": False, "reason": f'{type(e).__name__}: {e}'[:500]}
    print(json.dumps(result, ensure_ascii=False), flush=True)
    if result["ok"]:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
