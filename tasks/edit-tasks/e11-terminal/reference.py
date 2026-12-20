import re
import sys

ESCAPES = {"e": "\x1b", "n": "\n", "r": "\r", "b": "\b", "t": "\t", "a": "\a", "\\": "\\"}
DEFAULT = (False, False, False, None, None)  # bold, underline, reverse, fg, bg


class Terminal:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.history = []
        self.bells = 0
        self.reset()

    def reset(self):
        self.style = DEFAULT
        self.cells = [self.blank_row() for _ in range(self.h)]
        self.x = self.y = 0
        self.flag = False
        self.top, self.bottom = 0, self.h - 1
        self.saved = (0, 0, False, DEFAULT)
        self.autowrap = self.visible = True
        self.stops = set(range(0, self.w, 8))
        self.main = None    # what was put aside while the alternate screen is active

    def blank(self):
        return " ", (False, False, False, None, self.style[4])

    def blank_row(self):
        return [self.blank()] * self.w

    def scroll_up(self, k, top=None, keep=True):
        if top is None:
            top = self.top
        k = min(k, self.bottom - top + 1)
        gone = self.cells[top:top + k]
        self.cells[top:self.bottom + 1] = self.cells[top + k:self.bottom + 1] + [self.blank_row() for _ in range(k)]
        if keep and top == 0 and self.main is None:
            self.history += ["".join(c for c, _ in row) for row in gone]

    def scroll_down(self, k, top=None):
        if top is None:
            top = self.top
        k = min(k, self.bottom - top + 1)
        self.cells[top:self.bottom + 1] = [self.blank_row() for _ in range(k)] + self.cells[top:self.bottom + 1 - k]

    def line_down(self):
        if self.y == self.bottom:
            self.scroll_up(1)
        elif self.y < self.h - 1:
            self.y += 1

    def line_up(self):
        if self.y == self.top:
            self.scroll_down(1)
        elif self.y > 0:
            self.y -= 1

    def put(self, ch):
        if self.flag:
            self.x = 0
            self.line_down()
            self.flag = False
        self.cells[self.y][self.x] = (ch, self.style)
        if self.x < self.w - 1:
            self.x += 1
        elif self.autowrap:
            self.flag = True

    def control(self, ch):
        if ch == "\a":
            self.bells += 1
            return
        self.flag = False
        if ch == "\r":
            self.x = 0
        elif ch == "\n":
            self.line_down()
        elif ch == "\b":
            self.x = max(0, self.x - 1)
        else:
            self.x = min((s for s in self.stops if s > self.x), default=self.w - 1)

    def escape(self, ch):
        if ch == "7":
            self.saved = (self.x, self.y, self.flag, self.style)
        elif ch == "8":
            self.x, self.y, self.flag, self.style = self.saved
        elif ch == "c":
            self.reset()
        elif ch == "H":
            self.stops.add(self.x)
        elif ch in "DEM":
            self.flag = False
            if ch == "E":
                self.x = 0
            self.line_up() if ch == "M" else self.line_down()

    def command(self, params, cmd):
        private = params.startswith("?")
        if not re.fullmatch(r"[0-9]{0,9}(;[0-9]{0,9})*", params[private:]):
            return
        nums = [int(p) if p else 0 for p in params[private:].split(";")]
        if private:
            if cmd in "hl":
                for p in nums:
                    if p == 7:
                        self.autowrap = cmd == "h"
                        if cmd == "l":
                            self.flag = False
                    elif p == 25:
                        self.visible = cmd == "h"
                    elif p == 1049:
                        self.alternate(cmd == "h")
            return
        n = nums[0] or 1
        m = (nums[1] if len(nums) > 1 else 0) or 1
        row = self.cells[self.y]
        x, y, w = self.x, self.y, self.w
        if cmd in "ABCDEFGHdf":
            self.flag = False
            if cmd in "AF":
                self.y = max(self.top if y >= self.top else 0, y - n)
            elif cmd in "BE":
                self.y = min(self.bottom if y <= self.bottom else self.h - 1, y + n)
            elif cmd == "C":
                self.x = min(w - 1, x + n)
            elif cmd == "D":
                self.x = max(0, x - n)
            elif cmd == "G":
                self.x = min(w, n) - 1
            else:
                self.y = min(self.h, n) - 1
                if cmd != "d":
                    self.x = min(w, m) - 1
            if cmd in "EF":
                self.x = 0
        elif cmd == "@":
            n = min(n, w - x)
            row[x:] = [self.blank()] * n + row[x:w - n]
        elif cmd == "P":
            n = min(n, w - x)
            row[x:] = row[x + n:] + [self.blank()] * n
        elif cmd == "X":
            n = min(n, w - x)
            row[x:x + n] = [self.blank()] * n
        elif cmd in "LM":
            if self.top <= y <= self.bottom:
                if cmd == "L":
                    self.scroll_down(n, y)
                else:
                    self.scroll_up(n, y, False)
                self.x = 0
                self.flag = False
        elif cmd == "S":
            self.scroll_up(n)
        elif cmd == "T":
            self.scroll_down(n)
        elif cmd in "JK":
            n = nums[0]
            if n > 2:
                return
            a = 0 if n else x
            b = x + 1 if n == 1 else w
            row[a:b] = [self.blank()] * (b - a)
            if cmd == "J":
                for i in range(0 if n else y + 1, y if n == 1 else self.h):
                    if i != y:
                        self.cells[i] = self.blank_row()
        elif cmd == "r":
            bottom = nums[1] if len(nums) > 1 else 0
            if bottom == 0 or bottom > self.h:
                bottom = self.h
            if n < bottom:
                self.top, self.bottom = n - 1, bottom - 1
                self.x = self.y = 0
                self.flag = False
        elif cmd == "m":
            self.change_style(nums)
        elif cmd == "g":
            if nums[0] == 0:
                self.stops.discard(x)
            elif nums[0] == 3:
                self.stops.clear()

    def alternate(self, on):
        if on and self.main is None:
            self.main = (self.cells, self.x, self.y, self.flag, self.style)
            self.cells = [self.blank_row() for _ in range(self.h)]
        elif not on and self.main is not None:
            self.cells, self.x, self.y, self.flag, self.style = self.main
            self.main = None

    def change_style(self, nums):
        st = list(self.style)
        i = 0
        while i < len(nums):
            p = nums[i]
            i += 1
            if p == 0:
                st = list(DEFAULT)
            elif p in (1, 4, 7):
                st[(1, 4, 7).index(p)] = True
            elif p in (22, 24, 27):
                st[(22, 24, 27).index(p)] = False
            elif p in (38, 48):
                if len(nums) < i + 2 or nums[i] != 5:
                    break
                if nums[i + 1] <= 255:
                    st[3 if p == 38 else 4] = nums[i + 1]
                i += 2
            else:
                for base, k in ((30, 3), (40, 4)):
                    if base <= p <= base + 7:
                        st[k] = p - base
                    elif p == base + 9:
                        st[k] = None
                    elif base + 60 <= p <= base + 67:
                        st[k] = p - base - 52
        self.style = tuple(st)

    def feed(self, s):
        i, n = 0, len(s)
        while i < n:
            ch = s[i]
            i += 1
            if ch >= " ":
                self.put(ch)
            elif ch != "\x1b":
                self.control(ch)
            elif i < n and s[i] >= " ":
                ch = s[i]
                i += 1
                if ch != "[":
                    self.escape(ch)
                    continue
                j = i
                while j < n and " " <= s[j] <= "?":
                    j += 1
                if j < n and s[j] >= "@":
                    self.command(s[i:j], s[j])
                    j += 1
                i = j

    def report(self):
        out = [f"cursor {self.x} {self.y} {'visible' if self.visible else 'hidden'}{' wrap' if self.flag else ''}{' alt' if self.main else ''}"]
        out.append(f"bells {self.bells}")
        out.append(f"history {len(self.history)}")
        out += [f"|{x}|" for x in self.history]
        out.append("screen")
        out += ["|" + "".join(c for c, _ in row) + "|" for row in self.cells]
        out.append("styles")
        for y, row in enumerate(self.cells):
            x = 0
            while x < self.w:
                st = row[x][1]
                a = x
                while x < self.w and row[x][1] == st:
                    x += 1
                if st != DEFAULT:
                    words = [w for w, on in zip(("bold", "underline", "reverse"), st) if on]
                    words += [f"{w}={v}" for w, v in zip(("fg", "bg"), st[3:]) if v is not None]
                    out.append(f"{y} {a}-{x - 1}: {' '.join(words)}")
        return "".join(x + "\n" for x in out)


def solve(data: str) -> str:
    head, _, rest = data.partition("\n")
    w, h = map(int, head.split())
    stream = re.sub(r"\\(.)", lambda m: ESCAPES[m.group(1)], rest.replace("\n", ""))
    t = Terminal(w, h)
    t.feed(stream)
    return t.report()


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
