#----------------------------------------------------------------------
# PEFT 모양의 출력층(lm_head) LoRA 어댑터를 mlx_vlm 서버가 읽는 모양으로 바꾸고, 배율이 맞는지 확인
# - 대상 : 허깅페이스 onitsai/CSG-KO-v1 (한국어 답에 한자 · 가나가 섞이는 것을 줄이는 어댑터, 약 1MB)
# - 실행 : python -I tests/eval_fixtures/mixing/convert_csg_adapter.py --source <받은 폴더> --out <새 폴더>
#          [--model <모델 폴더>] 를 주면 모델의 lm_head 만 꺼내 어댑터가 붙은 값을 확인 (모델 전체는 읽지 않음)
#          [--zero] 를 주면 효과를 0 으로 만든 가짜 어댑터를 만듦 => 어댑터 때문에 계산 길이 바뀌는 영향만 따로 재기
# - 준비 : mlx-vlm 0.8.3 (서버와 같은 파이썬). 받은 폴더의 파일은 값만 읽고, 원본 모델 폴더는 읽기만 함
# - PEFT  : 출력 += (lora_alpha / r) × B · (A · h),  A = [r, 입력], B = [출력, r]
# - mlx   : 출력 += scale × (h @ lora_a) @ lora_b,    lora_a = [입력, r], lora_b = [r, 출력]  => 둘 다 뒤집어 넣고 scale = lora_alpha / r
#----------------------------------------------------------------------
import argparse
import json
import os

import mlx.core as mx
import mlx.nn as nn
from mlx_vlm.trainer.peft.lora_layers import LoRALinear

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PEFT_PREFIX = "base_model.model.lm_head."             # 받은 파일의 텐서 이름 앞부분
MLX_LAYER = "language_model.lm_head"                  # 우리 모델에서 출력층의 이름


#----------------------------------------------------------------------
# 어댑터 바꾸기
# -in : source = 받은 폴더, out = 새로 만들 폴더
# -option : zero = True 이면 B 를 모두 0 으로 (효과 없는 가짜 어댑터)
# -out: lora_a = [입력, r], lora_b = [r, 출력], scale:float = 배율
#----------------------------------------------------------------------
def convert(source:str, out:str, zero:bool=False):
    # 1) 설정 읽기 => 바꾸는 방법을 아는 모양인지 먼저 확인
    with open(os.path.join(source, "adapter_config.json"), encoding="utf-8") as f:
        peft = json.load(f)
    assert peft["target_modules"] == ["lm_head"], f'출력층만 있는 어댑터가 아님:{peft["target_modules"]}'
    assert not peft["use_rslora"] and not peft["use_dora"], f'배율 계산이 다른 방식임'
    rank = peft["r"]
    scale = peft["lora_alpha"] / rank                  # 이 어댑터는 2 / 2 = 1.0

    # 2) 텐서 뒤집기
    tensors = mx.load(os.path.join(source, "adapter_model.safetensors"))
    lora_a = mx.contiguous(tensors[PEFT_PREFIX + "lora_A.weight"].T)      # [r, 입력] → [입력, r]
    lora_b = mx.contiguous(tensors[PEFT_PREFIX + "lora_B.weight"].T)      # [출력, r] → [r, 출력]
    if zero:
        lora_b = mx.zeros_like(lora_b)

    # 3) 저장
    os.makedirs(out)                                   # 이미 있으면 오류 => 덮어쓰지 않음
    mx.save_safetensors(os.path.join(out, "adapters.safetensors"), {MLX_LAYER + ".lora_a": lora_a, MLX_LAYER + ".lora_b": lora_b})
    config = {"fine_tune_type": "lora", "num_layers": -1,
              "lora_parameters": {"keys": [MLX_LAYER], "rank": rank, "scale": scale, "dropout": 0.0}}
    with open(os.path.join(out, "adapter_config.json"), "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    print(f'*저장:{out} *rank:{rank} *배율:{scale} *lora_a:{lora_a.shape} *lora_b:{lora_b.shape} *가짜:{zero}')
    return lora_a, lora_b, scale


#----------------------------------------------------------------------
# 출력층만 꺼내 확인 => 서버가 쓰는 LoRALinear 로 감싼 값 - 원래 값 = PEFT 공식으로 구한 값 이어야 함
# -in : model_folder = 모델 폴더, source = 받은 폴더
#----------------------------------------------------------------------
def check_head(model_folder:str, source:str, lora_a, lora_b, scale:float):
    # 1) lm_head 텐서 셋만 읽음 (mx.load 는 쓰는 것만 디스크에서 읽음)
    with open(os.path.join(model_folder, "model.safetensors.index.json"), encoding="utf-8") as f:
        weight_map = json.load(f)["weight_map"]
    with open(os.path.join(model_folder, "config.json"), encoding="utf-8") as f:
        quantization = json.load(f)["quantization"][MLX_LAYER]
    shard = mx.load(os.path.join(model_folder, weight_map[MLX_LAYER + ".weight"]))
    weight, scales, biases = (shard[f'{MLX_LAYER}.{name}'] for name in ["weight", "scales", "biases"])
    output_size = weight.shape[0]
    input_size = weight.shape[1] * 32 // quantization["bits"]
    print(f'*lm_head 양자화:{quantization} *입력:{input_size} *출력:{output_size}')

    # 2) 양자화된 출력층을 만들고 어댑터로 감쌈 (서버의 load_adapters 와 같은 클래스)
    head = nn.QuantizedLinear(64, 64, bias=False, group_size=quantization["group_size"], bits=quantization["bits"], mode=quantization["mode"])
    head.weight, head.scales, head.biases = weight, scales, biases
    wrapped = LoRALinear.from_base(head, r=lora_a.shape[1], scale=scale, dropout=0.0)
    wrapped.lora_a, wrapped.lora_b = lora_a, lora_b
    wrapped.eval()

    # 3) 같은 입력에서 차이를 PEFT 공식과 견줌 => 입력은 탐지기 1 방향으로 크게 만든 것 + 무작위
    tensors = mx.load(os.path.join(source, "adapter_model.safetensors"))
    peft_a = tensors[PEFT_PREFIX + "lora_A.weight"].astype(mx.float32)
    peft_b = tensors[PEFT_PREFIX + "lora_B.weight"].astype(mx.float32)
    mx.random.seed(7)
    hidden = mx.random.normal((1, 4, input_size)) + peft_a[0] / mx.linalg.norm(peft_a[0]) * 200
    measured = wrapped(hidden) - head(hidden)
    expected = (hidden @ peft_a.T) @ peft_b.T
    difference = mx.abs(measured - expected).max().item()
    biggest = mx.abs(expected).max().item()
    print(f'*어댑터가 더한 값의 최대:{biggest:.3f} *공식과의 차이 최대:{difference:.5f}')
    assert biggest > 0.1 and difference < 0.01 * max(biggest, 1), f'어댑터가 공식대로 붙지 않음'
    print(f'*확인됨 : 6비트 출력층에 배율 {scale} 로 공식과 같게 더해짐')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="받은 어댑터 폴더")
    parser.add_argument("--out", required=True, help="새로 만들 폴더 (없어야 함)")
    parser.add_argument("--model", default="", help="확인할 모델 폴더")
    parser.add_argument("--zero", action="store_true", help="효과 없는 가짜 어댑터")
    arguments = parser.parse_args()
    a_matrix, b_matrix, used_scale = convert(source=arguments.source, out=arguments.out, zero=arguments.zero)
    if arguments.model != "" and not arguments.zero:
        check_head(model_folder=arguments.model, source=arguments.source, lora_a=a_matrix, lora_b=b_matrix, scale=used_scale)
