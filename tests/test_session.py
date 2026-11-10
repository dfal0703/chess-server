"""game.py 단위 테스트: 좌표 변환, GameState, Session 상태 머신 (가짜 통신 계층, 소켓 없음).

실행 (저장소 루트에서):  python3 -m unittest discover -s tests -v
"""
import os
import queue
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "client"))
sys.dont_write_bytecode = True

from game import GameState, Session, square_at, square_origin  # noqa: E402

SCHOLARS_MATE = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]


class FakeLink:
    """net.Link 대신 쓰는 가짜. 호출 기록을 남기고 events 큐에 원하는 이벤트를 넣을 수 있다."""

    def __init__(self):
        self.events = queue.Queue()
        self.calls = []
        self.ply = 0

    def list_rooms(self):
        self.calls.append(("list",))

    def create(self, nick, private=False):
        self.calls.append(("create", nick, private))

    def join(self, code, nick):
        self.calls.append(("join", code, nick))

    def leave(self):
        self.calls.append(("leave",))

    def send_move(self, uci):
        self.calls.append(("move", uci))

    def finish(self, result):
        self.calls.append(("finish", result))

    def set_ply(self, ply):
        self.ply = ply

    def push(self, *event):
        self.events.put(event)

    def called(self, name):
        return [c for c in self.calls if c[0] == name]


def status(state="playing", **kw):
    base = {"type": "status", "state": state, "code": "AB12", "private": False, "color": None, "opp_nick": "상대",
            "opp_connected": True, "grace": None, "ply": 0, "winner": None, "reason": None}
    base.update(kw)
    return base


class Geometry(unittest.TestCase):
    def test_round_trip_and_orientation(self):
        for white_view in (True, False):
            for sq in range(64):
                x, y = square_origin(sq, white_view, 64, 22)
                self.assertEqual(square_at(x + 1, y + 1, white_view, 64, 22), sq)
                self.assertEqual(square_at(x + 63.9, y + 63.9, white_view, 64, 22), sq)
        self.assertEqual(square_origin(0, True, 64, 22), (22, 22 + 7 * 64))    # 백 시점: a1 은 왼쪽 아래
        self.assertEqual(square_origin(63, True, 64, 22), (22 + 7 * 64, 22))   # h8 은 오른쪽 위
        self.assertEqual(square_origin(0, False, 64, 22), (22 + 7 * 64, 22))   # 흑 시점: a1 은 오른쪽 위

    def test_outside_the_board_is_none(self):
        for x, y in [(0, 0), (21, 100), (100, 21), (22 + 8 * 64, 100), (100, 22 + 8 * 64), (-5, 300)]:
            self.assertIsNone(square_at(x, y, True, 64, 22))


class GameStateRules(unittest.TestCase):
    def play_all(self, game, moves):
        for uci in moves:
            self.assertTrue(game.apply_uci(uci), uci)

    def test_checkmate_sets_result_and_reports_flag(self):
        g = GameState("white")
        self.play_all(g, SCHOLARS_MATE)
        self.assertEqual((g.winner, g.ply, g.ended_by_rules, g.my_turn), ("white", 7, True, False))
        self.assertTrue(g.result.startswith("체크메이트"))
        self.assertEqual(g.last_uci, "h5f7")
        self.assertFalse(g.apply_uci("e8e7"))  # 끝난 뒤에는 더 못 둔다

    def test_illegal_moves_are_ignored(self):
        g = GameState("white")
        for bad in ("e2e5", "zz", "", "e7e5"):
            self.assertFalse(g.apply_uci(bad), bad)
        self.assertEqual(g.ply, 0)

    def test_server_ended_game_still_accepts_late_moves(self):
        g = GameState("black")
        self.play_all(g, ["e2e4"])
        self.assertTrue(g.end_by_server("black", "left"))
        self.assertIn("상대가 나가서 승리", g.result)
        self.assertFalse(g.ended_by_rules)  # 서버가 끝낸 것이므로 규칙 종료가 아님 (보고하지 않음)
        self.assertFalse(g.my_turn)
        self.assertTrue(g.apply_uci("e7e5"))  # 늦게 도착한 수는 화면에 반영
        self.assertEqual(g.ply, 2)
        self.assertIn("상대가 나가서 승리", g.result)  # 결과 문구는 그대로
        self.assertFalse(g.end_by_server("white", "timeout"))  # 이미 결과가 있으면 덮어쓰지 않음

    def test_result_text_depends_on_who_won(self):
        for winner, reason, expect in [("white", "left", "상대가 나가서 승리"), ("black", "left", "패배"),
                                       ("white", "timeout", "상대의 연결이 끊겨 승리"), ("black", "timeout", "연결이 끊겨 패배")]:
            g = GameState("white")
            g.end_by_server(winner, reason)
            self.assertIn(expect, g.result)


class SessionMachine(unittest.TestCase):
    def setUp(self):
        self.link = FakeLink()
        self.s = Session(self.link, "철수")

    def poll(self):
        return self.s.poll()

    def start(self, color="white"):
        self.s.create_room(private=False)
        self.link.push("status", status("waiting"))
        self.poll()
        self.link.push("status", status("playing", color=color))
        return self.poll()

    def test_create_wait_start(self):
        self.s.create_room(private=True)
        self.assertEqual((self.s.phase, self.link.called("create")), ("connecting", [("create", "철수", True)]))
        self.link.push("status", status("waiting", private=True))
        self.assertEqual(self.poll(), [("phase", "waiting")])
        self.assertEqual((self.s.code, self.s.private), ("AB12", True))
        self.link.push("status", status("playing", color="black"))
        self.assertEqual(self.poll(), [("phase", "playing")])
        self.assertEqual((self.s.game.role, self.s.opp_nick), ("black", "상대"))
        self.assertEqual(self.link.ply, 0)

    def test_join_uppercases_and_strips_code(self):
        self.s.join_room(" ab12 ")
        self.assertEqual(self.link.called("join"), [("join", "AB12", "철수")])

    def test_errors_while_connecting_return_to_lobby_with_message(self):
        self.s.join_room("ZZZZ")
        self.link.push("error", "no_room")
        events = self.poll()
        self.assertIn(("error", "no_room"), events)
        self.assertIn(("phase", "lobby"), events)
        self.assertIn("그런 방이 없습니다", self.s.notice)
        self.assertEqual(self.s.phase, "lobby")

    def test_my_move_is_sent_and_reported_once_when_it_mates(self):
        self.start("white")
        for i, uci in enumerate(SCHOLARS_MATE):
            if i % 2 == 0:  # 내 수
                self.assertTrue(self.s.play(self.s.game.pos.find_move(uci)), uci)
            else:  # 상대의 수
                self.link.push("opponent_move", uci, i + 1)
                self.assertIn(("moved",), self.poll())
        self.assertEqual([c[1] for c in self.link.called("move")], ["e2e4", "d1h5", "f1c4", "h5f7"])
        self.assertEqual(self.link.called("finish"), [("finish", "white")])  # 체크메이트는 한 번만 보고
        self.assertEqual(self.link.ply, 7)
        self.assertFalse(self.s.play(self.s.game.pos.find_move("e7e5") or (0, 0)))

    def test_opponent_mating_move_is_also_reported(self):
        self.start("black")
        for i, uci in enumerate(["f2f3", "e7e5", "g2g4", "d8h4"]):
            if i % 2 == 0:
                self.link.push("opponent_move", uci, i + 1)
                self.poll()
            else:
                self.assertTrue(self.s.play(self.s.game.pos.find_move(uci)))
        self.assertEqual(self.link.called("finish"), [("finish", "black")])
        self.assertEqual(self.s.game.winner, "black")

    def test_cannot_play_out_of_turn_or_before_start(self):
        self.s.create_room()
        self.assertFalse(self.s.play((12, 28)))
        self.start("black")  # 흑은 백이 먼저 둘 때까지 둘 수 없다
        self.assertFalse(self.s.play(self.s.game.pos.find_move("e7e5") or (0, 0)))
        self.assertEqual(self.link.called("move"), [])

    def test_duplicate_gap_and_sync_handling(self):
        self.start("black")
        self.link.push("opponent_move", "e2e4", 1)
        self.poll()
        self.link.push("opponent_move", "e2e4", 1)  # 중복
        self.assertEqual(self.poll(), [])
        self.assertEqual(self.s.game.ply, 1)
        self.assertTrue(self.s.play(self.s.game.pos.find_move("e7e5")))
        self.link.push("opponent_move", "g1f3", 4)  # 3번째 수를 못 받은 채 4번째가 먼저 옴 -> 보류
        self.assertEqual(self.poll(), [])
        self.assertEqual(self.s.game.ply, 2)
        self.link.push("sync", 2, ["d2d4"])  # 하트비트의 sync 가 빠진 수를 채움
        self.assertIn(("moved",), self.poll())
        self.assertEqual((self.s.game.ply, self.link.ply), (3, 3))
        self.link.push("sync", 0, ["e2e4", "e7e5", "d2d4"])  # 이미 아는 수만 있는 sync 는 아무 일도 없음
        self.assertEqual(self.poll(), [])

    def test_server_ends_game_when_opponent_leaves_or_times_out(self):
        self.start("white")
        self.link.push("status", status("finished", color="white", winner="white", reason="left", opp_connected=False))
        events = self.poll()
        self.assertEqual((self.s.phase, self.s.game.winner), ("finished", "white"))
        self.assertIn("상대가 나가서 승리", self.s.game.result)
        self.assertIn(("phase", "finished"), events)
        self.assertEqual(self.link.called("finish"), [])  # 서버가 끝낸 대국은 다시 보고하지 않는다

    def test_closed_returns_to_lobby_once_with_reason(self):
        self.start("white")
        self.link.push("status", {"type": "status", "state": "closed", "code": "AB12", "reason": "finished_ttl"})
        events = self.poll()
        self.assertEqual((self.s.phase, self.s.game), ("lobby", None))
        self.assertIn(("phase", "lobby"), events)
        self.assertIn(("notice", "대국이 끝난 지 오래되어 방이 닫혔습니다."), events)
        self.link.push("status", {"type": "status", "state": "closed", "reason": "gone"})
        self.assertEqual(self.poll(), [])  # 로비에서 늦게 온 closed 는 무시

    def test_stale_status_after_leaving_is_ignored(self):
        self.start("white")
        self.s.leave()
        self.assertEqual((self.s.phase, self.link.called("leave")), ("lobby", [("leave",)]))
        self.link.push("status", status("playing", color="white"))
        self.assertEqual(self.poll(), [])
        self.assertIsNone(self.s.game)
        self.s.leave()  # 로비에서 또 불러도 서버에 보내지 않는다
        self.assertEqual(len(self.link.called("leave")), 1)

    def test_state_mismatch_rebuilds_from_server(self):
        self.start("white")
        self.assertTrue(self.s.play(self.s.game.pos.find_move("e2e4")))
        self.link.push("error", "not_your_turn")
        events = self.poll()
        self.assertEqual((self.s.game.ply, self.link.ply), (0, 0))  # 처음부터 다시 맞춘다
        self.assertIn(("moved",), events)
        self.link.push("sync", 0, ["e2e4"])  # 서버 기록으로 복구
        self.poll()
        self.assertEqual(self.s.game.ply, 1)

    def test_net_flag_and_status_text(self):
        self.s.create_room()
        self.assertEqual(self.s.status_text(), "서버에 연결하는 중...")
        self.link.push("status", status("waiting"))
        self.poll()
        self.assertIn("방 코드 AB12", self.s.status_text())
        self.link.push("status", status("playing", color="white"))
        self.poll()
        self.assertEqual(self.s.status_text(), "내 차례")
        self.link.push("status", status("playing", color="white", opp_connected=False, grace=42))
        self.poll()
        self.assertIn("상대 연결 끊김 - 42초 안에 돌아오지 않으면 승리", self.s.status_text())
        self.link.push("net", False)
        self.assertEqual(self.poll(), [("net", False)])
        self.assertTrue(self.s.status_text().startswith("서버 응답이 없습니다"))
        self.link.push("net", True)
        self.poll()
        self.assertTrue(self.s.online)

    def test_rooms_event_updates_list(self):
        rooms = [{"code": "AB12", "host": "철수", "age": 3}]
        self.link.push("rooms", rooms)
        self.assertEqual(self.poll(), [("rooms", rooms)])
        self.assertEqual(self.s.rooms, rooms)


if __name__ == "__main__":
    unittest.main()
