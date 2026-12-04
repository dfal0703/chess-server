"""chess_server.py 테스트.   실행:  cd server && python3 -m unittest -v

Lobby 는 시간을 now 인자로 받으므로 실제로 기다리지 않고 시간을 건너뛰며 방 폐기 규칙을 검증한다.
"""
import io
import json
import random
import socket
import threading
import time
import unittest
from unittest import mock

from chess_server import CODE_ALPHABET, Lobby, Settings, Throttle, serve

TA, TB, TC = "a" * 16, "b" * 16, "c" * 16
A, B, C = ("10.0.0.1", 5001), ("10.0.0.2", 5002), ("10.0.0.3", 5003)


def of(out, addr=None, type_=None):
    """응답 목록에서 (주소, 종류)에 맞는 메시지만 골라낸다."""
    return [m for a, m in out if (addr is None or a == addr) and (type_ is None or m.get("type") == type_)]


class Base(unittest.TestCase):
    def setUp(self):
        self.s = Settings()
        self.lobby = Lobby(self.s, rng=random.Random(1), log=lambda text: None)

    def tearDown(self):
        check_invariants(self, self.lobby)

    def send(self, msg, addr, now):
        return self.lobby.handle(msg, addr, now)

    def create(self, token=TA, addr=A, now=0.0, **extra):
        out = self.send(dict(type="create", token=token, nick="에이", **extra), addr, now)
        return of(out, addr, "status")[0]

    def join(self, code, token=TB, addr=B, now=0.0):
        return self.send({"type": "join_room", "token": token, "code": code, "nick": "비"}, addr, now)

    def start_game(self):
        """A 가 방을 만들고 B 가 입장. 색이 무작위라서 (백, 흑) 의 (토큰, 주소) 를 돌려준다."""
        code = self.create()["code"]
        out = self.join(code)
        color_a = of(out, A, "status")[0]["color"]
        white, black = ((TA, A), (TB, B)) if color_a == "white" else ((TB, B), (TA, A))
        self.code = code
        return white, black

    def ping(self, token, addr, now, ply=0):
        return self.send({"type": "ping", "token": token, "ply": ply}, addr, now)

    def move(self, token, addr, uci, seq, now):
        return self.send({"type": "move", "token": token, "move": uci, "seq": seq}, addr, now)


def check_invariants(test, lobby):
    """방/토큰 장부가 항상 서로 맞아야 한다 (정리 누수 검사)."""
    for code, room in lobby.rooms.items():
        test.assertEqual(code, room.code)
        test.assertIn(len(room.players), (1, 2))
        if room.state == "waiting":
            test.assertEqual(len(room.players), 1)
        if room.state == "playing":
            test.assertEqual(len(room.players), 2)
            test.assertEqual({p.color for p in room.players}, {"white", "black"})
        if room.state == "finished":
            test.assertIsNotNone(room.finished_at)
        for p in room.players:
            if p.left:
                test.assertNotIn(p.token, lobby.tokens)
            else:
                test.assertEqual(lobby.tokens.get(p.token), (room, p))
    for token, (room, p) in lobby.tokens.items():
        test.assertIs(lobby.rooms.get(room.code), room)
        test.assertIn(p, room.players)
        test.assertFalse(p.left)


class RoomBasics(Base):
    def test_create_and_list(self):
        st = self.create(now=0)
        self.assertEqual(st["state"], "waiting")
        self.assertEqual(len(st["code"]), 4)
        self.assertTrue(set(st["code"]) <= set(CODE_ALPHABET))
        self.assertIsNone(st["color"])
        rooms = of(self.send({"type": "list"}, C, 1), C, "rooms")[0]["rooms"]
        self.assertEqual([r["code"] for r in rooms], [st["code"]])
        self.assertEqual(rooms[0]["host"], "에이")

    def test_private_room_not_listed_but_joinable(self):
        st = self.create(private=True)
        self.assertTrue(st["private"])
        self.assertEqual(of(self.send({"type": "list"}, C, 1), C, "rooms")[0]["rooms"], [])
        out = self.join(st["code"])
        self.assertEqual(of(out, B, "status")[0]["state"], "playing")

    def test_nick_is_sanitized(self):
        for given, expect in [("  긴이름이아주아주아주길다길다  ", "긴이름이아주아주아주길다길"[:12]),
                              ("a\x00b\nc", "abc"), ("", "손님"), (None, "손님"), (123, "손님")]:
            lobby = Lobby(Settings(), log=lambda t: None)
            out = lobby.handle({"type": "create", "token": TA, "nick": given}, A, 0)
            lobby.handle({"type": "join_room", "token": TB, "code": of(out, A, "status")[0]["code"], "nick": "x"}, B, 1)
            st = of(lobby.handle({"type": "ping", "token": TB, "ply": 0}, B, 2), B, "status")[0]
            self.assertEqual(st["opp_nick"], expect)

    def test_join_starts_game_with_random_colors(self):
        code = self.create()["code"]
        out = self.join(code.lower())  # 코드는 대소문자 구분 없음
        sa, sb = of(out, A, "status")[0], of(out, B, "status")[0]
        self.assertEqual({sa["color"], sb["color"]}, {"white", "black"})
        self.assertEqual((sa["state"], sb["state"]), ("playing", "playing"))
        self.assertEqual((sa["opp_nick"], sb["opp_nick"]), ("비", "에이"))
        self.assertEqual(of(self.send({"type": "list"}, C, 2), C, "rooms")[0]["rooms"], [])

    def test_colors_vary_between_rooms(self):
        seen = set()
        for i in range(20):
            lobby = Lobby(Settings(), rng=random.Random(i), log=lambda t: None)
            code = of(lobby.handle({"type": "create", "token": TA}, A, 0), A, "status")[0]["code"]
            out = lobby.handle({"type": "join_room", "token": TB, "code": code}, B, 1)
            seen.add(of(out, A, "status")[0]["color"])
        self.assertEqual(seen, {"white", "black"})

    def test_join_errors(self):
        code = self.create()["code"]
        self.assertEqual(of(self.join("ZZZZ"), B, "error")[0]["reason"], "no_room")
        self.join(code)
        self.assertEqual(of(self.join(code, token=TC, addr=C, now=2), C, "error")[0]["reason"], "room_full")

    def test_idempotent_create_and_join(self):
        st1 = self.create(now=0)
        st2 = self.create(now=1)  # 같은 token 의 재전송
        self.assertEqual(st1["code"], st2["code"])
        self.assertEqual(len(self.lobby.rooms), 1)
        self.join(st1["code"])
        again = of(self.join(st1["code"], now=2), B, "status")[0]  # 재전송 -> 같은 상태
        self.assertEqual(again["state"], "playing")
        self.assertEqual(len(self.lobby.rooms[st1["code"]].players), 2)

    def test_token_cannot_be_in_two_rooms(self):
        self.create(token=TA, addr=A)
        other = self.create(token=TC, addr=C)["code"]
        out = self.send({"type": "join_room", "token": TA, "code": other}, A, 1)
        self.assertEqual(of(out, A, "error")[0]["reason"], "already_in_room")

    def test_old_v1_client_gets_clear_error(self):
        out = self.send({"type": "join"}, A, 0)
        self.assertEqual(of(out, A, "error")[0]["reason"], "old_client")


class Moves(Base):
    def test_move_flow(self):
        (wt, wa), (bt, ba) = self.start_game()
        out = self.move(wt, wa, "e2e4", 1, 2)
        self.assertEqual(of(out, wa, "ack"), [{"type": "ack", "seq": 1}])
        self.assertEqual(of(out, ba, "opponent_move"), [{"type": "opponent_move", "move": "e2e4", "ply": 1}])
        out = self.move(bt, ba, "e7e5", 1, 3)
        self.assertEqual(of(out, wa, "opponent_move")[0]["ply"], 2)

    def test_duplicate_move_is_acked_but_not_forwarded_again(self):
        (wt, wa), (bt, ba) = self.start_game()
        self.move(wt, wa, "e2e4", 1, 2)
        out = self.move(wt, wa, "e2e4", 1, 3)  # ack 가 유실돼 재전송된 경우
        self.assertEqual(of(out, wa, "ack"), [{"type": "ack", "seq": 1}])
        self.assertEqual(of(out, ba, "opponent_move"), [])
        self.assertEqual(self.lobby.rooms[self.code].moves, ["e2e4"])

    def test_out_of_turn_and_bad_moves_are_rejected(self):
        (wt, wa), (bt, ba) = self.start_game()
        out = self.move(bt, ba, "e7e5", 1, 2)  # 흑이 먼저
        self.assertEqual(of(out, ba, "error")[0]["reason"], "not_your_turn")
        self.move(wt, wa, "e2e4", 1, 3)
        out = self.move(wt, wa, "d2d4", 2, 4)  # 백이 연속으로
        self.assertEqual(of(out, wa, "error")[0]["reason"], "not_your_turn")
        for bad in ["e2", "e2e9", "xx", "", 5, None, "e2e4q1"]:
            out = self.send({"type": "move", "token": bt, "move": bad, "seq": 1}, ba, 5)
            self.assertEqual(of(out, ba, "error")[0]["reason"], "bad_request", bad)
        self.assertEqual(self.lobby.rooms[self.code].moves, ["e2e4"])

    def test_cannot_move_while_waiting(self):
        self.create()
        out = self.move(TA, A, "e2e4", 1, 1)
        self.assertEqual(of(out, A, "error")[0]["reason"], "not_playing")

    def test_ping_syncs_a_client_that_missed_a_move(self):
        (wt, wa), (bt, ba) = self.start_game()
        self.move(wt, wa, "e2e4", 1, 2)  # 흑은 opponent_move 를 못 받았다고 가정
        out = self.ping(bt, ba, 3, ply=0)
        self.assertEqual(of(out, ba, "sync"), [{"type": "sync", "from": 0, "moves": ["e2e4"]}])
        self.assertEqual(of(out, ba, "status")[0]["ply"], 1)
        self.assertEqual(of(self.ping(bt, ba, 4, ply=1), ba, "sync"), [])


class Disconnects(Base):
    def test_silent_opponent_is_flagged_then_returns(self):
        (wt, wa), (bt, ba) = self.start_game()
        self.ping(bt, ba, 5)
        self.ping(bt, ba, 10)
        out = self.lobby.tick(12)  # 백이 10초 넘게 조용함
        st = of(out, ba, "status")[0]
        self.assertFalse(st["opp_connected"])
        self.assertEqual(st["grace"], 48)
        self.assertEqual(self.lobby.tick(13), [])  # 같은 알림을 반복하지 않는다
        st = of(self.ping(bt, ba, 30), ba, "status")[0]
        self.assertEqual((st["opp_connected"], st["grace"]), (False, 30))
        out = self.ping(wt, wa, 40)  # 백이 돌아옴 -> 흑에게 즉시 알림
        self.assertTrue(of(out, ba, "status")[0]["opp_connected"])
        self.assertEqual(self.lobby.rooms[self.code].state, "playing")

    def test_address_roaming_keeps_the_seat(self):
        (wt, wa), (bt, ba) = self.start_game()
        new_addr = ("10.0.0.9", 7777)  # NAT 가 포트를 바꾼 경우
        self.ping(wt, new_addr, 5)
        out = self.move(wt, new_addr, "e2e4", 1, 6)
        self.assertEqual(of(out, new_addr, "ack"), [{"type": "ack", "seq": 1}])
        out = self.move(bt, ba, "e7e5", 1, 7)
        self.assertEqual(len(of(out, new_addr, "opponent_move")), 1)  # 새 주소로 전달됨
        self.assertEqual(of(out, wa, "opponent_move"), [])

    def test_forfeit_after_timeout_then_cleanup(self):
        (wt, wa), (bt, ba) = self.start_game()
        for t in (10, 20, 30, 40, 50, 60):
            self.ping(bt, ba, t)
        out = self.lobby.tick(61)  # 백이 60초 넘게 조용함 -> 흑 승리
        st = of(out, ba, "status")[0]
        self.assertEqual((st["state"], st["winner"], st["reason"]), ("finished", st["color"], "timeout"))
        # 백이 뒤늦게 돌아오면 결과를 본다
        st_w = of(self.ping(wt, wa, 63), wa, "status")[0]
        self.assertEqual((st_w["state"], st_w["reason"]), ("finished", "timeout"))
        self.assertNotEqual(st_w["winner"], st_w["color"])
        # 둘 다 나가면 폐기
        self.send({"type": "leave", "token": bt}, ba, 64)
        self.assertIn(self.code, self.lobby.rooms)
        self.send({"type": "leave", "token": wt}, wa, 65)
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))

    def test_both_gone_destroys_room(self):
        self.start_game()
        out = self.lobby.tick(61)  # 둘 다 60초 넘게 조용함
        self.assertEqual({m["reason"] for m in of(out, type_="status")}, {"both_gone"})
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))

    def test_finished_room_with_nobody_left_is_destroyed(self):
        (wt, wa), (bt, ba) = self.start_game()
        for t in (10, 20, 30, 40, 50, 60):
            self.ping(bt, ba, t)
        self.lobby.tick(61)  # 백 기권패, finished
        self.lobby.tick(130)  # 흑도 70초 이상 조용 -> 비어 있음
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))


class LeavingAndFinishing(Base):
    def test_host_leaves_waiting_room(self):
        code = self.create()["code"]
        out = self.send({"type": "leave", "token": TA}, A, 1)
        self.assertEqual(of(out, A, "status")[0]["state"], "closed")
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))
        self.assertEqual(of(self.join(code, now=2), B, "error")[0]["reason"], "no_room")
        self.assertEqual(of(self.send({"type": "list"}, C, 3), C, "rooms")[0]["rooms"], [])

    def test_leave_is_idempotent(self):
        self.create()
        self.send({"type": "leave", "token": TA}, A, 1)
        out = self.send({"type": "leave", "token": TA}, A, 2)  # 재전송
        self.assertEqual(of(out, A, "status")[0]["state"], "closed")

    def test_leaving_mid_game_forfeits_and_cleans_up(self):
        (wt, wa), (bt, ba) = self.start_game()
        out = self.send({"type": "leave", "token": bt}, ba, 5)
        st = of(out, wa, "status")[0]
        self.assertEqual((st["state"], st["reason"], st["winner"]), ("finished", "left", "white"))
        self.assertFalse(st["opp_connected"])
        self.assertEqual(of(self.ping(bt, ba, 6), ba, "status")[0]["state"], "closed")  # 나간 사람의 token 은 무효
        self.assertEqual(of(self.move(bt, ba, "e7e5", 1, 7), ba, "status")[0]["state"], "closed")
        self.assertIn(self.code, self.lobby.rooms)  # 남은 사람이 결과를 볼 수 있게 유지
        self.send({"type": "leave", "token": wt}, wa, 8)
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))

    def test_finished_message_ends_game_for_both(self):
        (wt, wa), (bt, ba) = self.start_game()
        out = self.send({"type": "finished", "token": bt, "result": "white"}, ba, 5)  # 진 쪽의 보고는 바로 확정
        self.assertEqual(of(out, ba, "status")[0]["winner"], "white")
        self.assertEqual(of(out, wa, "status")[0]["state"], "finished")
        # 재전송/상대의 중복 보고는 결과를 바꾸지 않는다
        self.send({"type": "finished", "token": wt, "result": "draw"}, wa, 6)
        self.assertEqual(self.lobby.rooms[self.code].winner, "white")
        self.assertEqual(of(self.move(wt, wa, "e2e4", 1, 7), wa, "error")[0]["reason"], "not_playing")
        out = self.send({"type": "finished", "token": wt, "result": "bogus"}, wa, 8)
        self.assertEqual(of(out, wa, "error")[0]["reason"], "bad_request")

    def test_one_player_cannot_declare_own_win_or_draw(self):
        (wt, wa), (bt, ba) = self.start_game()
        for result in ("white", "draw"):
            out = self.send({"type": "finished", "token": wt, "result": result}, wa, 5)
            self.assertEqual(of(out, wa, "status")[0]["state"], "playing")
            self.assertEqual(of(out, ba), [])
        out = self.send({"type": "finished", "token": bt, "result": "draw"}, ba, 6)  # 두 사람의 보고가 같으면 확정
        self.assertEqual(of(out, ba, "status")[0]["winner"], "draw")

    def test_report_is_void_after_another_move(self):
        (wt, wa), (bt, ba) = self.start_game()
        self.send({"type": "finished", "token": wt, "result": "draw"}, wa, 5)
        self.move(wt, wa, "e2e4", 1, 6)
        out = self.send({"type": "finished", "token": bt, "result": "draw"}, ba, 7)
        self.assertEqual(of(out, ba, "status")[0]["state"], "playing")

    def test_moves_per_room_are_capped(self):
        self.s.max_moves = 2
        (wt, wa), (bt, ba) = self.start_game()
        self.move(wt, wa, "e2e4", 1, 1)
        self.move(bt, ba, "e7e5", 1, 2)
        out = self.move(wt, wa, "g1f3", 2, 3)
        self.assertEqual(of(out, wa, "error")[0]["reason"], "too_many_moves")
        self.assertEqual(len(self.lobby.rooms[self.code].moves), 2)

    def test_finished_room_expires_even_if_players_stay(self):
        (wt, wa), (bt, ba) = self.start_game()
        self.send({"type": "finished", "token": wt, "result": "black"}, wa, 100)
        for t in range(110, 400, 20):  # 결과 화면에 계속 머무는 두 사람
            self.ping(wt, wa, t)
            self.ping(bt, ba, t)
        self.assertEqual(self.lobby.tick(399), [])
        out = self.lobby.tick(401)  # 끝난 지 300초 초과
        self.assertEqual({m["reason"] for m in of(out, type_="status")}, {"finished_ttl"})
        self.assertEqual({a for a, _ in out}, {wa, ba})
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))
        self.assertEqual(of(self.ping(wt, wa, 402), wa, "status")[0]["state"], "closed")


class WaitingRoomExpiry(Base):
    def test_host_away_hides_room_and_blocks_join(self):
        code = self.create(now=0)["code"]
        self.assertEqual(len(of(self.send({"type": "list"}, C, 10), C, "rooms")[0]["rooms"]), 1)
        self.assertEqual(of(self.send({"type": "list"}, C, 16), C, "rooms")[0]["rooms"], [])  # 15초 초과: 숨김
        self.assertEqual(of(self.join(code, now=16), B, "error")[0]["reason"], "host_away")
        self.ping(TA, A, 17)  # 방장이 돌아옴
        self.assertEqual(len(of(self.send({"type": "list"}, C, 18), C, "rooms")[0]["rooms"]), 1)
        self.assertEqual(of(self.join(code, now=18), B, "status")[0]["state"], "playing")

    def test_silent_host_room_is_destroyed_after_ttl(self):
        self.create(now=0)
        self.assertEqual(self.lobby.tick(299), [])
        out = self.lobby.tick(301)
        self.assertEqual(of(out, A, "status")[0]["reason"], "host_timeout")
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))

    def test_active_host_keeps_room_alive(self):
        self.create(now=0)
        for t in range(10, 1000, 10):
            self.ping(TA, A, t)
            self.lobby.tick(t)
        self.assertEqual(len(self.lobby.rooms), 1)

    def test_max_room_age(self):
        (wt, wa), (bt, ba) = self.start_game()
        t = 0
        while t < self.s.max_room_age:  # 둘 다 계속 접속해 있어도 오래된 방은 폐기
            t += 30
            self.ping(wt, wa, t)
            self.ping(bt, ba, t)
            self.lobby.tick(t)
        self.lobby.tick(t + 1)
        self.assertEqual((self.lobby.rooms, self.lobby.tokens), ({}, {}))


class Limits(Base):
    def test_room_caps(self):
        self.s.max_rooms, self.s.max_rooms_per_ip = 3, 2
        for i, ip in enumerate(["1.1.1.1", "1.1.1.1"]):
            self.assertEqual(self.create(token=f"t{i:015d}", addr=(ip, 1000 + i))["state"], "waiting")
        out = self.send({"type": "create", "token": "z" * 16}, ("1.1.1.1", 2000), 1)
        self.assertEqual(of(out, type_="error")[0]["reason"], "too_many_rooms")
        self.assertEqual(self.create(token="y" * 16, addr=("2.2.2.2", 1))["state"], "waiting")
        out = self.send({"type": "create", "token": "x" * 16}, ("3.3.3.3", 1), 1)
        self.assertEqual(of(out, type_="error")[0]["reason"], "server_full")

    def test_list_is_capped_newest_first_and_rate_limited(self):
        self.s.max_rooms_per_ip = 100
        for i in range(15):
            self.create(token=f"t{i:015d}", addr=(f"5.5.5.{i}", 1), now=float(i))
        rooms = of(self.send({"type": "list"}, C, 15), C, "rooms")[0]["rooms"]
        self.assertEqual(len(rooms), self.s.list_max)
        self.assertEqual([r["age"] for r in rooms], sorted(r["age"] for r in rooms))  # 최신(age 작은) 순
        self.assertEqual(self.send({"type": "list"}, C, 15.1), [])  # 너무 잦은 요청은 무시
        self.assertEqual(len(of(self.send({"type": "list"}, C, 16), C, "rooms")), 1)

    def test_list_limit_counts_by_ip_not_port(self):
        self.send({"type": "list"}, C, 0)
        self.assertEqual(self.send({"type": "list"}, (C[0], C[1] + 1), 0.1), [])

    def test_throttle_limits_one_ip_and_forgets_quiet_ones(self):
        t = Throttle(self.s)
        self.assertEqual(sum(t.allow("9.9.9.9", 0.0) for _ in range(200)), self.s.packet_burst)
        self.assertTrue(t.allow("8.8.8.8", 0.0))  # 다른 IP 는 영향이 없다
        self.assertEqual(sum(t.allow("9.9.9.9", 1.0) for _ in range(200)), int(self.s.packet_rate))
        t.prune(1.0 + self.s.ip_forget_after)
        self.assertEqual(t.buckets, {})
        self.s.max_tracked_ips = 1
        self.assertTrue(t.allow("1.1.1.1", 20.0))
        self.assertFalse(t.allow("2.2.2.2", 20.0))  # 장부가 가득 차면 처음 보는 IP 는 버린다

    def test_join_guessing_is_throttled(self):
        code = self.create(private=True, now=0)["code"]
        for i in range(self.s.max_join_fails):
            out = self.send({"type": "join_room", "token": f"g{i:015d}", "code": "ZZZZ"}, B, 1)
            self.assertEqual(of(out, B, "error")[0]["reason"], "no_room")
        out = self.send({"type": "join_room", "token": "h" * 16, "code": code}, B, 2)  # 맞는 코드도 잠시 막힘
        self.assertEqual(of(out, B, "error")[0]["reason"], "slow_down")
        self.lobby.tick(62)  # 1분 뒤 해제
        self.ping(TA, A, 62)
        out = self.send({"type": "join_room", "token": "h" * 16, "code": code}, B, 63)
        self.assertEqual(of(out, B, "status")[0]["state"], "playing")

    def test_bookkeeping_is_pruned(self):
        self.send({"type": "list"}, C, 0)
        self.send({"type": "join_room", "token": "g" * 16, "code": "ZZZZ"}, C, 0)
        self.assertTrue(self.lobby.last_list and self.lobby.join_fails)
        self.lobby.tick(100)
        self.assertEqual((self.lobby.last_list, self.lobby.join_fails), ({}, {}))


class Malformed(Base):
    def test_garbage_never_raises_and_never_changes_state(self):
        junk = [None, [], "x", 5, {}, {"type": 5}, {"type": None}, {"type": "ping"}, {"type": "ping", "token": 5},
                {"type": "ping", "token": "short"}, {"type": "ping", "token": "!" * 16}, {"type": "create"},
                {"type": "move", "token": TA, "move": "e2e4", "seq": True}, {"type": "move", "token": TA, "seq": 1},
                {"type": "join_room", "token": TA, "code": None}, {"type": "join_room", "token": TA, "code": ["A"]},
                {"type": "finished", "token": TA}, {"type": "leave", "token": TA}, {"type": "x" * 5000},
                {"type": "create", "token": "a" * 65}, {"type": "ping", "token": TA, "ply": "9"}]
        for i, msg in enumerate(junk):
            self.lobby.handle(msg, A, float(i))
        self.assertEqual(self.lobby.rooms, {})

    def test_unknown_token_gets_closed_status(self):
        for msg in ({"type": "ping", "token": TA, "ply": 0}, {"type": "move", "token": TA, "move": "e2e4", "seq": 1},
                    {"type": "finished", "token": TA, "result": "draw"}):
            self.assertEqual(of(self.send(msg, A, 0), A, "status")[0]["state"], "closed", msg)


class Fuzz(unittest.TestCase):
    """무작위 행동을 섞어도 장부가 항상 맞고, 시간이 지나면 모든 방이 정리되는지 확인."""

    def test_random_lifecycle(self):
        for seed in range(40):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                lobby = Lobby(Settings(), rng=random.Random(seed), log=lambda t: None)
                clients = [{"token": f"t{i:03d}" + "0" * 8, "addr": (f"9.9.9.{i % 4}", 4000 + i)} for i in range(8)]
                now = 0.0
                for step in range(500):
                    now += rng.choice([0, 0.1, 1, 5, 20, 70, 400])
                    c = rng.choice(clients)
                    code = rng.choice([*lobby.rooms, "ZZZZ"])
                    action = rng.choice(["create", "join", "ping", "ping", "move", "finished", "leave", "tick",
                                         "list", "newtoken", "roam"])
                    if action == "create":
                        lobby.handle({"type": "create", "token": c["token"], "private": rng.random() < .3}, c["addr"], now)
                    elif action == "join":
                        lobby.handle({"type": "join_room", "token": c["token"], "code": code}, c["addr"], now)
                    elif action == "ping":
                        lobby.handle({"type": "ping", "token": c["token"], "ply": rng.randint(0, 3)}, c["addr"], now)
                    elif action == "move":
                        uci = rng.choice(["e2e4", "e7e5", "g1f3", "b8c6"])
                        lobby.handle({"type": "move", "token": c["token"], "move": uci, "seq": rng.randint(1, 4)}, c["addr"], now)
                    elif action == "finished":
                        lobby.handle({"type": "finished", "token": c["token"], "result": rng.choice(["white", "black", "draw"])}, c["addr"], now)
                    elif action == "leave":
                        lobby.handle({"type": "leave", "token": c["token"]}, c["addr"], now)
                    elif action == "tick":
                        lobby.tick(now)
                    elif action == "list":
                        lobby.handle({"type": "list"}, c["addr"], now)
                    elif action == "newtoken":
                        c["token"] = f"n{rng.getrandbits(60):015x}"
                    elif action == "roam":
                        c["addr"] = (c["addr"][0], rng.randint(1024, 65000))
                    check_invariants(self, lobby)
                now += 7 * 3600  # 모두가 떠난 뒤 충분히 지나면 아무것도 남지 않아야 한다
                lobby.tick(now)
                self.assertEqual((lobby.rooms, lobby.tokens, lobby.last_list, lobby.join_fails), ({}, {}, {}, {}))


class UdpSocket(unittest.TestCase):
    """실제 UDP 소켓으로 한 판 (서버 루프, JSON 처리, 깨진 패킷 무시)."""

    def setUp(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()
        self.stop = threading.Event()
        quiet = mock.patch("sys.stdout", new=io.StringIO())
        quiet.start()
        self.addCleanup(quiet.stop)
        self.thread = threading.Thread(target=serve, kwargs=dict(port=self.port, host="127.0.0.1", stop=self.stop))
        self.thread.start()
        time.sleep(0.3)
        self.socks = []

    def tearDown(self):
        self.stop.set()
        self.thread.join(3)
        for s in self.socks:
            s.close()

    def sock(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        self.socks.append(s)
        return s

    def rt(self, s, msg, raw=None):
        """보내고 0.4초 동안 오는 응답을 모두 모은다."""
        s.sendto(raw if raw is not None else json.dumps(msg).encode(), ("127.0.0.1", self.port))
        got = []
        try:
            while True:
                got.append(json.loads(s.recvfrom(4096)[0].decode()))
        except socket.timeout:
            return got

    def test_flood_from_one_ip_is_not_all_answered(self):
        s = self.sock()
        for _ in range(300):
            s.sendto(json.dumps({"type": "ping", "token": TC, "ply": 0}).encode(), ("127.0.0.1", self.port))
        got = 0
        try:
            while True:
                s.recvfrom(4096)
                got += 1
        except socket.timeout:
            pass
        self.assertTrue(0 < got < 150, got)

    def test_full_game_over_real_sockets(self):
        a, b = self.sock(), self.sock()
        st = self.rt(a, {"type": "create", "token": TA, "nick": "에이"})[0]
        self.assertEqual(st["state"], "waiting")
        self.assertEqual(self.rt(b, {"type": "list"})[0]["rooms"][0]["code"], st["code"])
        for junk in (b"\xff\xfe\x00", b"not json", b"[]", b"{}", b'{"type":"ping"}', b"\x00" * 3000):
            self.rt(b, None, raw=junk)  # 서버가 죽지 않아야 한다
        self.assertEqual(self.rt(b, {"type": "join_room", "token": TB, "code": st["code"]})[0]["state"], "playing")
        a_msgs = []
        try:
            while True:
                a_msgs.append(json.loads(a.recvfrom(4096)[0].decode()))
        except socket.timeout:
            pass
        self.assertEqual(a_msgs[-1]["state"], "playing")  # 방장에게도 시작 알림이 옴
        white, black = (a, b) if a_msgs[-1]["color"] == "white" else (b, a)
        wt, bt = (TA, TB) if white is a else (TB, TA)
        out = self.rt(white, {"type": "move", "token": wt, "move": "e2e4", "seq": 1})
        self.assertEqual([m["type"] for m in out], ["ack"])
        got = []
        try:
            while True:
                got.append(json.loads(black.recvfrom(4096)[0].decode()))
        except socket.timeout:
            pass
        self.assertEqual(got, [{"type": "opponent_move", "move": "e2e4", "ply": 1}])
        self.assertEqual(self.rt(black, {"type": "leave", "token": bt})[0]["state"], "closed")
        self.assertEqual(self.rt(white, {"type": "ping", "token": wt, "ply": 1})[0]["reason"], "left")


if __name__ == "__main__":
    unittest.main()
