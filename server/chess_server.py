#!/usr/bin/env python3
"""체스 UDP 서버 (방 방식, 프로토콜 v2).

실행:  python3 chess_server.py [포트]      (기본 7878/UDP)

방 관리 로직은 Lobby 클래스에 있고 소켓과 시계에 의존하지 않는다 (시간은 now 인자로 받음).
그래서 test_chess_server.py 에서 시간을 건너뛰며 방 폐기 규칙을 검증한다.

프로토콜 (UDP, JSON 한 패킷에 메시지 하나)
------------------------------------------
클라이언트가 방에 들어갈 때마다 임의의 token(영숫자 8~64자)을 새로 만들어 create/join_room 에 실어 보낸다.
방 안에서의 모든 메시지는 이 token 으로 본인을 증명한다. 주소(IP:포트)가 바뀌어도(NAT 재할당 등)
token 이 같으면 같은 사람으로 보고 최신 주소로 답한다. token 은 방을 떠나거나 방이 폐기되면 무효가 된다.

클라이언트 -> 서버
  {"type":"list"}                                    열린 방 목록 (token 불필요)
  {"type":"create","token":T,"nick":N,"private":b}  방 만들기. 같은 token 으로 다시 보내면 같은 방의 status 를 다시 준다
  {"type":"join_room","token":T,"code":C,"nick":N}  코드로 입장 (같은 token 으로 다시 보내도 안전)
  {"type":"ping","token":T,"ply":K}                 하트비트(2초마다). K = 내가 아는 수의 개수. 서버보다 적으면 sync 를 보내 줌
  {"type":"move","token":T,"move":"e2e4","seq":S}   수 (seq 는 방 안에서 1부터 증가. 재전송돼도 한 번만 반영)
  {"type":"finished","token":T,"result":"white|black|draw"}   체크메이트/무승부 등 대국이 끝났음을 알림.
                           자기가 졌다는 보고는 바로 확정하고, 그 밖의 보고는 같은 수 개수에서 두 사람이 같은 결과를 알려야 확정한다
  {"type":"leave","token":T}                         방 나가기 (대국 중이면 기권패, 대기 중이면 방 폐기)

서버 -> 클라이언트
  {"type":"rooms","rooms":[{"code":C,"host":N,"age":초}]}    list 응답
  {"type":"status", ...}   방의 전체 상태. create/join_room/ping/finished/leave 에 대한 응답이며,
                           상태가 바뀔 때 상대에게도 즉시 보낸다 (유실돼도 다음 ping 응답으로 복구됨)
      state     waiting(상대 대기) | playing | finished | closed(방이 없음, reason 에 이유)
      code, private, color("white"/"black", 대국 시작 후), opp_nick, opp_connected, grace(상대 복귀 대기 남은 초),
      ply(서버가 아는 수의 개수), winner("white"/"black"/"draw"), reason
      reason  game_over(정상 종료) | left(상대가 나감) | timeout(상대 연결 끊김) | gone(방 없음) | host_timeout | ...
  {"type":"ack","seq":S}                           수를 받았다는 확인
  {"type":"opponent_move","move":"e7e5","ply":N}   상대의 수 (N번째 수)
  {"type":"sync","from":K,"moves":[...]}           K번째 이후의 수 목록 (클라이언트가 뒤처졌을 때)
  {"type":"error","reason":R,"seq":S?}             no_room, room_full, host_away, already_in_room, server_full,
                                                   too_many_rooms, slow_down, not_your_turn, not_playing,
                                                   bad_request, old_client, too_many_moves

폭주 방지: UDP 는 발신 주소를 속일 수 있어서, IP 하나에서 온 패킷은 packet_rate(초당)까지만 처리하고 나머지는 답 없이 버린다.

방 폐기 규칙 (Settings 참고)
  - 대기 중: 방장이 나가면 즉시 / 방장 응답이 waiting_ttl(5분) 없으면 / 방장이 host_away_after(15초) 이상 없으면 목록에서 숨기고 입장 거절
  - 대국 중: 한쪽이 나가면 상대 승리(left), 한쪽이 disconnect_after(10초) 조용하면 상대에게 '연결 끊김' 표시,
             forfeit_after(60초) 동안 못 돌아오면 상대 승리(timeout). 둘 다 사라지면 폐기
  - 끝난 방: 양쪽이 나가거나 사라지면 폐기, 끝난 지 finished_ttl(5분)이 지나면 폐기
  - 어떤 방이든 만든 지 max_room_age 가 지나면 폐기
"""
import json
import math
import random
import re
import socket
import sys
import time

PORT = 7878
MAX_PACKET = 2048

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 0/O, 1/I 처럼 헷갈리는 글자는 뺌
TOKEN_RE = re.compile(r"^[0-9A-Za-z]{8,64}$")
MOVE_RE = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$")


class Settings:
    """시간/한도 설정 (초). 테스트에서는 값을 줄여서 쓴다."""
    max_rooms = 100
    max_rooms_per_ip = 5
    disconnect_after = 10.0   # 이 시간 조용하면 '연결 끊김'으로 표시
    forfeit_after = 60.0      # 이 시간 조용하면 기권패(대국 중) / 사라진 것으로 봄
    waiting_ttl = 300.0       # 대기 중인 방의 방장이 이만큼 조용하면 방 폐기
    host_away_after = 15.0    # 대기 방장이 이만큼 조용하면 목록에서 숨기고 입장 거절
    finished_ttl = 300.0      # 끝난 방을 남겨 두는 시간
    max_room_age = 6 * 3600.0
    list_max = 10
    list_min_gap = 0.5        # 같은 IP 의 list 요청 최소 간격
    max_join_fails = 20       # 주소당 1분에 코드 입장 실패 허용 횟수 (비공개 방 코드 무차별 대입 방지)
    code_len = 4
    nick_max = 12
    max_moves = 2000          # 한 방에 쌓이는 수의 상한 (수를 끝없이 보내 메모리를 쓰게 하지 못하게)
    packet_rate = 30.0        # IP 하나에서 1초에 처리하는 패킷 수 (클라이언트 둘의 평소 사용량은 1~2)
    packet_burst = 60         # 한꺼번에 몰려도 처리하는 수
    max_tracked_ips = 20000   # 속도 제한 장부의 크기 상한 (가득 차면 처음 보는 IP 는 버린다)
    ip_forget_after = 10.0    # 이만큼 조용한 IP 는 장부에서 지운다


def err(reason, **extra):
    msg = {"type": "error", "reason": reason}
    msg.update(extra)
    return msg


def clean_nick(value, limit):
    if not isinstance(value, str):
        return "손님"
    text = "".join(ch for ch in value if ch.isprintable()).strip()[:limit]
    return text or "손님"


def normalize_code(value):
    return value.strip().upper() if isinstance(value, str) else ""


class Throttle:
    """IP 별 토큰 통. 가짜 발신 주소로 서버의 응답을 남에게 쏟게 하거나(증폭), 패킷을 쏟아 서버를 바쁘게 하는 것을 묶는다."""

    def __init__(self, settings=None):
        self.s = settings or Settings()
        self.buckets = {}  # ip -> [남은 몫, 마지막 패킷 시각]

    def allow(self, ip, now):
        rec = self.buckets.get(ip)
        if rec is None:
            if len(self.buckets) >= self.s.max_tracked_ips:
                return False
            rec = self.buckets[ip] = [float(self.s.packet_burst), now]
        rec[0] = min(self.s.packet_burst, rec[0] + (now - rec[1]) * self.s.packet_rate)
        rec[1] = now
        if rec[0] < 1:
            return False
        rec[0] -= 1
        return True

    def prune(self, now):
        for ip in [i for i, rec in self.buckets.items() if now - rec[1] >= self.s.ip_forget_after]:
            del self.buckets[ip]


class Player:
    def __init__(self, token, addr, nick, now):
        self.token = token
        self.addr = addr
        self.nick = nick
        self.color = None
        self.last_seen = now
        self.last_seq = 0
        self.left = False      # 방을 나감 (끝난 방에 기록만 남음)
        self.flagged = False   # '연결 끊김'을 상대에게 알렸음
        self.claim = None      # (결과, 그때의 수 개수): 상대의 같은 보고를 기다리는 종료 보고


class Room:
    def __init__(self, code, private, host_ip, now):
        self.code = code
        self.private = private
        self.host_ip = host_ip
        self.created = now
        self.state = "waiting"
        self.players = []
        self.moves = []
        self.winner = None
        self.reason = None
        self.finished_at = None

    def other(self, player):
        for p in self.players:
            if p is not player:
                return p
        return None


class Lobby:
    def __init__(self, settings=None, rng=None, log=None):
        self.s = settings or Settings()
        self.rng = rng or random.SystemRandom()
        self.log = log or (lambda text: print(text, flush=True))
        self.rooms = {}      # code -> Room
        self.tokens = {}     # token -> (Room, Player)
        self.last_list = {}  # ip -> 마지막 list 요청 시각 (포트를 바꿔 가며 보내도 한 곳으로 센다)
        self.join_fails = {}  # ip -> [실패 횟수, 집계 종료 시각]

    # ------------------------------------------------------------------ 진입점
    def handle(self, msg, addr, now):
        """패킷 하나를 처리하고 보낼 메시지 [(주소, dict), ...] 를 돌려준다."""
        if not isinstance(msg, dict):
            return []
        kind = msg.get("type")
        if kind == "list":
            return self._list(addr, now)
        if kind == "join":  # 프로토콜 v1 (방 없는 옛 클라이언트)
            return [(addr, err("old_client"))]
        handler = {
            "create": self._create, "join_room": self._join_room, "ping": self._ping,
            "move": self._move, "finished": self._finished, "leave": self._leave,
        }.get(kind)
        if handler is None:
            return []  # 모르는 메시지에는 답하지 않는다
        token = msg.get("token")
        if not isinstance(token, str) or not TOKEN_RE.match(token):
            return [(addr, err("bad_request"))]
        return handler(msg, token, addr, now)

    def tick(self, now):
        """시간 경과에 따른 정리 (1초에 한 번쯤 호출). 보낼 메시지를 돌려준다."""
        out = []
        for room in list(self.rooms.values()):
            out += self._tick_room(room, now)
        for addr in [a for a, t in self.last_list.items() if now - t > 10]:
            del self.last_list[addr]
        for ip in [i for i, rec in self.join_fails.items() if rec[1] <= now]:
            del self.join_fails[ip]
        return out

    # ------------------------------------------------------------------ 요청 처리
    def _list(self, addr, now):
        last = self.last_list.get(addr[0])
        if last is not None and now - last < self.s.list_min_gap:
            return []
        self.last_list[addr[0]] = now
        open_rooms = [r for r in self.rooms.values()
                      if r.state == "waiting" and not r.private
                      and now - r.players[0].last_seen <= self.s.host_away_after]
        open_rooms.sort(key=lambda r: r.created, reverse=True)
        rooms = [{"code": r.code, "host": r.players[0].nick, "age": int(now - r.created)}
                 for r in open_rooms[:self.s.list_max]]
        return [(addr, {"type": "rooms", "rooms": rooms})]

    def _create(self, msg, token, addr, now):
        found = self.tokens.get(token)
        if found:  # 같은 요청의 재전송 -> 같은 방의 상태를 다시 알려 준다
            room, p = found
            return self._touch(room, p, addr, now) + [(addr, self._status(room, p, now))]
        if len(self.rooms) >= self.s.max_rooms:
            return [(addr, err("server_full"))]
        if sum(1 for r in self.rooms.values() if r.host_ip == addr[0]) >= self.s.max_rooms_per_ip:
            return [(addr, err("too_many_rooms"))]
        room = Room(self._new_code(), bool(msg.get("private")), addr[0], now)
        p = Player(token, addr, clean_nick(msg.get("nick"), self.s.nick_max), now)
        room.players.append(p)
        self.rooms[room.code] = room
        self.tokens[token] = (room, p)
        self.log(f"[ROOM] {room.code} 생성 ({'비공개' if room.private else '공개'}) by {addr[0]}")
        return [(addr, self._status(room, p, now))]

    def _join_room(self, msg, token, addr, now):
        code = normalize_code(msg.get("code"))
        found = self.tokens.get(token)
        if found:
            room, p = found
            if room.code != code:
                return [(addr, err("already_in_room"))]
            return self._touch(room, p, addr, now) + [(addr, self._status(room, p, now))]
        if self._join_blocked(addr[0], now):
            return [(addr, err("slow_down"))]
        room = self.rooms.get(code)
        if room is None:
            self._join_failed(addr[0], now)
            return [(addr, err("no_room"))]
        if room.state != "waiting" or len(room.players) >= 2:
            self._join_failed(addr[0], now)
            return [(addr, err("room_full"))]
        host = room.players[0]
        if now - host.last_seen > self.s.host_away_after:
            return [(addr, err("host_away"))]
        p = Player(token, addr, clean_nick(msg.get("nick"), self.s.nick_max), now)
        room.players.append(p)
        self.tokens[token] = (room, p)
        colors = ["white", "black"]
        self.rng.shuffle(colors)
        host.color, p.color = colors
        room.state = "playing"
        self.log(f"[ROOM] {room.code} 시작: 백={self._by_color(room, 'white').nick} 흑={self._by_color(room, 'black').nick}")
        return [(host.addr, self._status(room, host, now)), (addr, self._status(room, p, now))]

    def _ping(self, msg, token, addr, now):
        found = self.tokens.get(token)
        if not found:
            return [(addr, self._closed("gone"))]
        room, p = found
        out = self._touch(room, p, addr, now)
        out.append((addr, self._status(room, p, now)))
        ply = msg.get("ply")
        if isinstance(ply, int) and not isinstance(ply, bool) and 0 <= ply < len(room.moves):
            out.append((addr, {"type": "sync", "from": ply, "moves": room.moves[ply:ply + 200]}))
        return out

    def _move(self, msg, token, addr, now):
        found = self.tokens.get(token)
        if not found:
            return [(addr, self._closed("gone"))]
        room, p = found
        out = self._touch(room, p, addr, now)
        seq, uci = msg.get("seq"), msg.get("move")
        if (not isinstance(seq, int) or isinstance(seq, bool) or seq < 1
                or not isinstance(uci, str) or not MOVE_RE.match(uci)):
            return out + [(addr, err("bad_request"))]
        if seq <= p.last_seq:  # 재전송된 중복 -> 다시 ack 만 하고 상대에게는 보내지 않는다
            return out + [(addr, {"type": "ack", "seq": seq})]
        if room.state != "playing":
            return out + [(addr, err("not_playing", seq=seq))]
        if p.color != ("white" if len(room.moves) % 2 == 0 else "black"):
            return out + [(addr, err("not_your_turn", seq=seq))]
        if len(room.moves) >= self.s.max_moves:
            return out + [(addr, err("too_many_moves", seq=seq))]
        room.moves.append(uci)
        p.last_seq = seq
        out.append((addr, {"type": "ack", "seq": seq}))
        opp = room.other(p)
        if opp is not None and not opp.left:
            out.append((opp.addr, {"type": "opponent_move", "move": uci, "ply": len(room.moves)}))
        self.log(f"[MOVE] {room.code} #{len(room.moves)} {p.color} {uci}")
        return out

    def _finished(self, msg, token, addr, now):
        found = self.tokens.get(token)
        if not found:
            return [(addr, self._closed("gone"))]
        room, p = found
        out = self._touch(room, p, addr, now)
        result = msg.get("result")
        if result not in ("white", "black", "draw"):
            return out + [(addr, err("bad_request"))]
        if room.state == "playing":
            opp = room.other(p)
            p.claim = (result, len(room.moves))
            # 서버는 체스 규칙을 모른다: 한 사람의 말만으로 그 사람이 이기거나 비기게 하지 않는다
            if result == opp.color or opp.claim == p.claim:
                room.state, room.winner, room.reason, room.finished_at = "finished", result, "game_over", now
                self.log(f"[ROOM] {room.code} 종료: {result}")
                out += self._push(room, opp, now)
        return out + [(addr, self._status(room, p, now))]

    def _leave(self, msg, token, addr, now):
        found = self.tokens.get(token)
        if not found:
            return [(addr, self._closed("left"))]
        room, p = found
        out = []
        p.left = True
        del self.tokens[token]
        opp = room.other(p)
        if room.state == "waiting":
            self._drop(room)
            self.log(f"[ROOM] {room.code} 폐기: 방장이 나감")
        else:
            if room.state == "playing":
                room.state, room.winner, room.reason, room.finished_at = "finished", opp.color, "left", now
                self.log(f"[ROOM] {room.code} 종료: {p.color} 가 나감")
                out += self._push(room, opp, now)
            if all(q.left for q in room.players):
                self._drop(room)
                self.log(f"[ROOM] {room.code} 폐기: 모두 나감")
        out.append((addr, self._closed("left", room.code)))
        return out

    # ------------------------------------------------------------------ 시간 경과
    def _tick_room(self, room, now):
        s = self.s
        if now - room.created > s.max_room_age:
            return self._destroy(room, "max_age", now)
        if room.state == "waiting":
            if now - room.players[0].last_seen > s.waiting_ttl:
                return self._destroy(room, "host_timeout", now)
            return []
        if room.state == "playing":
            gone = [p for p in room.players if now - p.last_seen > s.forfeit_after]
            if len(gone) == 2:
                return self._destroy(room, "both_gone", now)
            if len(gone) == 1:
                winner = room.other(gone[0])
                room.state, room.winner, room.reason, room.finished_at = "finished", winner.color, "timeout", now
                self.log(f"[ROOM] {room.code} 종료: {gone[0].color} 연결 끊김 (기권패)")
                return self._push(room, winner, now)
            out = []
            for p in room.players:
                if not p.flagged and now - p.last_seen > s.disconnect_after:
                    p.flagged = True
                    out += self._push(room, room.other(p), now)
            return out
        # finished
        if not [p for p in room.players if not p.left and now - p.last_seen <= s.forfeit_after]:
            return self._destroy(room, "empty", now)
        if now - room.finished_at > s.finished_ttl:
            return self._destroy(room, "finished_ttl", now)
        return []

    # ------------------------------------------------------------------ 도우미
    def _touch(self, room, p, addr, now):
        """p 가 살아 있음을 기록하고 (주소가 바뀌었으면 갱신), 끊김 표시가 풀렸으면 상대에게 알린다."""
        p.addr = addr
        p.last_seen = now
        if p.flagged:
            p.flagged = False
            if room.state == "playing":
                return self._push(room, room.other(p), now)
        return []

    def _status(self, room, p, now):
        opp = room.other(p)
        connected = grace = None
        if opp is not None:
            silent = now - opp.last_seen
            connected = (not opp.left) and silent <= self.s.disconnect_after
            if room.state == "playing" and not connected:
                grace = max(0, math.ceil(self.s.forfeit_after - silent))
        return {"type": "status", "state": room.state, "code": room.code, "private": room.private,
                "color": p.color, "opp_nick": opp.nick if opp else None, "opp_connected": connected,
                "grace": grace, "ply": len(room.moves), "winner": room.winner, "reason": room.reason}

    @staticmethod
    def _closed(reason, code=None):
        return {"type": "status", "state": "closed", "code": code, "reason": reason}

    def _push(self, room, p, now):
        """p 에게 현재 상태를 즉시 알린다 (나갔거나 주소를 모르면 생략)."""
        if p is None or p.left or p.addr is None:
            return []
        return [(p.addr, self._status(room, p, now))]

    def _destroy(self, room, reason, now):
        out = [(p.addr, self._closed(reason, room.code)) for p in room.players if not p.left and p.addr]
        self._drop(room)
        self.log(f"[ROOM] {room.code} 폐기: {reason}")
        return out

    def _drop(self, room):
        self.rooms.pop(room.code, None)
        for p in room.players:
            self.tokens.pop(p.token, None)

    def _new_code(self):
        while True:
            code = "".join(self.rng.choice(CODE_ALPHABET) for _ in range(self.s.code_len))
            if code not in self.rooms:
                return code

    @staticmethod
    def _by_color(room, color):
        return next(p for p in room.players if p.color == color)

    def _join_blocked(self, ip, now):
        rec = self.join_fails.get(ip)
        return rec is not None and rec[1] > now and rec[0] >= self.s.max_join_fails

    def _join_failed(self, ip, now):
        rec = self.join_fails.get(ip)
        if rec is None or rec[1] <= now:
            rec = self.join_fails[ip] = [0, now + 60]
        rec[0] += 1


def serve(port=PORT, host="0.0.0.0", settings=None, stop=None, lobby=None):
    """UDP 서버 루프. stop(threading.Event)이 설정되면 끝난다. lobby 를 넘기면 그것을 쓴다 (둘 다 테스트용)."""
    lobby = lobby or Lobby(settings)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, port))
    sock.settimeout(0.25)
    print(f"[SERVER STARTED] Listening on UDP port {port}...", flush=True)

    def send(out):
        for addr, msg in out:
            try:
                sock.sendto(json.dumps(msg, ensure_ascii=False).encode("utf-8"), addr)
            except OSError as e:
                print(f"[ERROR] 전송 실패 {addr}: {e}", flush=True)

    throttle = Throttle(lobby.s)
    next_tick = time.monotonic() + 1
    try:
        while not (stop is not None and stop.is_set()):
            data = None
            try:
                data, addr = sock.recvfrom(MAX_PACKET)
            except socket.timeout:
                pass
            except OSError:
                continue
            now = time.monotonic()
            if data is not None and throttle.allow(addr[0], now):
                try:
                    send(lobby.handle(json.loads(data.decode("utf-8")), addr, now))
                except ValueError:
                    pass  # 깨진 패킷은 조용히 무시 (UnicodeDecodeError, JSONDecodeError 포함)
                except Exception as e:  # 한 패킷 때문에 서버가 죽지 않도록
                    print(f"[ERROR] {e!r}", flush=True)
            if now >= next_tick:
                throttle.prune(now)
                try:
                    send(lobby.tick(now))
                except Exception as e:
                    print(f"[ERROR] tick: {e!r}", flush=True)
                next_tick = now + 1
    finally:
        sock.close()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else PORT)
