"""서버와의 통신 (프로토콜 v2, 자세한 메시지는 server/chess_server.py 머리말 참고).

화면(GUI/CLI)과 무관하다. 소켓 하나로 로비(방 목록/만들기/입장)와 대국을 모두 처리하고,
백그라운드 스레드가 다음을 맡는다.
  - 요청 재전송 (UDP 는 패킷이 사라질 수 있음): 방 만들기/입장/나가기/수/종료 보고
  - 방 안에서 2초마다 하트비트(ping) -> 서버가 방 전체 상태(status)로 답하고, 내가 뒤처졌으면 sync 도 보냄
  - 서버가 한동안 아무 말이 없으면 ("net", False) 로 알림, 다시 들리면 ("net", True)

화면 쪽은 events 큐를 주기적으로 비우면 된다 (스레드 안전). 큐에 들어오는 항목:
  ("rooms", [{"code","host","age"}, ...])      list_rooms() 의 결과
  ("status", {...})                            방 상태 (서버 status 메시지 그대로)
  ("opponent_move", "e7e5", ply)               상대의 수
  ("sync", from, [수...])                      뒤처졌을 때 서버가 보내 준 수 목록
  ("error", 이유)                              서버 오류 코드 또는 "timeout"(응답 없음), "move_timeout"
  ("net", True/False)                          서버와의 연결 상태 (방 안에서만)
"""
import json
import queue
import secrets
import socket
import threading
import time

PING_SEC = 2.0            # 하트비트 간격
RESEND_SEC = 1.0          # 요청 재전송 간격
SERVER_SILENT_SEC = 6.0   # 방 안에서 서버가 이만큼 조용하면 연결 불안정으로 표시
RECV_SIZE = 8192


class _Pending:
    __slots__ = ("packet", "tries", "max_tries", "next_at", "fail", "warn", "warn_at")

    def __init__(self, packet, max_tries, fail, warn=None, warn_at=6):
        self.packet = packet
        self.tries = 1
        self.max_tries = max_tries  # None 이면 응답이 올 때까지(또는 방이 닫힐 때까지) 계속 재전송
        self.next_at = time.monotonic() + RESEND_SEC
        self.fail = fail  # max_tries 를 다 써도 응답이 없을 때 events 에 넣을 항목
        self.warn = warn  # warn_at 번째 재전송에서 한 번 events 에 넣을 경고
        self.warn_at = warn_at


class Link:
    def __init__(self, host, port):
        self.addr = (socket.gethostbyname(host), port)  # 해석 실패하면 socket.gaierror
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.2)
        self.events = queue.Queue()
        self.ply = 0  # 내가 아는 수의 개수 (하트비트에 실려 서버가 뒤처짐을 판단)
        self._lock = threading.Lock()
        self._pending = {}  # 키 -> _Pending
        self._token = None
        self._in_room = False
        self._seq = 0
        self._online = True
        self._last_heard = time.monotonic()
        self._next_ping = 0.0
        self._running = False
        self._thread = None

    # ------------------------------------------------------------------ 수명
    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def close(self):
        self._running = False
        if self._thread is not None:
            self._thread.join(1)
        try:
            self.sock.close()
        except OSError:
            pass

    # ------------------------------------------------------------------ 화면이 부르는 동작
    @property
    def in_room(self):
        return self._token is not None

    def list_rooms(self):
        self._request("list", {"type": "list"}, 3, ("error", "timeout"))

    def create(self, nick, private=False):
        token = self._begin_room()
        self._request("create", {"type": "create", "token": token, "nick": nick, "private": bool(private)},
                      8, ("error", "timeout"))

    def join(self, code, nick):
        token = self._begin_room()
        self._request("join", {"type": "join_room", "token": token, "code": code, "nick": nick},
                      8, ("error", "timeout"))

    def send_move(self, uci):
        """수를 보낸다. 서버가 받았다고 확인(ack)할 때까지 계속 재전송한다 (서버가 중복을 걸러 줌)."""
        with self._lock:
            if self._token is None:
                return
            self._seq += 1
            seq, token = self._seq, self._token
        self._request(("move", seq), {"type": "move", "token": token, "move": uci, "seq": seq},
                      None, None, warn=("error", "move_timeout"))

    def finish(self, result):
        """대국이 끝났음을 서버에 알린다 (result: white/black/draw). 확인될 때까지 재전송."""
        with self._lock:
            token = self._token
        if token is not None:
            self._request("finished", {"type": "finished", "token": token, "result": result}, None, None)

    def leave(self):
        """방을 나간다 (대국 중이면 기권패). 이 뒤로는 방 관련 이벤트가 오지 않는다."""
        with self._lock:
            token = self._token
            if token is None:
                return
            self._in_room = False
            for key in [k for k in self._pending if k != "list"]:
                del self._pending[key]
        self._request("leave", {"type": "leave", "token": token}, 4, None)

    def set_ply(self, ply):
        self.ply = ply

    # ------------------------------------------------------------------ 내부
    def _begin_room(self):
        with self._lock:
            self._token = secrets.token_hex(8)
            self._in_room = False
            self._seq = 0
            self.ply = 0
            self._last_heard = time.monotonic()
            self._online = True
            for key in [k for k in self._pending if k != "list"]:
                del self._pending[key]
            return self._token

    def _request(self, key, packet, max_tries, fail, warn=None):
        with self._lock:
            self._pending[key] = _Pending(packet, max_tries, fail, warn)
        self._send(packet)

    def _send(self, obj):
        try:
            self.sock.sendto(json.dumps(obj).encode("utf-8"), self.addr)
        except OSError:
            pass  # 네트워크가 잠시 끊긴 경우 - 재전송/하트비트가 다시 시도한다

    def _recv(self):
        try:
            data, addr = self.sock.recvfrom(RECV_SIZE)
        except (socket.timeout, ConnectionResetError):  # 윈도우는 UDP 거절 시 ConnectionResetError
            return None
        except OSError:
            return None
        if addr != self.addr:
            return None
        try:
            msg = json.loads(data.decode("utf-8"))
        except ValueError:
            return None
        return msg if isinstance(msg, dict) else None

    def _loop(self):
        while self._running:
            msg = self._recv()
            now = time.monotonic()
            if msg is not None:
                self._heard(now)
                self._handle(msg)
            self._resend_due(now)
            self._heartbeat(now)
            self._check_online(now)

    def _heard(self, now):
        self._last_heard = now
        if not self._online:
            self._online = True
            self.events.put(("net", True))

    def _check_online(self, now):
        if self._in_room and self._online and now - self._last_heard > SERVER_SILENT_SEC:
            self._online = False
            self.events.put(("net", False))

    def _heartbeat(self, now):
        with self._lock:
            if not self._in_room or self._token is None or now < self._next_ping:
                return
            self._next_ping = now + PING_SEC
            packet = {"type": "ping", "token": self._token, "ply": self.ply}
        self._send(packet)

    def _resend_due(self, now):
        resend, failed, warnings = [], [], []
        with self._lock:
            for key, p in list(self._pending.items()):
                if p.next_at > now:
                    continue
                if p.max_tries is not None and p.tries >= p.max_tries:
                    del self._pending[key]
                    failed.append((key, p))
                    continue
                p.tries += 1
                p.next_at = now + RESEND_SEC
                resend.append(p.packet)
                if p.warn is not None and p.tries == p.warn_at:
                    warnings.append(p.warn)
        for packet in resend:
            self._send(packet)
        for warning in warnings:
            self.events.put(warning)
        for key, p in failed:
            if key in ("create", "join", "leave"):
                with self._lock:  # 방에 들어가지 못했거나 나가기 응답이 없음 -> 이 토큰은 포기 (서버가 알아서 정리)
                    self._token = None
                    self._in_room = False
            if p.fail is not None:
                self.events.put(p.fail)

    def _handle(self, msg):
        kind = msg.get("type")
        if kind == "rooms" and isinstance(msg.get("rooms"), list):
            with self._lock:
                self._pending.pop("list", None)
            self.events.put(("rooms", msg["rooms"]))
        elif kind == "status":
            self._on_status(msg)
        elif kind == "ack":
            with self._lock:
                self._pending.pop(("move", msg.get("seq")), None)
        elif kind == "opponent_move" and isinstance(msg.get("move"), str) and isinstance(msg.get("ply"), int):
            if self._accepting():
                self.events.put(("opponent_move", msg["move"], msg["ply"]))
        elif kind == "sync" and isinstance(msg.get("moves"), list) and isinstance(msg.get("from"), int):
            if self._accepting():
                self.events.put(("sync", msg["from"], [m for m in msg["moves"] if isinstance(m, str)]))
        elif kind == "error":
            self._on_error(msg)

    def _accepting(self):
        with self._lock:
            return self._token is not None and "leave" not in self._pending

    def _on_status(self, msg):
        state = msg.get("state")
        with self._lock:
            if self._token is None:
                return
            if "leave" in self._pending:  # 내가 나가는 중: 닫혔다는 답만 기다린다
                if state == "closed":
                    del self._pending["leave"]
                    self._token = None
                    self._in_room = False
                return
            if state == "closed":
                self._token = None
                self._in_room = False
                for key in [k for k in self._pending if k != "list"]:
                    del self._pending[key]
            else:
                self._in_room = True
                self._pending.pop("create", None)
                self._pending.pop("join", None)
                if state == "finished":
                    self._pending.pop("finished", None)
        self.events.put(("status", msg))

    def _on_error(self, msg):
        with self._lock:
            seq = msg.get("seq")
            if isinstance(seq, int) and not isinstance(seq, bool):
                self._pending.pop(("move", seq), None)
            else:
                for key in ("create", "join"):
                    if self._pending.pop(key, None) is not None:  # 방에 들어가지 못함
                        self._token = None
                        self._in_room = False
        self.events.put(("error", msg.get("reason", "unknown")))
