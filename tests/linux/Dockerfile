#----------------------------------------------------------------------
# 리눅스 격리 시험 환경 (DA-002 T008) — 맥에서 도커로 리눅스 시험을 돌린다
# - 만들기 : docker build -t deepagent-linux-test -f tests/linux/Dockerfile --build-context parser=../Struct-DocParse-OCR-rust/bindings/python .
# - 실행   : docker run --rm --cap-add SYS_ADMIN --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
#              --security-opt systempaths=unconfined deepagent-linux-test
# - 주의   : 컨테이너 안에서 격리를 한 번 더 만들어야 해서 위 권한이 필요하다 (리눅스에 바로 설치해 쓸 때는 필요 없음)
#----------------------------------------------------------------------
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap netcat-openbsd procps && rm -rf /var/lib/apt/lists/*
WORKDIR /deepagent
COPY requirements.txt pytest.ini ./
COPY packages packages
# [bong][2026-12-19] 문서 파서의 파이썬 패키지 (requirements.txt 가 ../Struct-DocParse-OCR-rust 에서 찾음, DA-007)
COPY --from=parser . /Struct-DocParse-OCR-rust/bindings/python
RUN pip install --no-cache-dir -r requirements.txt
COPY config config
COPY tests tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", "tests/test_shell.py", "tests/test_shell_windows.py"]
