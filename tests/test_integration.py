"""클라이언트(net.py, game.py)와 서버(chess_server.py)를 실제 UDP 소켓으로 붙여 보는 통합 테스트.

실행 (저장소 루트에서):  python3 -m unittest discover -s tests -v

패킷 손실, 일시적인 연결 끊김, 기권패, 소켓 주소 변경(NAT 재할당), 방 폐기까지 실제 흐름으로 확인한다.
시간 설정은 테스트가 빨리 끝나도록 서버/클라이언트 모두 짧게 줄여서 쓴다.
"""
import io
import os
import random
import selectors
import socket
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "server"), os.path.join(ROOT, "client")]
sys.dont_write_bytecode = True

import chess_server  # noqa: E402
import cli  # noqa: E402
import game  # noqa: E402
import net  # noqa: E402
from chess_rules import move_to_uci  # noqa: E402

SCHOLARS_MATE = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]  # 백이 4수 만에 체크메이트


class LossyProxy(threading.Thread):
    """클라이언트와 서버 사이에서 양방향으로 패킷을 무작위로 버리는 UDP 중계기."""

    def __init__(self, server_port, loss, seed):
        super().__init__(daemon=True)
        self.front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.front.bind(("127.0.0.1", 0))
        self.port = self.front.getsockname()[1]
        self.server = ("127.0.0.1", server_port)
        self.loss, self.rng = loss, random.Random(seed)
        self.up = {}
        self.sel = selectors.DefaultSelector()
        self.sel.register(self.front, selectors.EVENT_READ, None)
        self.halt = threading.Event()

    def run(self):
        while not self.halt.is_set():
            for key, _ in self.sel.select(0.1):
                try:
                    data, src = key.fileobj.recvfrom(8192)
                except OSError:
                    continue
                if self.rng.random() < self.loss:
                    continue
                if key.data is None:  # 클라이언트 -> 서버
                    caddr = src
                    up = self.up.get(caddr)
                    if up is None:
                        up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        up.bind(("127.0.0.1", 0))
                        self.up[caddr] = up
                        self.sel.register(up, selectors.EVENT_READ, caddr)
                    up.sendto(data, self.server)
                else:  # 서버 -> 클라이언트
                    self.front.sendto(data, key.data)

    def close(self):
        self.halt.set()
        self.join(2)
        for s in [self.front, *self.up.values()]:
            s.close()


class Env:
    """서버(+선택적으로 손실 중계기)와 클라이언트 세션들."""

    def __init__(self, test, loss=0.0, seed=0, **timers):
        patches = [mock.patch.object(net, "PING_SEC", timers.pop("ping", 0.25)),
                   mock.patch.object(net, "RESEND_SEC", timers.pop("resend", 0.3)),
                   mock.patch.object(net, "SERVER_SILENT_SEC", 1.2),
                   mock.patch("sys.stdout", new=io.StringIO())]  # 서버 로그를 조용히
        for p in patches:
            p.start()
            test.addCleanup(p.stop)
        s = chess_server.Settings()
        s.disconnect_after, s.forfeit_after, s.host_away_after = 1.0, 3.0, 1.5
        s.waiting_ttl, s.finished_ttl = 4.0, 3.0
        for k, v in timers.items():
            setattr(s, k, v)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        server_port = probe.getsockname()[1]
        probe.close()
        self.lobby = chess_server.Lobby(s, log=lambda text: None)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=chess_server.serve, kwargs=dict(
            port=server_port, host="127.0.0.1", stop=self.stop, lobby=self.lobby))
        self.thread.start()
        time.sleep(0.2)
        self.proxy = LossyProxy(server_port, loss, seed) if loss else None
        if self.proxy:
            self.proxy.start()
        self.port = self.proxy.port if self.proxy else server_port
        self.sessions = []
        test.addCleanup(self.close)

    def client(self, nick):
        link = net.Link("127.0.0.1", self.port)
        link.start()
        session = game.Session(link, nick)
        self.sessions.append(session)
        return session

    def close(self):
        for s in self.sessions:
            s.link.close()
        if self.proxy:
            self.proxy.close()
        self.stop.set()
        self.thread.join(3)

    def run(self, until, timeout=10.0, act=None):
        """until() 이 참이 될 때까지 모든 세션의 poll() 을 돌린다 (act 는 매 반복 호출되는 봇 동작)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for s in self.sessions:
                s.poll()
            if act:
                act()
            if until():
                return True
            time.sleep(0.01)
        return False

    def empty(self):
        return not self.lobby.rooms and not self.lobby.tokens


def start_game(test, env, private=False):
    """A 가 방을 만들고 B 가 입장해서 둘 다 playing 이 될 때까지. (A, B) 를 돌려준다."""
    a, b = env.client("에이"), env.client("비")
    a.create_room(private)
    test.assertTrue(env.run(lambda: a.phase == "waiting"), "방 만들기 실패")
    b.join_room(a.code)
    test.assertTrue(env.run(lambda: a.phase == "playing" and b.phase == "playing"), "입장/시작 실패")
    return a, b


def random_bot(sessions, rng):
    def act():
        for s in sessions:
            if s.phase == "playing" and s.game is not None and s.game.my_turn:
                s.play(rng.choice(s.game.pos.legal_moves()))
    return act


class LobbyFlow(unittest.TestCase):
    def test_create_list_join_play_to_checkmate_and_cleanup(self):
        env = Env(self)
        a, b = env.client("에이"), env.client("비")
        a.create_room()
        self.assertTrue(env.run(lambda: a.phase == "waiting"))
        self.assertEqual(len(a.code), 4)
        b.refresh_rooms()
        self.assertTrue(env.run(lambda: b.rooms))
        self.assertEqual((b.rooms[0]["code"], b.rooms[0]["host"]), (a.code, "에이"))
        b.join_room(b.rooms[0]["code"])
        self.assertTrue(env.run(lambda: a.phase == "playing" and b.phase == "playing"))
        self.assertEqual({a.game.role, b.game.role}, {"white", "black"})
        self.assertEqual((a.opp_nick, b.opp_nick), ("비", "에이"))
        sides = {a.game.role: a, b.game.role: b}
        for i, uci in enumerate(SCHOLARS_MATE):
            mover = sides["white" if i % 2 == 0 else "black"]
            self.assertTrue(env.run(lambda: mover.game.my_turn and mover.game.ply == i), f"{i}번째 수 차례가 안 옴")
            move = mover.game.pos.find_move(uci)
            self.assertTrue(mover.play(move), uci)
        self.assertTrue(env.run(lambda: a.game.result and b.game.result), "양쪽 모두 체크메이트를 확인해야 함")
        self.assertEqual((a.game.winner, b.game.winner), ("white", "white"))
        self.assertTrue(env.run(lambda: a.phase == "finished" and b.phase == "finished"))
        self.assertEqual(env.lobby.rooms[a.code].winner, "white")  # 서버도 종료를 알고 있음
        self.assertEqual(env.lobby.rooms[a.code].reason, "game_over")
        a.leave()
        b.leave()
        self.assertTrue(env.run(env.empty), "둘 다 나가면 서버에 방이 남지 않아야 함")

    def test_private_room_is_hidden_from_list_but_joinable_by_code(self):
        env = Env(self)
        a, b = env.client("에이"), env.client("비")
        a.create_room(private=True)
        self.assertTrue(env.run(lambda: a.phase == "waiting" and a.private))
        b.refresh_rooms()
        self.assertTrue(env.run(lambda: b.rooms == [] and env.lobby.last_list))
        b.join_room(a.code.lower())
        self.assertTrue(env.run(lambda: b.phase == "playing"))

    def test_wrong_code_shows_message_and_returns_to_lobby(self):
        env = Env(self)
        b = env.client("비")
        b.join_room("ZZZZ")
        self.assertTrue(env.run(lambda: "그런 방이 없습니다" in b.notice))
        self.assertEqual(b.phase, "lobby")

    def test_unreachable_server_times_out_with_message(self):
        with mock.patch.object(net, "RESEND_SEC", 0.05):
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.bind(("127.0.0.1", 0))  # 아무도 듣지 않는 포트
            link = net.Link("127.0.0.1", probe.getsockname()[1])
            link.start()
            self.addCleanup(link.close)
            self.addCleanup(probe.close)
            s = game.Session(link, "손님")
            s.create_room()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and s.phase == "connecting":
                s.poll()
                time.sleep(0.02)
            self.assertEqual(s.phase, "lobby")
            self.assertIn("서버가 응답하지 않습니다", s.notice)

    def test_cancelling_a_waiting_room_destroys_it(self):
        env = Env(self)
        a, b = env.client("에이"), env.client("비")
        a.create_room()
        self.assertTrue(env.run(lambda: a.phase == "waiting"))
        code = a.code
        a.leave()
        self.assertEqual(a.phase, "lobby")
        self.assertTrue(env.run(env.empty), "방장이 나가면 방이 즉시 폐기돼야 함")
        b.join_room(code)
        self.assertTrue(env.run(lambda: "그런 방이 없습니다" in b.notice))


class Resilience(unittest.TestCase):
    def test_full_random_games_under_heavy_packet_loss(self):
        for seed in (1, 2):
            with self.subTest(seed=seed):
                env = Env(self, loss=0.25, seed=seed, ping=0.1, resend=0.15)
                a, b = start_game(self, env)
                rng = random.Random(seed)
                bot = random_bot([a, b], rng)
                done = lambda: a.game.ply >= 40 or (a.game.result and b.game.result)  # noqa: E731
                self.assertTrue(env.run(done, timeout=60, act=bot), f"대국이 진행되지 않음 ply={a.game.ply}/{b.game.ply}")
                # 두 클라이언트가 같은 국면을 보고 있어야 한다 (손실된 수는 sync 로 복구됨)
                if not (a.game.result and b.game.result):
                    # 40수가 넘도록 안 끝나면 한쪽이 기권. 남은 사람은 서버에 기록된 모든 수를 받은 채로 결과를 봐야 한다
                    room = env.lobby.rooms[a.code]
                    a.leave()
                    self.assertTrue(env.run(lambda: b.phase == "finished", timeout=15))
                    self.assertIn("상대가 나가서 승리", b.game.result)
                    self.assertTrue(env.run(lambda: b.game.ply == len(room.moves), timeout=15),
                                    f"B 는 {b.game.ply}수, 서버 기록은 {len(room.moves)}수")
                    replay = game.Position.initial()  # 서버 기록을 규칙 엔진으로 처음부터 재생한 국면과 같아야 함
                    for uci in room.moves:
                        replay = replay.make_move(replay.find_move(uci))
                    self.assertEqual(b.game.pos.board, replay.board)
                else:
                    self.assertEqual(a.game.winner, b.game.winner)
                    self.assertTrue(env.run(lambda: a.game.ply == b.game.ply, timeout=15), f"{a.game.ply} != {b.game.ply}")
                    self.assertEqual(a.game.pos.board, b.game.pos.board)
                    a.leave()
                b.leave()
                self.assertTrue(env.run(env.empty, timeout=15), "손실 속에서도 방이 정리돼야 함")

    def test_short_outage_is_forgiven_and_game_continues(self):
        env = Env(self)
        a, b = start_game(self, env)
        white, black = (a, b) if a.game.role == "white" else (b, a)
        self.assertTrue(white.play(white.game.pos.find_move("e2e4")))
        self.assertTrue(env.run(lambda: black.game.ply == 1))
        black.link._send = lambda obj: None  # 흑의 인터넷이 끊김 (보내지 못함)
        self.assertTrue(env.run(lambda: white.opp_connected is False, timeout=6), "상대 끊김 표시가 떠야 함")
        self.assertIsNotNone(white.grace)
        self.assertIn("상대 연결 끊김", white.status_text())
        self.assertTrue(env.run(lambda: black.online is False, timeout=6), "끊긴 쪽도 서버 무응답을 알아야 함")
        del black.link._send  # 복구
        self.assertTrue(env.run(lambda: white.opp_connected and black.online, timeout=6), "복귀가 반영돼야 함")
        self.assertEqual(white.phase, "playing")
        self.assertTrue(black.play(black.game.pos.find_move("e7e5")))  # 대국 계속
        self.assertTrue(env.run(lambda: white.game.ply == 2))

    def test_long_outage_forfeits_and_returning_player_sees_the_result(self):
        env = Env(self)
        a, b = start_game(self, env)
        white, black = (a, b) if a.game.role == "white" else (b, a)
        black.link._send = lambda obj: None  # 흑이 사라짐
        self.assertTrue(env.run(lambda: white.phase == "finished", timeout=10), "60초(테스트에선 3초) 뒤 기권승")
        self.assertIn("상대의 연결이 끊겨 승리", white.game.result)
        del black.link._send  # 흑이 뒤늦게 돌아옴
        self.assertTrue(env.run(lambda: black.phase == "finished", timeout=6))
        self.assertIn("연결이 끊겨 패배", black.game.result)
        a.leave()
        b.leave()
        self.assertTrue(env.run(env.empty))

    def test_socket_address_change_keeps_the_seat(self):
        env = Env(self)
        a, b = start_game(self, env)
        white, black = (a, b) if a.game.role == "white" else (b, a)
        old = black.link.sock
        black.link.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # NAT 가 포트를 바꾼 것과 같음
        black.link.sock.settimeout(0.2)
        old.close()
        self.assertTrue(white.play(white.game.pos.find_move("e2e4")))
        self.assertTrue(env.run(lambda: black.game.ply == 1, timeout=6), "새 주소로도 상대 수가 와야 함")
        self.assertTrue(black.play(black.game.pos.find_move("e7e5")))
        self.assertTrue(env.run(lambda: white.game.ply == 2, timeout=6), "새 주소에서 보낸 수가 반영돼야 함")

    def test_vanished_host_room_is_closed_and_host_is_told_on_return(self):
        env = Env(self)
        a = env.client("에이")
        a.create_room()
        self.assertTrue(env.run(lambda: a.phase == "waiting"))
        a.link._send = lambda obj: None  # 방장이 사라짐 (프로그램은 살아 있음)
        self.assertTrue(env.run(lambda: not env.lobby.rooms, timeout=12), "방장이 사라지면 대기 방이 폐기돼야 함")
        del a.link._send
        self.assertTrue(env.run(lambda: a.phase == "lobby", timeout=6))
        self.assertIn("방장 응답이 없어 방이 닫혔습니다", a.notice)  # 서버가 폐기하면서 직접 알려 준 이유

    def test_finished_room_expires_even_if_nobody_leaves(self):
        env = Env(self)
        a, b = start_game(self, env)
        sides = {a.game.role: a, b.game.role: b}
        for i, uci in enumerate(SCHOLARS_MATE):
            mover = sides["white" if i % 2 == 0 else "black"]
            self.assertTrue(env.run(lambda: mover.game.my_turn and mover.game.ply == i))
            self.assertTrue(mover.play(mover.game.pos.find_move(uci)))
        self.assertTrue(env.run(lambda: a.game.result and b.game.result))
        # 결과 화면에 그대로 머물러도 끝난 방은 (테스트에선 3초 뒤) 폐기되고 양쪽이 안내를 받는다
        self.assertTrue(env.run(lambda: a.phase == "lobby" and b.phase == "lobby", timeout=10))
        self.assertIn("방이 닫혔습니다", a.notice)
        self.assertTrue(env.run(env.empty))


class CliSmoke(unittest.TestCase):
    """터미널 화면(cli.py)을 스크립트 입력으로 끝까지 돌려 본다."""

    def make_cli(self, env, answers, play_until=10):
        lines = []
        menu = iter(answers)
        holder = {}

        def fake_input(prompt):
            c = holder["cli"]
            if "선택 >" in prompt:
                return next(menu, "q")
            if "새 닉네임" in prompt:
                return "철수"
            if "비공개" in prompt:
                return "n"
            if "방 코드" in prompt:
                return "zzzz"
            if "번호를 고르세요" in prompt:
                return ""
            if "정말 나가시겠습니까" in prompt:
                return "y"
            if "엔터를 누르면" in prompt:
                return ""
            if "내 차례" in prompt:
                g = c.s.game
                if g.ply >= play_until:
                    return "quit"
                if not holder.get("listed"):  # 'moves' 명령도 한 번 써 본다 (같은 차례에 반복하지 않도록 한 번만)
                    holder["listed"] = True
                    return "moves"
                return self.pick(g)
            raise AssertionError(f"예상 못 한 입력 요청: {prompt!r}")

        session = env.client("임시")
        holder["cli"] = cli.Cli(session, "테스트서버", input_fn=fake_input, out=lines.append, sleep=time.sleep)
        return holder["cli"], lines

    @staticmethod
    def pick(g):
        return move_to_uci(random.Random(g.ply).choice(g.pos.legal_moves()))

    def test_create_room_play_and_resign_then_quit(self):
        env = Env(self)
        joiner = env.client("비")
        stop = threading.Event()

        def joiner_loop():  # 다른 사람 역할: 목록에서 방을 찾아 입장하고 무작위로 둔다
            rng, last = random.Random(7), 0.0
            while not stop.is_set():
                joiner.poll()
                if joiner.phase == "lobby" and time.monotonic() - last > 0.3:
                    last = time.monotonic()
                    if joiner.rooms:
                        joiner.join_room(joiner.rooms[0]["code"])
                        joiner.rooms = []
                    else:
                        joiner.refresh_rooms()
                elif joiner.phase == "playing" and joiner.game and joiner.game.my_turn:
                    joiner.play(rng.choice(joiner.game.pos.legal_moves()))
                time.sleep(0.02)

        thread = threading.Thread(target=joiner_loop, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(stop.set)
        c, lines = self.make_cli(env, ["4", "1", "q"])
        c.run()
        text = "\n".join(lines)
        for expected in ("방 만들기", "방 코드:", "상대를 기다리는 중", "내 색:", "상대: 비", "종료합니다"):
            self.assertIn(expected, text)
        self.assertIn("닉네임: 철수", text)
        self.assertEqual(c.s.nick, "철수")
        self.assertEqual(c.s.phase, "lobby")
        # 상대(joiner)는 기권승을 확인하고, 서버에는 방이 남지 않아야 한다
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and joiner.phase != "finished":
            time.sleep(0.05)
        self.assertEqual(joiner.phase, "finished")
        self.assertIn("상대가 나가서 승리", joiner.game.result)
        stop.set()
        thread.join(2)
        joiner.leave()
        self.assertTrue(env.run(env.empty, timeout=8))

    def test_wrong_code_and_empty_list_and_eof(self):
        env = Env(self)
        c, lines = self.make_cli(env, ["2", "3", "q"])
        c.run()
        text = "\n".join(lines)
        self.assertIn("대기 중인 방이 없습니다", text)
        self.assertIn("그런 방이 없습니다", text)
        self.assertEqual(c.s.phase, "lobby")

    def test_eof_at_menu_exits_cleanly(self):
        env = Env(self)
        session = env.client("임시")

        def eof(prompt):
            raise EOFError

        lines = []
        cli.Cli(session, "테스트서버", input_fn=eof, out=lines.append).run()
        self.assertIn("종료합니다", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
