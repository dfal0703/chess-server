"""대국 상태(GameState)와 방 상태(Session). 화면(GUI/CLI)과 무관한 규칙/상태 처리.

화면은 Session 의 동작(create_room/join_room/leave/play/refresh_rooms)을 부르고,
주기적으로 poll() 을 불러 서버 이벤트를 반영한 뒤 돌려받은 변경 목록으로 화면을 다시 그리면 된다.
"""
import queue

from chess_rules import Position, move_to_uci

ROLE_KO = {"white": "백", "black": "흑"}


def square_origin(sq, white_view, cell, margin=0):
    """칸 번호(0~63, a1=0) -> 화면에서 그 칸의 왼쪽 위 좌표 (x, y). 흑이면 보드를 뒤집어 그린다."""
    f, r = sq % 8, sq // 8
    col, row = (f, 7 - r) if white_view else (7 - f, r)
    return margin + col * cell, margin + row * cell


def square_at(x, y, white_view, cell, margin=0):
    """화면 좌표 -> 칸 번호. 보드 밖이면 None. square_origin 의 역함수."""
    col, row = int((x - margin) // cell), int((y - margin) // cell)
    if not (0 <= col < 8 and 0 <= row < 8):
        return None
    f, r = (col, 7 - row) if white_view else (7 - col, row)
    return r * 8 + f

ERROR_TEXT = {
    "no_room": "그런 방이 없습니다. 코드를 다시 확인해 주세요.",
    "room_full": "이미 시작했거나 가득 찬 방입니다.",
    "host_away": "방장이 자리를 비웠습니다. 잠시 뒤에 다시 시도해 주세요.",
    "already_in_room": "이미 방에 들어가 있습니다.",
    "server_full": "서버에 방이 너무 많습니다. 잠시 뒤에 다시 시도해 주세요.",
    "too_many_rooms": "이 주소로 만들 수 있는 방 수를 넘었습니다.",
    "slow_down": "너무 많이 시도했습니다. 잠시 뒤에 다시 해 주세요.",
    "old_client": "클라이언트가 옛 버전입니다. 새 버전을 받아 주세요.",
    "timeout": "서버가 응답하지 않습니다. 주소(server.txt)와 네트워크를 확인해 주세요.",
    "move_timeout": "수 전달이 늦어지고 있습니다. 연결되면 자동으로 다시 보냅니다.",
    "not_your_turn": "서버와 상태가 달라 다시 맞추는 중입니다.",
    "not_playing": "서버와 상태가 달라 다시 맞추는 중입니다.",
    "bad_request": "서버가 요청을 이해하지 못했습니다. 클라이언트를 최신 버전으로 바꿔 주세요.",
}

CLOSED_TEXT = {
    "gone": "방이 사라졌습니다.",
    "host_timeout": "방장 응답이 없어 방이 닫혔습니다.",
    "both_gone": "양쪽 연결이 끊겨 방이 닫혔습니다.",
    "empty": "방이 닫혔습니다.",
    "finished_ttl": "대국이 끝난 지 오래되어 방이 닫혔습니다.",
    "max_age": "방이 너무 오래되어 닫혔습니다.",
}


class GameState:
    """내 색, 현재 국면, 결과. 화면(GUI/터미널)과 무관한 규칙 처리."""

    def __init__(self, role):
        self.role = role  # "white" / "black"
        self.pos = Position.initial()
        self.last = None  # 마지막 수 (출발, 도착)
        self.last_uci = None  # 마지막 수 ("e2e4" 형식)
        self.result = None  # 화면에 보여줄 결과 문장
        self.winner = None  # "white" / "black" / "draw"
        self.ply = 0  # 지금까지 둔 수의 개수
        self.ended_by_rules = False  # 체크메이트/무승부로 끝남 (서버에 보고해야 함)

    @property
    def white_view(self):
        return self.role != "black"

    @property
    def my_turn(self):
        return self.result is None and self.pos.white_to_move == (self.role == "white")

    def _apply(self, move):
        mover_white = self.pos.white_to_move
        self.pos = self.pos.make_move(move)
        self.last = (move[0], move[1])
        self.last_uci = move_to_uci(move)
        self.ply += 1
        status = self.pos.status()
        if status == "checkmate":
            self.winner = "white" if mover_white else "black"
            self.result = "체크메이트! " + ROLE_KO[self.winner] + " 승리"
        elif status == "stalemate":
            self.winner, self.result = "draw", "스테일메이트 - 무승부"
        elif status == "draw":
            self.winner, self.result = "draw", "무승부"
        if status in ("checkmate", "stalemate", "draw"):
            self.ended_by_rules = True

    def play_local(self, move):
        """내가 둔 수를 적용하고 서버로 보낼 문자열을 돌려준다. 둘 수 없으면 None."""
        if not self.my_turn or move not in self.pos.legal_moves():
            return None
        self._apply(move)
        return move_to_uci(move)

    def apply_uci(self, uci):
        """서버가 알려 준 수를 적용. 규칙으로 끝난 대국이거나 불법 수면 False.

        상대가 나가서 서버가 대국을 끝낸 뒤에도, 늦게 도착한 마지막 수는 화면에 반영해야 하므로 받아 준다.
        """
        if self.ended_by_rules:
            return False
        move = self.pos.find_move(uci)
        if move is None:
            return False
        self._apply(move)
        return True

    def end_by_server(self, winner, reason):
        """상대가 나갔거나 연결이 끊겨 서버가 대국을 끝낸 경우."""
        if self.result is not None:
            return False
        mine = winner == self.role
        if reason == "left":
            text = "상대가 나가서 승리했습니다" if mine else "대국을 포기해 패배했습니다"
        elif reason == "timeout":
            text = "상대의 연결이 끊겨 승리했습니다" if mine else "연결이 끊겨 패배했습니다"
        else:
            text = "대국이 끝났습니다"
        self.result, self.winner = text, winner
        return True


class Session:
    """방 하나(또는 로비)에 대한 클라이언트 쪽 상태."""

    def __init__(self, link, nick="손님"):
        self.link = link
        self.nick = nick
        self.rooms = []
        self.notice = ""  # 마지막으로 보여 줄 안내/오류 문장
        self.online = True
        self._clear_room()

    def _clear_room(self):
        self.phase = "lobby"  # lobby | connecting | waiting | playing | finished
        self.code = None
        self.private = False
        self.game = None
        self.opp_nick = None
        self.opp_connected = True
        self.grace = None
        self._reported = False
        self.online = True

    # ------------------------------------------------------------------ 화면이 부르는 동작
    def refresh_rooms(self):
        self.link.list_rooms()

    def create_room(self, private=False):
        self._clear_room()
        self.notice = ""
        self.phase = "connecting"
        self.link.create(self.nick, private)

    def join_room(self, code):
        self._clear_room()
        self.notice = ""
        self.phase = "connecting"
        self.link.join(code.strip().upper(), self.nick)

    def leave(self):
        """방을 나간다 (대국 중이면 기권패). 어느 단계에서든 부를 수 있다."""
        if self.phase != "lobby":
            self.link.leave()
        self._clear_room()

    def play(self, move):
        """내가 둔 수. 둘 수 없으면 False."""
        if self.phase != "playing" or self.game is None:
            return False
        uci = self.game.play_local(move)
        if uci is None:
            return False
        self.link.send_move(uci)
        self.link.set_ply(self.game.ply)
        self._report_if_over()
        return True

    # ------------------------------------------------------------------ 서버 이벤트 반영
    def poll(self):
        """link.events 를 비워 상태를 갱신하고, 화면이 반응할 변경 목록을 돌려준다.

        항목: ("rooms", 목록) ("phase", 단계) ("moved",) ("notice", 문장) ("error", 오류 코드) ("net", 온라인 여부)
        """
        out = []
        while True:
            try:
                ev = self.link.events.get_nowait()
            except queue.Empty:
                return out
            kind = ev[0]
            if kind == "rooms":
                self.rooms = ev[1]
                out.append(("rooms", self.rooms))
            elif kind == "status":
                out += self._on_status(ev[1])
            elif kind == "opponent_move":
                out += self._on_moves(ev[2] - 1, [ev[1]])
            elif kind == "sync":
                out += self._on_moves(ev[1], ev[2])
            elif kind == "error":
                out += self._on_error(ev[1])
            elif kind == "net":
                self.online = ev[1]
                out.append(("net", ev[1]))

    def _set_phase(self, phase, out):
        if phase != self.phase:
            self.phase = phase
            out.append(("phase", phase))

    def _notify(self, text, out):
        self.notice = text
        out.append(("notice", text))

    def _on_status(self, st):
        out = []
        state = st.get("state")
        if state == "closed":
            if self.phase != "lobby":
                text = CLOSED_TEXT.get(st.get("reason"), "방이 닫혔습니다.")
                self._clear_room()
                out.append(("phase", "lobby"))
                self._notify(text, out)
            return out
        if self.phase == "lobby":
            return out  # 방을 나온 뒤에 늦게 도착한 상태 - 무시
        self.code = st.get("code")
        self.private = bool(st.get("private"))
        self.opp_nick = st.get("opp_nick")
        self.opp_connected = st.get("opp_connected") is not False
        self.grace = st.get("grace")
        if state == "waiting":
            self._set_phase("waiting", out)
            return out
        color = st.get("color")
        if self.game is None and color in ("white", "black"):
            self.game = GameState(color)
            self.link.set_ply(0)
        if state == "playing":
            self._set_phase("playing", out)
        elif state == "finished":
            reason, winner = st.get("reason"), st.get("winner")
            if self.game is not None and reason in ("left", "timeout") and winner in ("white", "black"):
                if self.game.end_by_server(winner, reason):
                    out.append(("moved",))
            elif (self.game is not None and reason == "game_over" and self.game.result is None
                  and st.get("ply") == self.game.ply and winner in ("white", "black", "draw")):
                self.game.end_by_server(winner, reason)  # 서로의 규칙 판정이 어긋난 드문 경우
                out.append(("moved",))
            self._set_phase("finished", out)
        return out

    def _on_moves(self, start, moves):
        """서버가 알려 준 수들 (start 번째부터)을 순서대로 적용."""
        game = self.game
        if game is None:
            return []
        changed = False
        for i, uci in enumerate(moves):
            idx = start + i
            if idx < game.ply:
                continue  # 이미 아는 수 (중복 전달)
            if idx > game.ply or not game.apply_uci(uci):
                break  # 중간이 비었음 - 다음 하트비트의 sync 가 채워 준다
            changed = True
        out = []
        if changed:
            self.link.set_ply(game.ply)
            out.append(("moved",))
            self._report_if_over()
        return out

    def _on_error(self, reason):
        out = [("error", reason)]
        text = ERROR_TEXT.get(reason, f"서버 오류: {reason}")
        if self.phase == "connecting":
            self._clear_room()
            out.append(("phase", "lobby"))
        elif reason in ("not_your_turn", "not_playing") and self.game is not None:
            self.game = GameState(self.game.role)  # 서버의 수 목록으로 처음부터 다시 맞춘다
            self.link.set_ply(0)
            out.append(("moved",))
        self._notify(text, out)
        return out

    def _report_if_over(self):
        g = self.game
        if g is not None and g.ended_by_rules and not self._reported:
            self._reported = True
            self.link.finish(g.winner)

    # ------------------------------------------------------------------ 화면에 보여 줄 문장
    def status_text(self):
        if self.phase == "connecting":
            return "서버에 연결하는 중..."
        prefix = "" if self.online else "서버 응답이 없습니다. 다시 연결하는 중...  "
        if self.phase == "waiting":
            return prefix + f"상대를 기다리는 중 - 방 코드 {self.code}"
        g = self.game
        if g is None:
            return prefix
        if g.result:
            return prefix + g.result
        text = "내 차례" if g.my_turn else "상대 차례 - 기다리는 중"
        if g.pos.in_check():
            text += " (체크!)"
        if not self.opp_connected:
            left = f"{self.grace}초 안에 돌아오지 않으면 승리" if self.grace is not None else "기다리는 중"
            text += f"  |  상대 연결 끊김 - {left}"
        return prefix + text
