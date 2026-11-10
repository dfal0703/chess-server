#!/usr/bin/env python3
"""client/ 의 배포용 파일을 모아 dist/chess-client.zip 을 만든다.

    python3 make_release.py

ZIP 안은 chess-client/ 폴더 하나이고, 윈도우에서 start.bat 더블클릭으로 실행된다.
.bat 파일은 항상 CRLF 줄바꿈으로 넣는다 (LF 만 있으면 윈도우 cmd 가 오동작할 수 있음).
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
CLIENT = os.path.join(ROOT, "client")
OUT = os.path.join(ROOT, "dist", "chess-client.zip")
FILES = ["client.py", "net.py", "game.py", "cli.py", "gui.py", "chess_rules.py",
         "server.txt", "start.bat", "build_exe.bat", "README.txt"]


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            with open(os.path.join(CLIENT, name), "rb") as f:
                data = f.read()
            if name.endswith(".bat"):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            z.writestr("chess-client/" + name, data)
    print(f"만들었습니다: {OUT}")
    with zipfile.ZipFile(OUT) as z:
        for info in z.infolist():
            print(f"  {info.filename}  ({info.file_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
