"""터미널 모드 (창 없이). tkinter 가 없거나 --cli 로 실행하면 쓴다.

입출력 함수를 바꿔 끼울 수 있어서 (input_fn, out) 자동 테스트도 가능하다.
"""
import time

from chess_rules import FILES, move_to_uci
from game import ROLE_KO


class _Quit(Exception):
    """입력이 끝났거나(EOF) 사용자가 종료를 골랐다."""


def render_ascii(game):
    pos = game.pos
    ranks = range(7, -1, -1) if game.white_view else range(8)
    files = range(8) if game.white_view else range(7, -1, -1)
    lines = [f"{r + 1}  " + " ".join(pos.board[r * 8 + f] for f in files) for r in ranks]
    lines.append("   " + " ".join(FILES[f] for f in files))
    return "\n".join(lines)


class Cli:
    def __init__(self, session, server_text, input_fn=input, out=print, sleep=time.sleep):
        self.s = session
        self.server = server_text
        self._input = input_fn
        self.say = out
        self.sleep = sleep
        self._printed_ply = 0
        self._started = False  # 대국 시작 안내를 이미 보여 줬는가 (그 전에는 상대 수를 따로 출력하지 않는다)

    # ------------------------------------------------------------------ 도우미
    def ask(self, prompt):
        try:
            return self._input(prompt).strip()
        except EOFError:
            raise _Quit()

    def pump(self):
        """서버 이벤트를 반영하고 화면에 알릴 것을 출력한다. 변경 목록을 돌려준다."""
        events = self.s.poll()
        for ev in events:
            if ev[0] == "notice":
                self.say(f"! {ev[1]}")
            elif ev[0] == "net":
                self.say("! 서버와 연결이 다시 이어졌습니다." if ev[1] else "! 서버 응답이 없습니다. 다시 연결하는 중...")
            elif (ev[0] == "moved" and self._started and self.s.game is not None
                  and self.s.game.ply != self._printed_ply):
                g = self.s.game
                self._printed_ply = g.ply
                self.say(f"\n상대: {g.last_uci}")
                self.say(render_ascii(g))
                if g.pos.in_check() and g.result is None:
                    self.say("체크!")
        return events

    # ------------------------------------------------------------------ 로비
    def run(self):
        s = self.s
        try:
            self.say("=" * 34 + "\n            체스 온라인\n" + "=" * 34)
            self.say(f"서버: {self.server}")
            while True:
                self.say(f"\n닉네임: {s.nick}\n"
                         "  1) 방 만들기\n  2) 방 목록에서 입장\n  3) 코드로 입장\n  4) 닉네임 바꾸기\n  q) 종료")
                choice = self.ask("\n선택 > ").lower()
                if choice in ("q", "quit", "exit"):
                    self.say("종료합니다.")
                    return
                if choice == "1":
                    private = self.ask("비공개 방으로 만들까요? 목록에 안 보이고 코드로만 입장할 수 있습니다. (y/N) > ").lower() == "y"
                    s.create_room(private)
                    self.wait_connected()
                elif choice == "2":
                    code = self.choose_room()
                    if code:
                        s.join_room(code)
                        self.wait_connected()
                elif choice == "3":
                    code = self.ask("방 코드 (4글자) > ").upper()
                    if code:
                        s.join_room(code)
                        self.wait_connected()
                elif choice == "4":
                    nick = self.ask("새 닉네임 (12자 이내) > ")
                    if nick:
                        s.nick = nick[:12]
                else:
                    self.say("1, 2, 3, 4, q 중에서 골라 주세요.")
                if s.phase not in ("lobby",):
                    self.in_room()
        except (_Quit, KeyboardInterrupt):
            self.say("\n종료합니다.")
        finally:
            s.leave()

    def wait_connected(self):
        while self.s.phase == "connecting":
            self.pump()
            self.sleep(0.05)
        self.pump()

    def choose_room(self):
        """방 목록을 보여 주고 고른 방의 코드를 돌려준다. 없으면 None."""
        while True:
            self.s.refresh_rooms()
            deadline = time.monotonic() + 4
            got = False
            while time.monotonic() < deadline and not got:
                events = self.pump()
                got = any(e[0] == "rooms" for e in events)
                if any(e[0] == "notice" for e in events):
                    return None
                self.sleep(0.05)
            rooms = self.s.rooms
            if not rooms:
                self.say("대기 중인 방이 없습니다.")
            for i, r in enumerate(rooms, 1):
                self.say(f"  {i}) {r['code']}  {r['host']} 님의 방  ({r['age']}초 전)")
            answer = self.ask("번호를 고르세요 (r: 새로고침, 엔터: 뒤로) > ").lower()
            if answer == "r":
                continue
            if answer.isdigit() and 1 <= int(answer) <= len(rooms):
                return rooms[int(answer) - 1]["code"]
            return None

    # ------------------------------------------------------------------ 방 안
    def in_room(self):
        s = self.s
        self._printed_ply = 0
        self._started = False
        shown_waiting = shown_start = False
        try:
            while s.phase != "lobby":
                self.pump()
                if s.phase == "waiting":
                    if not shown_waiting:
                        shown_waiting = True
                        self.say(f"\n방 코드: {s.code}{' (비공개)' if s.private else ''}   상대를 기다리는 중... (Ctrl+C: 방 닫기)")
                    self.sleep(0.1)
                    continue
                g = s.game
                if g is None:
                    self.sleep(0.1)
                    continue
                if not shown_start:
                    shown_start = True
                    self._started = True
                    self._printed_ply = g.ply
                    self.say(f"\n상대: {s.opp_nick}   내 색: {ROLE_KO[g.role]}   "
                             "(수 입력 예: e2e4, 승급은 e7e8q / 목록: moves / 나가기(기권): quit)")
                    self.say(render_ascii(g))
                    if g.last_uci:
                        self.say(f"마지막 수: {g.last_uci}")
                if g.result is not None or s.phase == "finished":
                    self.say("\n" + (g.result or "대국이 끝났습니다"))
                    self.ask("엔터를 누르면 로비로 돌아갑니다 > ")
                    s.leave()
                    return
                if g.my_turn:
                    self.prompt_move()
                else:
                    self.sleep(0.1)
        except KeyboardInterrupt:
            self.say("\n방을 나갑니다." + (" (대국 중이면 기권패)" if s.phase == "playing" else ""))
            s.leave()
        except _Quit:
            s.leave()
            raise

    def prompt_move(self):
        s, g = self.s, self.s.game
        self.say("\n" + s.status_text())
        text = self.ask("내 차례 > ")
        self.pump()  # 입력하는 동안 도착한 서버 소식 반영
        if s.game is None or not s.game.my_turn:
            return  # 그 사이 대국이 끝났거나 방이 닫힘
        low = text.lower()
        if low in ("quit", "q", "exit"):
            if self.ask("정말 나가시겠습니까? 대국 중이면 기권패입니다. (y/N) > ").lower() == "y":
                s.leave()
            return
        if low == "moves":
            self.say(" ".join(move_to_uci(m) for m in g.pos.legal_moves()))
            return
        move = g.pos.find_move(text)
        if move is None or not s.play(move):
            self.say("둘 수 없는 수입니다. 'moves'로 가능한 수를 볼 수 있습니다.")
            return
        self._printed_ply = g.ply
        self.say(render_ascii(g))
