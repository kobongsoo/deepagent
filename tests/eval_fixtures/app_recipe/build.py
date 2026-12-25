#----------------------------------------------------------------------
# 지어낸 맥 프로그램 두 개 만들기 (DA-029) — 가온톡.app · 비품대장.app
# - 준비 : 맥의 명령줄 개발 도구 (swiftc)
# - 실행 : .venv/bin/python tests/eval_fixtures/app_recipe/build.py <만들 폴더>
#----------------------------------------------------------------------
import os
import plistlib
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "FakeApps.swift")
APPS = {"가온톡": ("test.deepagent.gaontalk", "GaonTalk"), "비품대장": ("test.deepagent.supplies", "Supplies")}     # 이름: (고유 이름, 실행 파일)


# 이 컴퓨터에서 만들 수 있는지
def can_build()->bool:
    return sys.platform == "darwin" and shutil.which("swiftc") is not None


#----------------------------------------------------------------------
# 두 프로그램 만들기 => 이미 있고 원본보다 새것이면 다시 만들지 않음
# -in : folder = '/tmp/apps'
# -out: {'가온톡': '/tmp/apps/가온톡.app', …}
#----------------------------------------------------------------------
def build_apps(folder:str)->dict[str, str]:
    assert folder, "folder is empty"
    os.makedirs(folder, exist_ok=True)
    paths:dict = {}
    built_binary = ""
    for name, (bundle_id, binary_name) in APPS.items():
        bundle = os.path.join(folder, f'{name}.app')
        binary = os.path.join(bundle, "Contents", "MacOS", binary_name)
        paths[name] = bundle
        if os.path.isfile(binary) and os.path.getmtime(binary) >= os.path.getmtime(SOURCE):
            continue
        os.makedirs(os.path.dirname(binary), exist_ok=True)
        info = {"CFBundleIdentifier": bundle_id, "CFBundleName": name, "CFBundleDisplayName": name, "CFBundleExecutable": binary_name,
                "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "NSHighResolutionCapable": True}
        with open(os.path.join(bundle, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump(info, f)
        if built_binary == "":                          # 코드는 같으므로 한 번만 만듦
            subprocess.run(["swiftc", "-O", SOURCE, "-o", binary], check=True)
            built_binary = binary
        else:
            shutil.copy2(built_binary, binary)
        subprocess.run(["codesign", "--force", "--sign", "-", bundle], check=True, capture_output=True)
    return paths


if __name__ == "__main__":
    for made_name, made_path in build_apps(sys.argv[1]).items():
        print(f'*{made_name}:{made_path}')
