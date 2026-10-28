"""체스 규칙 (표준 라이브러리만 사용).

칸 번호: a1=0, b1=1, ..., h8=63.  기물: 대문자=백, 소문자=흑, '.'=빈칸.
수(move)는 (출발, 도착, 승급) 튜플이며 승급은 '' 또는 'q','r','b','n'.
"""

FILES = "abcdefgh"
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
KING_STEPS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
DIAGONALS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
STRAIGHTS = ((1, 0), (-1, 0), (0, 1), (0, -1))

# 이 칸에서 출발하거나 이 칸에 도착하는 수는 해당 캐슬링 권리를 없앤다
CASTLE_MASK = {4: "KQ", 0: "Q", 7: "K", 60: "kq", 56: "q", 63: "k"}


def parse_square(name):
    """'e4' -> 28. 형식이 틀리면 None."""
    if len(name) != 2 or name[0] not in FILES or name[1] not in "12345678":
        return None
    return (int(name[1]) - 1) * 8 + FILES.index(name[0])


def square_name(sq):
    return FILES[sq % 8] + str(sq // 8 + 1)


def move_to_uci(move):
    return square_name(move[0]) + square_name(move[1]) + move[2]


def _on(f, r):
    return 0 <= f < 8 and 0 <= r < 8


class Position:
    """한 판의 현재 상태. 만들어진 뒤에는 바꾸지 않고, make_move가 새 Position을 돌려준다."""

    def __init__(self, board, white_to_move, castling, ep, halfmove=0, fullmove=1):
        self.board = board
        self.white_to_move = white_to_move
        self.castling = castling
        self.ep = ep
        self.halfmove = halfmove
        self.fullmove = fullmove
        self._legal = None

    @classmethod
    def initial(cls):
        return cls.from_fen(START_FEN)

    @classmethod
    def from_fen(cls, fen):
        parts = fen.split()
        board = ["."] * 64
        for i, row in enumerate(parts[0].split("/")):
            rank, f = 7 - i, 0
            for ch in row:
                if ch.isdigit():
                    f += int(ch)
                else:
                    board[rank * 8 + f] = ch
                    f += 1
        castling = "" if parts[2] == "-" else parts[2]
        ep = None if parts[3] == "-" else parse_square(parts[3])
        half = int(parts[4]) if len(parts) > 4 else 0
        full = int(parts[5]) if len(parts) > 5 else 1
        return cls(board, parts[1] == "w", castling, ep, half, full)

    # --- 공격 판정 -------------------------------------------------------
    def is_attacked(self, sq, by_white):
        b = self.board
        f, r = sq % 8, sq // 8
        pawn, knight, king, bishop, rook, queen = "PNKBRQ" if by_white else "pnkbrq"
        pr = r - 1 if by_white else r + 1
        for df in (-1, 1):
            if _on(f + df, pr) and b[pr * 8 + f + df] == pawn:
                return True
        for df, dr in KNIGHT_STEPS:
            if _on(f + df, r + dr) and b[(r + dr) * 8 + f + df] == knight:
                return True
        for df, dr in KING_STEPS:
            if _on(f + df, r + dr) and b[(r + dr) * 8 + f + df] == king:
                return True
        for steps, sliders in ((DIAGONALS, (bishop, queen)), (STRAIGHTS, (rook, queen))):
            for df, dr in steps:
                x, y = f + df, r + dr
                while _on(x, y):
                    p = b[y * 8 + x]
                    if p != ".":
                        if p in sliders:
                            return True
                        break
                    x, y = x + df, y + dr
        return False

    def in_check(self):
        king = "K" if self.white_to_move else "k"
        return self.is_attacked(self.board.index(king), not self.white_to_move)

    # --- 수 생성 ---------------------------------------------------------
    def _pawn_moves(self, frm, to, promote):
        if promote:
            for p in "qrbn":
                yield (frm, to, p)
        else:
            yield (frm, to, "")

    def _castling_moves(self, sq):
        white = self.white_to_move
        base = 0 if white else 56
        if sq != base + 4:
            return
        enemy = not white
        if self.is_attacked(sq, enemy):
            return
        b = self.board
        rook = "R" if white else "r"
        k, q = ("K", "Q") if white else ("k", "q")
        if (k in self.castling and b[base + 7] == rook
                and b[base + 5] == "." and b[base + 6] == "."
                and not self.is_attacked(base + 5, enemy)
                and not self.is_attacked(base + 6, enemy)):
            yield (sq, base + 6, "")
        if (q in self.castling and b[base] == rook
                and b[base + 1] == "." and b[base + 2] == "." and b[base + 3] == "."
                and not self.is_attacked(base + 3, enemy)
                and not self.is_attacked(base + 2, enemy)):
            yield (sq, base + 2, "")

    def _pseudo_moves(self):
        b = self.board
        white = self.white_to_move
        for sq in range(64):
            p = b[sq]
            if p == "." or p.isupper() != white:
                continue
            f, r = sq % 8, sq // 8
            kind = p.upper()
            if kind == "P":
                d = 1 if white else -1
                last = 7 if white else 0
                r1 = r + d
                if b[r1 * 8 + f] == ".":
                    yield from self._pawn_moves(sq, r1 * 8 + f, r1 == last)
                    if r == (1 if white else 6) and b[(r + 2 * d) * 8 + f] == ".":
                        yield (sq, (r + 2 * d) * 8 + f, "")
                for df in (-1, 1):
                    if 0 <= f + df < 8:
                        to = r1 * 8 + f + df
                        t = b[to]
                        if (t != "." and t.isupper() != white) or to == self.ep:
                            yield from self._pawn_moves(sq, to, r1 == last)
            elif kind in "NK":
                for df, dr in (KNIGHT_STEPS if kind == "N" else KING_STEPS):
                    x, y = f + df, r + dr
                    if _on(x, y):
                        t = b[y * 8 + x]
                        if t == "." or t.isupper() != white:
                            yield (sq, y * 8 + x, "")
                if kind == "K":
                    yield from self._castling_moves(sq)
            else:
                dirs = DIAGONALS if kind == "B" else STRAIGHTS if kind == "R" else DIAGONALS + STRAIGHTS
                for df, dr in dirs:
                    x, y = f + df, r + dr
                    while _on(x, y):
                        t = b[y * 8 + x]
                        if t == ".":
                            yield (sq, y * 8 + x, "")
                        else:
                            if t.isupper() != white:
                                yield (sq, y * 8 + x, "")
                            break
                        x, y = x + df, y + dr

    def make_move(self, move):
        frm, to, promo = move
        b = self.board[:]
        piece = b[frm]
        white = piece.isupper()
        captured = b[to]
        b[to], b[frm] = piece, "."
        ep = None
        reset_clock = captured != "."
        if piece.upper() == "P":
            reset_clock = True
            if to == self.ep and captured == "." and frm % 8 != to % 8:
                b[to + (-8 if white else 8)] = "."
            if abs(to - frm) == 16:
                ep = (frm + to) // 2
            if promo:
                b[to] = promo.upper() if white else promo.lower()
        elif piece.upper() == "K" and abs(to - frm) == 2:
            if to > frm:
                b[frm + 1], b[frm + 3] = b[frm + 3], "."
            else:
                b[frm - 1], b[frm - 4] = b[frm - 4], "."
        rights = self.castling
        for s in (frm, to):
            for c in CASTLE_MASK.get(s, ""):
                rights = rights.replace(c, "")
        return Position(b, not white, rights, ep,
                        0 if reset_clock else self.halfmove + 1,
                        self.fullmove + (0 if white else 1))

    def legal_moves(self):
        if self._legal is None:
            white = self.white_to_move
            king = "K" if white else "k"
            result = []
            for m in self._pseudo_moves():
                nxt = self.make_move(m)
                if not nxt.is_attacked(nxt.board.index(king), not white):
                    result.append(m)
            self._legal = result
        return self._legal

    # --- 입력 해석 / 상태 ------------------------------------------------
    def find_squares(self, frm, to, promo=""):
        """출발->도착에 해당하는 합법 수. 승급 수에 승급 기물이 없으면 퀸."""
        cands = [m for m in self.legal_moves() if m[0] == frm and m[1] == to]
        if len(cands) > 1:
            promo = promo or "q"
        for m in cands:
            if m[2] == promo:
                return m
        return None

    def find_move(self, text):
        """'e2e4', 'e2 e4', 'e7e8q' 같은 문자열 -> 합법 수 또는 None."""
        text = text.strip().lower().replace(" ", "").replace("-", "")
        if len(text) not in (4, 5):
            return None
        frm, to = parse_square(text[:2]), parse_square(text[2:4])
        if frm is None or to is None:
            return None
        return self.find_squares(frm, to, text[4] if len(text) == 5 else "")

    def _insufficient_material(self):
        others = [p for p in self.board if p not in ".Kk"]
        return not others or (len(others) == 1 and others[0] in "BNbn")

    def status(self):
        """'ongoing' | 'checkmate' | 'stalemate' | 'draw'"""
        if not self.legal_moves():
            return "checkmate" if self.in_check() else "stalemate"
        if self.halfmove >= 100 or self._insufficient_material():
            return "draw"
        return "ongoing"
