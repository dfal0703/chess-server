"""창(GUI) 화면 (tkinter). 타이틀 -> 방 만들기 / 방 찾기 -> 대기 -> 대국.

화면 전환은 Session 의 단계(phase)를 따르고, 서버 이벤트는 100ms 마다 Session.poll() 로 반영한다.
좌표 계산(square_at/square_origin)은 game.py 에 있어 tkinter 없이 테스트된다.
"""
import sys
import tkinter as tk
import traceback
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from chess_rules import FILES
from game import ROLE_KO, square_at, square_origin

GLYPH = {"K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘", "P": "♙",
         "k": "♚", "q": "♛", "r": "♜", "b": "♝", "n": "♞", "p": "♟"}
CELL = 64
MARGIN = 22  # 보드 둘레의 좌표 글자 영역
LIGHT, DARK = "#f0d9b5", "#b58863"
LAST_LIGHT, LAST_DARK = "#f6f669", "#baca2b"
SELECT, CHECK = "#7fc97f", "#e8584f"
NICK_MAX = 12
OK_GREEN, BAD_RED = "#2e7d32", "#c62828"


class Screen(ttk.Frame):
    """화면 하나. App.show() 가 보이고 숨긴다."""

    def __init__(self, app):
        super().__init__(app.container)
        self.app = app
        self.msg = None

    def make_msg(self, parent, wrap=440):
        self.msg = ttk.Label(parent, text="", style="Msg.TLabel", wraplength=wrap, justify="center")
        return self.msg

    def set_message(self, text):
        if self.msg is not None:
            self.msg.configure(text=text)

    def on_show(self):
        pass

    def on_hide(self):
        pass

    def refresh(self):
        """100ms 마다 불린다 (상태 문구, 버튼 활성화 갱신)."""


class TitleScreen(Screen):
    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="♞  체스 온라인", style="Title.TLabel").pack(pady=(26, 6))
        ttk.Label(self, text=f"서버  {app.server_text}", style="Sub.TLabel").pack()
        self.server_state = ttk.Label(self, text="", style="Sub.TLabel")
        self.server_state.pack(pady=(2, 18))
        row = ttk.Frame(self)
        row.pack(pady=(0, 18))
        ttk.Label(row, text="닉네임", style="Sub.TLabel").pack(side="left", padx=(0, 8))
        ttk.Entry(row, textvariable=app.nick_var, width=14).pack(side="left")
        for text, command in (("방 만들기", lambda: app.show("create")),
                              ("방 찾기 / 입장", lambda: app.show("join")),
                              ("종료", app.on_close)):
            ttk.Button(self, text=text, style="Big.TButton", width=18, command=command).pack(pady=5)
        self.make_msg(self).pack(pady=(14, 20))

    def on_show(self):
        self.app.root.title("체스 온라인")
        self.app.server_ok = None
        self.app.session.refresh_rooms()  # 서버가 응답하는지 확인

    def refresh(self):
        ok = self.app.server_ok
        text, color = {None: ("● 서버 확인 중...", "gray"), True: ("● 서버 응답 있음", OK_GREEN),
                       False: ("● 서버 응답 없음 - 주소(server.txt)와 네트워크를 확인하세요", BAD_RED)}[ok]
        self.server_state.configure(text=text, foreground=color)


class CreateScreen(Screen):
    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="방 만들기", style="Head.TLabel").pack(pady=(24, 8))
        ttk.Label(self, text="상대가 들어오면 서버가 백/흑을 무작위로 정해요.", style="Sub.TLabel").pack()
        self.private = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text="비공개 방 (목록에 보이지 않고, 코드를 아는 사람만 입장)",
                        variable=self.private).pack(pady=16)
        self.create_btn = ttk.Button(self, text="만들기", style="Big.TButton", width=18, command=self.create)
        self.create_btn.pack(pady=5)
        self.back_btn = ttk.Button(self, text="뒤로", width=18, command=lambda: app.show("title"))
        self.back_btn.pack(pady=5)
        self.make_msg(self).pack(pady=(14, 20))

    def create(self):
        self.app.apply_nick()
        self.app.session.create_room(self.private.get())
        self.set_message("방을 만드는 중...")

    def on_show(self):
        self.set_message("")

    def refresh(self):
        state = "disabled" if self.app.session.phase == "connecting" else "normal"
        self.create_btn.configure(state=state)
        self.back_btn.configure(state=state)


class WaitScreen(Screen):
    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="방이 만들어졌어요", style="Head.TLabel").pack(pady=(24, 4))
        ttk.Label(self, text="친구에게 이 코드를 알려 주세요", style="Sub.TLabel").pack()
        self.code = ttk.Label(self, text="----", style="Code.TLabel")
        self.code.pack(pady=12)
        self.kind = ttk.Label(self, text="", style="Sub.TLabel")
        self.kind.pack()
        ttk.Button(self, text="코드 복사", command=self.copy).pack(pady=(10, 4))
        self.waiting = ttk.Label(self, text="", style="Status.TLabel")
        self.waiting.pack(pady=(16, 6))
        ttk.Button(self, text="방 닫기", style="Big.TButton", width=18, command=self.close).pack(pady=8)
        self.make_msg(self).pack(pady=(8, 20))
        self._ticks = 0

    def on_show(self):
        self._ticks = 0
        self.set_message("")
        self.app.root.title("체스 온라인 - 대기 중")

    def refresh(self):
        s = self.app.session
        self._ticks += 1
        self.code.configure(text=s.code or "----")
        self.kind.configure(text="비공개 방 - 목록에 보이지 않습니다" if s.private else "공개 방 - 방 목록에 표시됩니다")
        if s.online:
            self.waiting.configure(text="상대를 기다리는 중" + "." * (self._ticks // 5 % 4))
        else:
            self.waiting.configure(text="서버 응답이 없습니다. 다시 연결하는 중...")

    def copy(self):
        code = self.app.session.code
        if code:
            self.clipboard_clear()
            self.clipboard_append(code)
            self.set_message("코드를 복사했습니다.")

    def close(self):
        self.app.session.leave()
        self.app.show("title")


class JoinScreen(Screen):
    REFRESH_MS = 3000

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="방 찾기 / 입장", style="Head.TLabel").pack(pady=(20, 8))
        box = ttk.Frame(self)
        box.pack(fill="x")
        self.tree = ttk.Treeview(box, columns=("code", "host", "age"), show="headings", height=8,
                                 selectmode="browse")
        for col, text, width in (("code", "코드", 90), ("host", "방장", 220), ("age", "경과", 90)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="center" if col != "host" else "w")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="x", expand=True)
        scroll.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.join_selected())
        self.empty = ttk.Label(self, text="대기 중인 방이 없어요. 방을 만들거나 코드로 입장하세요.", style="Sub.TLabel")
        self.empty.pack(pady=6)
        row = ttk.Frame(self)
        row.pack(pady=4)
        self.refresh_btn = ttk.Button(row, text="새로고침", command=self.reload)
        self.refresh_btn.pack(side="left", padx=4)
        self.join_btn = ttk.Button(row, text="선택한 방 입장", command=self.join_selected)
        self.join_btn.pack(side="left", padx=4)
        row = ttk.Frame(self)
        row.pack(pady=(14, 4))
        ttk.Label(row, text="코드로 입장", style="Sub.TLabel").pack(side="left", padx=(0, 8))
        self.code_var = tk.StringVar()
        self.code_var.trace_add("write", self._normalize_code)
        entry = ttk.Entry(row, textvariable=self.code_var, width=8, justify="center")
        entry.pack(side="left")
        entry.bind("<Return>", lambda e: self.join_code())
        self.code_btn = ttk.Button(row, text="입장", command=self.join_code)
        self.code_btn.pack(side="left", padx=6)
        self.back_btn = ttk.Button(self, text="뒤로", width=18, command=lambda: app.show("title"))
        self.back_btn.pack(pady=(12, 4))
        self.make_msg(self).pack(pady=(6, 14))
        self._after = None

    def _normalize_code(self, *_):
        text = "".join(ch for ch in self.code_var.get().upper() if ch.isalnum())[:4]
        if text != self.code_var.get():
            self.code_var.set(text)

    def on_show(self):
        self.app.root.title("체스 온라인 - 방 찾기")
        self.set_message("")
        self.set_rooms([])
        self.reload()
        self._schedule()

    def on_hide(self):
        if self._after is not None:
            self.after_cancel(self._after)
            self._after = None

    def _schedule(self):
        self._after = self.after(self.REFRESH_MS, self._auto)

    def _auto(self):
        if self.app.session.phase == "lobby":
            self.reload()
        self._schedule()

    def reload(self):
        self.app.session.refresh_rooms()

    def set_rooms(self, rooms):
        selected = self.tree.selection()
        keep = selected[0] if selected else None
        self.tree.delete(*self.tree.get_children())
        for r in rooms:
            code = str(r.get("code", ""))
            age = int(r.get("age", 0))
            when = f"{age}초 전" if age < 60 else f"{age // 60}분 전"
            self.tree.insert("", "end", iid=code, values=(code, f"{r.get('host', '')} 님의 방", when))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        if rooms:
            self.empty.pack_forget()
        else:
            self.empty.pack(after=self.tree.master, pady=6)

    def join_selected(self):
        selected = self.tree.selection()
        if not selected:
            self.set_message("목록에서 방을 먼저 고르세요.")
            return
        self._join(selected[0])

    def join_code(self):
        code = self.code_var.get().strip()
        if len(code) != 4:
            self.set_message("방 코드는 4글자예요.")
            return
        self._join(code)

    def _join(self, code):
        self.app.apply_nick()
        self.app.session.join_room(code)
        self.set_message("입장하는 중...")

    def refresh(self):
        state = "disabled" if self.app.session.phase == "connecting" else "normal"
        for button in (self.refresh_btn, self.join_btn, self.code_btn, self.back_btn):
            button.configure(state=state)


class GameScreen(Screen):
    def __init__(self, app):
        super().__init__(app)
        size = CELL * 8 + MARGIN * 2
        self.canvas = tk.Canvas(self, width=size, height=size, highlightthickness=0)
        self.canvas.pack(side="left", padx=(0, 16))
        side = ttk.Frame(self)
        side.pack(side="left", fill="y")
        self.me = ttk.Label(side, text="", style="Head.TLabel")
        self.me.pack(anchor="w", pady=(6, 0))
        self.opp = ttk.Label(side, text="", style="Sub.TLabel")
        self.opp.pack(anchor="w")
        self.status = ttk.Label(side, text="", style="Status.TLabel", wraplength=230, justify="left")
        self.status.pack(anchor="w", pady=18)
        self.leave_btn = ttk.Button(side, text="나가기 (기권)", style="Big.TButton", command=self.leave)
        self.leave_btn.pack(anchor="w")
        self.make_msg(side, wrap=230).pack(anchor="w", pady=14)
        self.selected = None
        self.canvas.bind("<Button-1>", self.on_click)

    def on_show(self):
        self.selected = None
        self.set_message("")
        self.redraw()
        self.refresh()

    def refresh(self):
        s = self.app.session
        g = s.game
        if g is None:
            return
        self.me.configure(text=f"내 색: {ROLE_KO[g.role]}")
        self.opp.configure(text=f"상대: {s.opp_nick or '?'}" + ("" if s.opp_connected else "  (연결 끊김)"))
        self.status.configure(text=s.status_text())
        over = s.phase == "finished" or g.result is not None
        self.leave_btn.configure(text="로비로" if over else "나가기 (기권)")
        self.app.root.title(f"체스 - {ROLE_KO[g.role]}  vs {s.opp_nick or '?'}")

    def redraw(self):
        c = self.canvas
        c.delete("all")
        g = self.app.session.game
        if g is None:
            return
        targets = set()
        if self.selected is not None:
            targets = {m[1] for m in g.pos.legal_moves() if m[0] == self.selected}
        check_sq = g.pos.board.index("K" if g.pos.white_to_move else "k") if g.pos.in_check() else None
        for sq in range(64):
            x, y = square_origin(sq, g.white_view, CELL, MARGIN)
            light = (sq % 8 + sq // 8) % 2 == 1
            color = LIGHT if light else DARK
            if g.last and sq in g.last:
                color = LAST_LIGHT if light else LAST_DARK
            if sq == check_sq:
                color = CHECK
            if sq == self.selected:
                color = SELECT
            c.create_rectangle(x, y, x + CELL, y + CELL, fill=color, outline="")
            piece = g.pos.board[sq]
            if piece != ".":
                c.create_text(x + CELL // 2, y + CELL // 2, text=GLYPH[piece], font=("", int(CELL * 0.65)), fill="black")
            if sq in targets:
                c.create_oval(x + CELL * 0.38, y + CELL * 0.38, x + CELL * 0.62, y + CELL * 0.62,
                              fill="#555555", outline="")
        for i in range(8):  # 좌표 글자 (a~h 는 아래, 1~8 은 왼쪽)
            file_name = FILES[i] if g.white_view else FILES[7 - i]
            rank_name = str(8 - i) if g.white_view else str(i + 1)
            c.create_text(MARGIN + i * CELL + CELL // 2, MARGIN + 8 * CELL + MARGIN // 2, text=file_name, fill="gray40")
            c.create_text(MARGIN // 2, MARGIN + i * CELL + CELL // 2, text=rank_name, fill="gray40")

    def on_click(self, event):
        s = self.app.session
        g = s.game
        if s.phase != "playing" or g is None or not g.my_turn:
            return
        sq = square_at(event.x, event.y, g.white_view, CELL, MARGIN)
        if sq is None:
            return
        if self.selected is not None:
            move = g.pos.find_squares(self.selected, sq)  # 승급은 자동으로 퀸
            if move:
                s.play(move)
                self.selected = None
                self.redraw()
                self.refresh()
                return
        piece = g.pos.board[sq]
        mine = piece != "." and piece.isupper() == (g.role == "white")
        self.selected = sq if mine else None
        self.redraw()

    def leave(self):
        s = self.app.session
        playing = s.phase == "playing" and s.game is not None and s.game.result is None
        if playing and not messagebox.askyesno("나가기", "대국 중입니다. 지금 나가면 기권패가 됩니다.\n정말 나갈까요?"):
            return
        s.leave()
        self.app.show("title")


class App:
    def __init__(self, session, server_text):
        self.session = session
        self.server_text = server_text
        self.server_ok = None  # None: 확인 중, True/False: 서버 응답 여부 (타이틀 화면에 표시)
        self.root = tk.Tk()
        self.root.title("체스 온라인")
        self.nick_var = tk.StringVar(value=session.nick)
        self.nick_var.trace_add("write", self._limit_nick)
        self._setup_style()
        self.container = ttk.Frame(self.root, padding=18)
        self.container.pack(fill="both", expand=True)
        self.screens = {"title": TitleScreen(self), "create": CreateScreen(self), "join": JoinScreen(self),
                        "wait": WaitScreen(self), "game": GameScreen(self)}
        self.current = None
        self.show("title")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self.tick)

    # ------------------------------------------------------------------ 설정
    def _setup_style(self):
        base = tkfont.nametofont("TkDefaultFont")

        def make(size, weight="normal"):
            f = base.copy()
            f.configure(size=size, weight=weight)
            return f

        fixed = tkfont.nametofont("TkFixedFont").copy()
        fixed.configure(size=40, weight="bold")
        self._fonts = [make(26, "bold"), make(16, "bold"), make(11), make(13), make(12, "bold"), fixed]  # 참조 유지
        title, head, sub, big, status, code = self._fonts
        style = ttk.Style(self.root)
        if sys.platform.startswith("linux") and "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Title.TLabel", font=title)
        style.configure("Head.TLabel", font=head)
        style.configure("Sub.TLabel", font=sub)
        style.configure("Status.TLabel", font=status)
        style.configure("Code.TLabel", font=code, foreground="#1565c0")
        style.configure("Msg.TLabel", font=sub, foreground=BAD_RED)
        style.configure("Big.TButton", font=big, padding=(18, 8))

    def _limit_nick(self, *_):
        text = self.nick_var.get()
        if len(text) > NICK_MAX:
            self.nick_var.set(text[:NICK_MAX])

    def apply_nick(self):
        self.session.nick = self.nick_var.get().strip()[:NICK_MAX] or "손님"

    # ------------------------------------------------------------------ 화면 전환
    def show(self, name):
        if self.current is not None:
            self.current.pack_forget()
            self.current.on_hide()
        self.current = self.screens[name]
        self.current.pack(fill="both", expand=True)
        self.current.on_show()

    def on_phase(self, phase):
        if phase == "waiting":
            self.show("wait")
        elif phase in ("playing", "finished"):
            if self.current is not self.screens["game"]:
                self.show("game")
        elif phase == "lobby" and self.current in (self.screens["wait"], self.screens["game"]):
            self.show("title")  # 방이 닫혔거나 쫓겨남 (안내 문구는 이어지는 notice 이벤트가 보여 줌)

    # ------------------------------------------------------------------ 반복 처리
    def tick(self):
        try:
            self.handle(self.session.poll())
            self.current.refresh()
        except tk.TclError:
            return  # 창이 닫히는 중
        except Exception:  # 화면 오류 하나로 프로그램이 멈추지 않도록
            traceback.print_exc()
        self.root.after(100, self.tick)

    def handle(self, events):
        notice = None
        for ev in events:
            kind = ev[0]
            if kind == "phase":
                self.on_phase(ev[1])
            elif kind == "rooms":
                self.server_ok = True
                self.screens["join"].set_rooms(ev[1])
            elif kind == "error" and ev[1] == "timeout" and self.session.phase == "lobby":
                self.server_ok = False
            elif kind == "notice":
                notice = ev[1]
            elif kind == "moved":
                self.screens["game"].redraw()
        if notice:
            self.current.set_message(notice)

    def on_close(self):
        s = self.session
        if s.phase == "playing" and s.game is not None and s.game.result is None:
            if not messagebox.askyesno("종료", "대국 중입니다. 지금 종료하면 기권패가 됩니다.\n정말 종료할까요?"):
                return
        s.leave()
        self.root.after(300, self.root.destroy)  # 나가기 요청이 서버에 닿을 짧은 시간


def run(session, server_text):
    if sys.platform == "win32":
        try:  # 고해상도 화면에서 글자가 흐려지지 않게
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App(session, server_text).root.mainloop()
