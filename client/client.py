#!/usr/bin/env python3
"""체스 UDP 클라이언트 (표준 라이브러리만 사용).

사용법:
    python3 client.py                      # server.txt 에 적힌 서버에 접속
    python3 client.py 192.168.0.111        # 주소를 직접 지정 (server.txt 보다 우선)
    python3 client.py 서버주소 7878        # 주소와 포트 지정
    python3 client.py --cli                # 창 없이 터미널 모드

server.txt (이 파일과 같은 폴더, exe 로 만들었다면 exe 옆)에는 한 줄에 'host' 또는 'host:port' 를 적는다.
'#' 뒤는 주석. 서버 공인 IP 가 바뀌면 이 파일만 고치면 된다.

tkinter가 설치되어 있으면 창(GUI)으로, 없으면 자동으로 터미널 모드로 실행된다.
실행하면 타이틀 화면에서 방 만들기 / 방 입장을 고른다.

파일 구성
    client.py       서버 주소 정하기, 실행 모드 선택
    net.py          서버와의 통신 (프로토콜 v2: 방 만들기/입장/수/하트비트, 재전송)
    game.py         대국 상태(GameState)와 방 상태(Session)
    cli.py / gui.py 터미널 화면 / 창 화면
    chess_rules.py  체스 규칙
"""
import os
import random
import socket
import sys

import game
import net

DEFAULT_PORT = 7878
SERVER_FILE = "server.txt"


def app_dir():
    """client.py (exe 로 만들었다면 exe) 가 있는 폴더."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def load_server_file(path=None):
    """server.txt 의 첫 유효한 줄에서 (host, port) 를 읽는다. 파일이 없으면 None.

    형식: 'host' 또는 'host:port' (port 생략 시 DEFAULT_PORT), '#' 뒤는 주석.
    내용이 잘못되면 ValueError(사용자에게 보여줄 메시지).
    """
    path = path or os.path.join(app_dir(), SERVER_FILE)
    try:
        # 메모장이 ANSI 로 저장해도 (한글 주석 등) 죽지 않도록 errors="replace"
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        host, sep, port_text = line.rpartition(":")
        if not sep:
            host, port_text = line, ""
        host = host.strip()
        port_text = port_text.strip()
        if not host:
            break
        if not port_text:
            return host, DEFAULT_PORT
        if port_text.isdigit() and 0 < int(port_text) < 65536:
            return host, int(port_text)
        raise ValueError(f"{path} 의 포트 번호가 올바르지 않습니다: {line}")
    raise ValueError(f"{path} 에 서버 주소가 없습니다. 'IP주소' 또는 'IP주소:포트' 를 한 줄 적어 주세요.")


def resolve_server(args):
    """실행 인자 > server.txt 순서로 (host, port) 를 정한다. 실패하면 ValueError(메시지)."""
    if args:
        try:
            return args[0], int(args[1]) if len(args) > 1 else DEFAULT_PORT
        except ValueError:
            raise ValueError(f"포트 번호가 올바르지 않습니다: {args[1]}")
    found = load_server_file()
    if found is None:
        raise ValueError(f"서버 주소를 모릅니다. {SERVER_FILE} 에 주소를 적거나 "
                         "'python3 client.py 서버주소 [포트]' 로 실행하세요.")
    return found


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    try:
        host, port = resolve_server(args)
    except ValueError as e:
        print(e)
        return 1
    try:
        link = net.Link(host, port)
    except OSError:  # socket.gaierror (주소를 해석할 수 없음) 포함
        print(f"서버 주소를 확인하세요: {host}:{port}")
        return 1
    link.start()
    session = game.Session(link, f"손님{random.randint(100, 999)}")
    server_text = f"{host}:{port}"
    try:
        if "--cli" not in argv:
            try:
                import gui
            except ImportError:
                print("tkinter가 없어 터미널 모드로 실행합니다.")
            else:
                gui.run(session, server_text)
                return 0
        import cli
        cli.Cli(session, server_text).run()
    finally:
        link.close()
    return 0


if __name__ == "__main__":
    code = main(sys.argv)
    if code and getattr(sys, "frozen", False):
        # exe 를 더블클릭해서 실행한 경우 오류 메시지를 읽을 수 있게 창을 바로 닫지 않는다
        try:
            input("\n엔터를 누르면 닫힙니다...")
        except EOFError:
            pass
    sys.exit(code)
