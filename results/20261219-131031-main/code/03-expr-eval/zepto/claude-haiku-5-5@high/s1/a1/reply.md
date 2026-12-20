The evaluator is a recursive-descent parser over the line's bytes. It uses `big` arithmetic so intermediate values can't trap, and a flag records division by zero. Syntax errors are raised with `fail` and caught per line, so a syntax error takes precedence over a division by zero. I haven't compiled or run it.

```zepto
struct Parser {
    b: [int]
    pos: int = 0
    dz: bool = false

    fn skip(self) {
        while self.pos < len(self.b) and (self.b[self.pos] == 32 or self.b[self.pos] == 9) {
            self.pos += 1
        }
    }

    fn peek(self) -> int {
        self.skip()
        if self.pos >= len(self.b) {
            return -1
        }
        return self.b[self.pos]
    }

    fn expr(self) -> big {
        let v = self.term()
        let c = self.peek()
        while c == 43 or c == 45 {
            self.pos += 1
            let r = self.term()
            if c == 43 {
                v = v + r
            } else {
                v = v - r
            }
            c = self.peek()
        }
        return v
    }

    fn term(self) -> big {
        let v = self.unary()
        let c = self.peek()
        while c == 42 or c == 47 or c == 37 {
            self.pos += 1
            let r = self.unary()
            if c == 42 {
                v = v * r
            } elif r == big(0) {
                self.dz = true
                v = big(0)
            } elif c == 47 {
                v = trunc_div(v, r)
            } else {
                v = trunc_mod(v, r)
            }
            c = self.peek()
        }
        return v
    }

    fn unary(self) -> big {
        let c = self.peek()
        if c == 45 {
            self.pos += 1
            let u = self.unary()
            return big(0) - u
        }
        return self.primary()
    }

    fn primary(self) -> big {
        let c = self.peek()
        if c == 40 {
            self.pos += 1
            let v = self.expr()
            if self.peek() != 41 {
                fail("syntax")
            }
            self.pos += 1
            return v
        }
        if c < 48 or c > 57 {
            fail("syntax")
        }
        let v = big(0)
        while self.pos < len(self.b) and self.b[self.pos] >= 48 and self.b[self.pos] <= 57 {
            v = v * big(10) + big(self.b[self.pos] - 48)
            self.pos += 1
        }
        return v
    }
}

fn main() {
    for line in read_lines() {
        let p = Parser(line.bytes())
        try {
            let v = p.expr()
            if p.peek() != -1 {
                fail("syntax")
            }
            if p.dz {
                print("ERROR division by zero")
            } else {
                print(v)
            }
        } catch e {
            print("ERROR syntax")
        }
    }
}
```