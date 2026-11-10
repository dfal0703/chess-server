#!/usr/bin/env python3
"""client/ 의 배포용 파일을 모아 release/chess-client.zip 을 만든다 (클라이언트 전용, 서버/테스트 제외).

    python3 make_release.py

- ZIP 안은 chess-client/ 폴더 하나이고, 윈도우에서 start.bat 더블클릭으로 실행된다.
- .bat 파일은 항상 CRLF 줄바꿈으로 넣는다 (LF 만 있으면 윈도우 cmd 가 오동작할 수 있음).
- 같은 내용이면 항상 같은 ZIP 이 나온다 (파일 시각을 고정). 그래서 git 에 올려도 내용이 바뀔 때만 새 버전이 쌓인다.
- ZIP 안의 BUILD.txt 에 '빌드 식별자'(파일 내용 해시)와 client/ 의 마지막 수정일을 적는다.
- client/ 를 고친 뒤에는 이 스크립트를 다시 실행하고 release/chess-client.zip 도 함께 커밋할 것.
"""
import hashlib
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
CLIENT = os.path.join(ROOT, "client")
OUT = os.path.join(ROOT, "release", "chess-client.zip")
FILES = ["client.py", "net.py", "game.py", "cli.py", "gui.py", "chess_rules.py",
         "server.txt", "start.bat", "build_exe.bat", "README.txt"]
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # ZIP 안 파일 시각 (내용이 같으면 같은 ZIP 이 되도록 고정)


def read_file(name):
    with open(os.path.join(CLIENT, name), "rb") as f:
        data = f.read()
    if name.endswith(".bat"):
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data


def last_modified_date():
    """client/ 를 마지막으로 바꾼 커밋의 날짜 (git 이 없거나 실패하면 None)."""
    try:
        r = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%cs", "--", "client"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def build_info(blobs):
    digest = hashlib.sha256()
    for name in FILES:
        digest.update(name.encode("utf-8") + b"\0" + blobs[name] + b"\0")
    lines = ["체스 클라이언트 (프로토콜 v2)", f"빌드 식별자: {digest.hexdigest()[:10]}   (파일 내용이 같으면 같은 값)"]
    date = last_modified_date()
    if date:
        lines.append(f"마지막 수정일: {date}   (client/ 폴더 기준)")
    return ("\n".join(lines) + "\n").encode("utf-8")


def main():
    blobs = {name: read_file(name) for name in FILES}
    entries = dict(blobs)
    entries["BUILD.txt"] = build_info(blobs)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            info = zipfile.ZipInfo("chess-client/" + name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    print(f"만들었습니다: {OUT}  ({os.path.getsize(OUT)} bytes)")
    print(entries["BUILD.txt"].decode("utf-8").rstrip())
    with zipfile.ZipFile(OUT) as z:
        for info in z.infolist():
            print(f"  {info.filename}  ({info.file_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
