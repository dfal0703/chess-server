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

서버와의 약속 (UDP, JSON):
    보냄  {"type": "join"}                              -> {"type": "init", "role": "white"|"black"|"spectator"}
    보냄  {"type": "move", "move": "e2e4", "seq": N}    -> {"type": "ack", "seq": N}
    받음  {"type": "opponent_move", "move": "e7e5", "turn": "white"}
"""
import json
import os
import queue
import socket
import sys
import threading
import time

from chess_rules import FILES, Position, move_to_uci

DEFAULT_PORT = 7878
SERVER_FILE = "server.txt"

ROLE_KO = {"white": "백", "black": "흑", "spectator": "관전"}


class Connection:
    """서버와의 UDP 통신. 수를 보내면 ack가 올 때까지 다시 보낸다."""

    RESEND_SEC = 1.0
    MAX_TRIES = 6

    def __init__(self, host, port):
        self.addr = (socket.gethostbyname(host), port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.2)
        self.events = queue.Queue()  # ("opponent_move", "e7e5") / ("error", "메시지")
        self.pending = {}  # seq -> [packet, 보낸 횟수, 다음 재전송 시각]
        self.seq = 0
        self.lock = threading.Lock()
        self.running = False

    def _send(self, obj):
        self.sock.sendto(json.dumps(obj).encode("utf-8"), self.addr)

    def _recv(self):
        """서버가 보낸 JSON 하나. 시간 초과/남의 패킷/깨진 패킷은 None."""
        try:
            data, addr = self.sock.recvfrom(2048)
        except (socket.timeout, ConnectionResetError):  # 윈도우는 UDP 거절 시 ConnectionResetError
            return None
        if addr[0] != self.addr[0]:
            return None
        try:
            msg = json.loads(data.decode("utf-8"))
        except ValueError:
            return None
        return msg if isinstance(msg, dict) else None

    def join(self, tries=5):
        """역할("white"/"black"/"spectator")을 돌려준다. 응답이 없으면 None."""
        for _ in range(tries):
            self._send({"type": "join"})
            deadline = time.time() + 2
            while time.time() < deadline:
                msg = self._recv()
                if msg and msg.get("type") == "init":
                    return msg.get("role")
        return None

    def start(self):
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def close(self):
        self.running = False
        self.sock.close()

    def send_move(self, uci):
        with self.lock:
            self.seq += 1
            packet = {"type": "move", "move": uci, "seq": self.seq}
            self.pending[self.seq] = [packet, 1, time.time() + self.RESEND_SEC]
        self._send(packet)

    def _loop(self):
        while self.running:
            try:
                msg = self._recv()
                if msg:
                    self._handle(msg)
                self._resend_due()
            except OSError:
                if not self.running:
                    break
                time.sleep(0.05)

    def _handle(self, msg):
        kind = msg.get("type")
        if kind == "ack":
            with self.lock:
                self.pending.pop(msg.get("seq"), None)
        elif kind == "opponent_move" and isinstance(msg.get("move"), str):
            self.events.put(("opponent_move", msg["move"]))

    def _resend_due(self):
        now = time.time()
        resend = []
        with self.lock:
            for seq, entry in list(self.pending.items()):
                if entry[2] > now:
                    continue
                if entry[1] >= self.MAX_TRIES:
                    del self.pending[seq]
                    self.events.put(("error", "서버 응답이 없어 수가 전달됐는지 확인하지 못했습니다"))
                    continue
                entry[1] += 1
                entry[2] = now + self.RESEND_SEC
                resend.append(entry[0])
        for packet in resend:
            self._send(packet)


class GameState:
    """내 역할, 현재 국면, 결과. 화면(GUI/터미널)과 무관한 규칙 처리."""

    def __init__(self, role):
        self.role = role
        self.pos = Position.initial()
        self.last = None  # 마지막 수 (출발, 도착)
        self.result = None

    @property
    def white_view(self):
        return self.role != "black"

    @property
    def my_turn(self):
        return (self.result is None and self.role in ("white", "black")
                and self.pos.white_to_move == (self.role == "white"))

    def _apply(self, move):
        mover_white = self.pos.white_to_move
        self.pos = self.pos.make_move(move)
        self.last = (move[0], move[1])
        status = self.pos.status()
        if status == "checkmate":
            self.result = "체크메이트! " + ("백" if mover_white else "흑") + " 승리"
        elif status == "stalemate":
            self.result = "스테일메이트 - 무승부"
        elif status == "draw":
            self.result = "무승부"

    def play_local(self, move):
        """내가 둔 수를 적용하고 서버로 보낼 문자열을 돌려준다. 둘 수 없으면 None."""
        if not self.my_turn or move not in self.pos.legal_moves():
            return None
        self._apply(move)
        return move_to_uci(move)

    def apply_remote(self, uci):
        """상대가 보낸 수를 적용. 내 차례이거나 불법 수(재전송된 중복 등)면 무시하고 False."""
        if self.result is not None or self.role not in ("white", "black") or self.my_turn:
            return False
        move = self.pos.find_move(uci)
        if move is None:
            return False
        self._apply(move)
        return True

    def status_line(self):
        if self.result:
            return self.result
        if self.role == "spectator":
            return "관전 중 (서버가 관전자에게 수를 보내지 않으므로 화면이 갱신되지 않습니다)"
        text = "내 차례" if self.my_turn else "상대 차례 - 기다리는 중"
        return text + (" (체크!)" if self.pos.in_check() else "")


# --- 터미널 모드 ---------------------------------------------------------
def render_ascii(state):
    pos = state.pos
    ranks = range(7, -1, -1) if state.white_view else range(8)
    files = range(8) if state.white_view else range(7, -1, -1)
    lines = [f"{r + 1}  " + " ".join(pos.board[r * 8 + f] for f in files) for r in ranks]
    lines.append("   " + " ".join(FILES[f] for f in files))
    return "\n".join(lines)


def run_cli(conn, state):
    print(f"\n내 역할: {ROLE_KO[state.role]}   (수 입력 예: e2e4, 승급은 e7e8q / 목록: moves / 종료: quit)")
    if state.role == "spectator":
        print("이미 백/흑 자리가 찼습니다. 서버는 관전자에게 수를 보내지 않아 관전할 수 없습니다.")
        return
    print(render_ascii(state))
    while state.result is None:
        if state.my_turn:
            try:
                text = input("\n내 차례 > ").strip()
            except EOFError:
                return
            if text.lower() in ("quit", "q", "exit"):
                return
            if text.lower() == "moves":
                print(" ".join(move_to_uci(m) for m in state.pos.legal_moves()))
                continue
            move = state.pos.find_move(text)
            uci = state.play_local(move) if move else None
            if uci is None:
                print("둘 수 없는 수입니다. 'moves'로 가능한 수를 볼 수 있습니다.")
                continue
            conn.send_move(uci)
            print(render_ascii(state))
        else:
            print("\n상대 차례... 기다리는 중")
            while not state.my_turn and state.result is None:
                try:
                    kind, value = conn.events.get(timeout=0.5)
                except queue.Empty:
                    continue
                if kind == "error":
                    print("!", value)
                elif kind == "opponent_move" and state.apply_remote(value):
                    print(f"상대: {value}")
                    print(render_ascii(state))
                    if state.pos.in_check() and state.result is None:
                        print("체크!")
    print("\n" + state.result)


# --- 창(GUI) 모드 ---------------------------------------------------------
GLYPH = {"K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘", "P": "♙",
         "k": "♚", "q": "♛", "r": "♜", "b": "♝", "n": "♞", "p": "♟"}


def run_gui(conn, state):
    import tkinter as tk

    cell = 64
    root = tk.Tk()
    root.title(f"체스 - {ROLE_KO[state.role]}")
    root.resizable(False, False)
    canvas = tk.Canvas(root, width=cell * 8, height=cell * 8, highlightthickness=0)
    canvas.pack()
    status = tk.StringVar()
    tk.Label(root, textvariable=status, font=("", 12), pady=6).pack()
    selected = [None]

    def to_xy(sq):
        f, r = sq % 8, sq // 8
        col, row = (f, 7 - r) if state.white_view else (7 - f, r)
        return col * cell, row * cell

    def redraw():
        canvas.delete("all")
        targets = set()
        if selected[0] is not None:
            targets = {m[1] for m in state.pos.legal_moves() if m[0] == selected[0]}
        for sq in range(64):
            x, y = to_xy(sq)
            light = (sq % 8 + sq // 8) % 2 == 1
            color = "#f0d9b5" if light else "#b58863"
            if state.last and sq in state.last:
                color = "#f6f669" if light else "#baca2b"
            if sq == selected[0]:
                color = "#7fc97f"
            canvas.create_rectangle(x, y, x + cell, y + cell, fill=color, outline="")
            piece = state.pos.board[sq]
            if piece != ".":
                canvas.create_text(x + cell // 2, y + cell // 2, text=GLYPH[piece],
                                   font=("", int(cell * 0.65)), fill="black")
            if sq in targets:
                canvas.create_oval(x + cell * 0.38, y + cell * 0.38, x + cell * 0.62, y + cell * 0.62,
                                   fill="#555555", outline="")
        status.set(state.status_line())

    def on_click(event):
        if not state.my_turn:
            return
        col, row = int(event.x // cell), int(event.y // cell)
        f, r = (col, 7 - row) if state.white_view else (7 - col, row)
        sq = r * 8 + f
        if selected[0] is not None:
            move = state.pos.find_squares(selected[0], sq)  # 승급은 자동으로 퀸
            if move:
                uci = state.play_local(move)
                if uci:
                    conn.send_move(uci)
                selected[0] = None
                redraw()
                return
        piece = state.pos.board[sq]
        mine = piece != "." and piece.isupper() == (state.role == "white")
        selected[0] = sq if mine else None
        redraw()

    def poll():
        changed = False
        while True:
            try:
                kind, value = conn.events.get_nowait()
            except queue.Empty:
                break
            if kind == "opponent_move":
                changed |= state.apply_remote(value)
            elif kind == "error":
                status.set("! " + value)
        if changed:
            selected[0] = None
            redraw()
        root.after(100, poll)

    canvas.bind("<Button-1>", on_click)
    redraw()
    poll()
    root.mainloop()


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
        conn = Connection(host, port)
    except (ValueError, socket.gaierror, OSError):
        print(f"서버 주소를 확인하세요: {host}:{port}")
        return 1
    print(f"{host}:{port} 에 접속 중...")
    role = conn.join()
    if role is None:
        print("서버가 응답하지 않습니다. 주소/포트, 서버 실행 여부, 네트워크를 확인하세요.\n"
              "(같은 주소에서 이미 접속한 적이 있으면 서버가 다시 응답하지 않을 수 있습니다.)")
        return 1
    conn.start()
    state = GameState(role)
    try:
        if "--cli" not in argv:
            try:
                import tkinter  # noqa: F401
            except ImportError:
                print("tkinter가 없어 터미널 모드로 실행합니다.")
            else:
                run_gui(conn, state)
                return 0
        run_cli(conn, state)
    except KeyboardInterrupt:
        pass
    finally:
        conn.close()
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
