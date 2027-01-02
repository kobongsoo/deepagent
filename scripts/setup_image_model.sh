#!/bin/bash
#----------------------------------------------------------------------
# 그림 만들기 모델 준비 (DA-045 T001) — 사용자가 한 번만 실행
# - 하는 일 : 1) mflux 전용 파이썬 환경  2) 공식 원본 받기(약 16GB)  3) 4비트로 변환(약 4.6GB)
# - 실행 : bash scripts/setup_image_model.sh
# - 모델 : https://huggingface.co/black-forest-labs/FLUX.2-klein-4B (Apache 2.0)
# - 도구 : https://github.com/mflux-community/mflux (MIT)
# - 애플 실리콘 맥에서만 됨. 이미 끝난 단계는 건너뜀
# - 8085 서버 환경(~/mlx/.venv)에는 깔지 않음 => mlx 판이 바뀌면 서버가 깨질 수 있어서
#----------------------------------------------------------------------
set -euo pipefail

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MFLUX_VERSION="0.25.0"                                          # 불러오는 길이 판마다 달라 고정
MODEL_REPO="black-forest-labs/FLUX.2-klein-4B"
MODEL_REVISION="e7b7dc27f91deacad38e78976d1f2b499d76a294"       # 2027-01-01 에 확인한 판
MODEL_ROOT="${MODEL_ROOT:-$HOME/models}"
VENV_DIR="${VENV_DIR:-$HOME/mlx/.venv-mflux}"
SOURCE_DIR="$MODEL_ROOT/flux2-klein-4b"                         # 공식 원본 (변환이 끝나면 지워도 됨)
TARGET_DIR="$MODEL_ROOT/flux2-klein-4b-4bit"                    # 실제로 쓰는 4비트 판

# 1) mflux 전용 환경
if [ ! -x "$VENV_DIR/bin/mflux-save" ]; then
    echo "*환경 만들기:$VENV_DIR"
    uv venv --python 3.12 "$VENV_DIR"
    uv pip install --python "$VENV_DIR/bin/python" "mflux==$MFLUX_VERSION"
fi

# 2) 공식 원본 받기 => 끊겨도 다시 실행하면 이어서 받고, 끝나면 파일 지문을 확인함
#    맨 위의 flux-2-klein-4b.safetensors 는 transformer/ 와 같은 가중치의 다른 형식이라 뺌 (7.8GB 아낌)
echo "*원본 받기:$SOURCE_DIR"
"$VENV_DIR/bin/python" "$(dirname "$0")/download_model.py" "$MODEL_REPO" "$MODEL_REVISION" "$SOURCE_DIR" --skip flux-2-klein-4b.safetensors

# 3) 4비트로 변환 => 만들다 멈춘 것을 완성본으로 보지 않게 임시 이름에 만든 뒤 옮김
if [ ! -d "$TARGET_DIR" ]; then
    echo "*4비트 변환:$TARGET_DIR"
    rm -rf "$TARGET_DIR.part"
    HF_HUB_OFFLINE=1 "$VENV_DIR/bin/mflux-save" --model "$SOURCE_DIR" --base-model flux2-klein-4b --quantize 4 --path "$TARGET_DIR.part"
    cp "$SOURCE_DIR/LICENSE.md" "$TARGET_DIR.part/"             # 라이선스 글을 함께 둠
    mv "$TARGET_DIR.part" "$TARGET_DIR"
fi
du -sh "$SOURCE_DIR" "$TARGET_DIR"
echo "*끝"
