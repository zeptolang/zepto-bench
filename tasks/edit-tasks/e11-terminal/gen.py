import random

WORDS = ["hello", "ls -la", "a", "x=1;", "[ok]", "\\\\", "wide word list", "7", "mmm", "?25h", "~", "|", "end."]
ODD = ["\\e", "\\e[", "\\e[5", "\\e[1;2", "\\e[?", "\\eZ", "\\e#", "\\e[5q", "\\e[?5A", "\\e[1:2m", "\\e[ 1m", "\\e[>1m", "\\e[4h", "\\e[7l", "\\e[3J", "\\e[9K", "\\e[1?2H", "\\e[12$p", "\\e\\\\", "\\e[?7;25;1m", "\\e[<"]


def num(r, size):
    k = r.random()
    if k < 0.25:
        return ""
    if k < 0.3:
        return r.choice(["0", "00", "999999999", "07"])
    return str(r.randint(1, size + 1))


def style(r):
    out = []
    for _ in range(r.choice([0, 1, 1, 2, 3])):
        k = r.random()
        if k < 0.2:
            out.append(r.choice(["", "0"]))
        elif k < 0.45:
            out.append(r.choice(["1", "4", "7", "22", "24", "27", "3", "21", "04"]))
        elif k < 0.8:
            out.append(str(r.choice([30, 40, 90, 100]) + r.choice([0, 1, 4, 7, 8, 9])))
        else:
            out.append(r.choice(["38;5;", "48;5;", "38;5", "48", "38;2;1;2;3", "38;5;300", "48;5;255", "38;5;1", "48;5;4;1", "38;1;4"]))
    return "\\e[" + ";".join(out) + "m"


def piece(r, w, h, mix):
    k = r.choices(range(len(mix)), mix)[0]
    if k == 0:
        return r.choice(WORDS) + r.choice(["", " "])
    if k == 1:
        return "".join(r.choice("abcdefgh .") for _ in range(r.randint(1, 2 * w)))
    if k == 2:
        return r.choice(["\\r\\n", "\\r\\n", "\\n", "\\r", "\\b", "\\t", "\\a", "\\b\\b\\b"])
    if k == 3:
        return style(r)
    if k == 4:
        c = r.choice("ABCDEFGdHHHf")
        return f"\\e[{num(r, w)};{num(r, w)}{c}" if c in "Hf" else f"\\e[{num(r, h)}{c}"
    if k == 5:
        c = r.choice("@PXLMSTJKJK")
        return f"\\e[{r.choice(['', '0', '1', '2']) if c in 'JK' else num(r, h)}{c}"
    if k == 6:
        return r.choice(["\\e7", "\\e8", "\\eD", "\\eM", "\\eM", "\\eE", "\\e7", "\\e8"] + ["\\ec"] * (r.random() < 0.15))
    if k == 7:
        if r.random() < 0.6:
            return r.choice([f"\\e[{num(r, h)};{num(r, h)}r", f"\\e[{num(r, h // 2)}r", "\\e[r", f"\\e[{r.randint(1, h)};{r.randint(1, h)}r"])
        return f"\\e[?{r.choice(['7', '25', '7;25', '7', '1', ''])}{r.choice('hhl')}"
    if k == 9:
        return r.choice(["\\t", "\\t", "\\t", "\\eH", "\\eH", "\\e[g", "\\e[g", "\\e[0g", "\\e[3g", "\\e[5g", "\\e[;3g", "\\e[?3g", "\\e[1g"])
    if k == 10:
        return r.choice(["\\e[?1049h", "\\e[?1049h", "\\e[?1049l", "\\e[?1049l", "\\e[?1049l", "\\e[?7;1049h", "\\e[?1049;7l", "\\e[?25;1049l", "\\e[1049h", "\\e[?1049;1049h", "\\e[?1048h"])
    return r.choice(ODD)


MIX = [10, 3, 8, 6, 6, 6, 3, 1.5, 1]


def make(r, w, h, n, mix=MIX):
    out = [f"{w} {h}"]
    line = ""
    for _ in range(n):
        line += piece(r, w, h, mix)
        if len(line) > 70 and not line.endswith(" "):
            out.append(line)
            line = ""
    out.append(line.rstrip(" "))
    return "\n".join(out) + "\n"


def old_cases() -> list[str]:
    r = random.Random(7111)
    cs = [
        "1 1\n",
        "1 1\na\\tb\\bc\\e[7mdd\\e[5;5H\\e[1;1r\\eMe\n",
        # the wrap flag
        "5 3\nabcde\\a\\e[1m\\e[K\\e[1;1Xf\\r\\n12345\\b!\\e[2;5Hxy\n",
        "5 3\nabcde\\e7\\rZ\\e8Y\\e[3;4Hpq\\e[?7lrst\\e[?7hu\\e[?7lv\\nw\n",
        "4 2\nabcd\\e[Aefgh\\e[mijkl\\e[Cm\n",
        "4 3\nabcd\\e[9999r!\\e[5;1r?\\e[2;2r.\\e[0;0r,\n",
        # regions: what reaches the history, lines outside, limits of the cursor
        "6 6\n1\\r\\n2\\r\\n3\\r\\n4\\r\\n5\\r\\n6\\e[2;4r\\e[4;1H\\nA\\nB\\e[6;1H\\nC\\e[5;1H\\e[9A<\\e[1;2H\\e[9B>\\e[6;3H\\e[L\\e[M#\\e[3;3H\\e[Lins\\e[2;1H\\e[2M\\e[1;3r\\e[3;1H\\n\\e[2S\\e[T\\eM\\eM\\eM\\eMtop\n",
        "8 4\nabcdefgh\\e[41m\\e[1;3H\\e[2@\\e[2;1Hijklmnop\\e[2;3H\\e[3P\\e[45m\\e[3;2Hqrstuv\\e[3;4H\\e[1K\\e[46m\\e[2;7H\\e[J\\e[m\\e[1;8H\\e[1J\n",
        "20 3\n\\e[1;4;7;38;5;200;48;5;17mA\\e[22mB\\e[24mC\\e[27mD\\e[39mE\\e[49mF\\e[;1mG\\e[38;5mH\\e[38;7mI\\e[4;48;1;7mJ\\e[38;5;256;7mK\\e[0;97;100mL\\e[98;108;29mM\\e[38;5;;1mN\\e[mO\n",
        "10 3\nab\\e[3\\ncd\\e\\re\\e[\\e[1mf\\e[1;\\ag\\e\\eEh\\e[!pi\\e[ qj\\e[1;2\n",
    ]
    cs.append(make(r, 10, 4, 150))
    cs.append(make(r, 7, 5, 300))
    cs.append(make(r, 24, 8, 500, [6, 2, 6, 6, 8, 10, 4, 3, 2]))
    cs.append(make(r, 80, 24, 4000))
    cs.append(make(r, 200, 100, 3000, [10, 6, 6, 6, 8, 8, 3, 0.7, 1]))
    # a long plain log with colours
    rows = ["80 25"]
    for i in range(2600):
        rows.append(f"\\e[{r.choice(['32', '1;33', '2', ''])}m{i:05d}\\e[0m\\t{r.choice(WORDS)} {r.choice(WORDS).strip()}" + "." * r.randint(0, 60) + "\\r\\n")
    cs.append("\n".join(rows) + "\n")
    return cs


def fuzz(r):
    mix = MIX + [r.choice([0, 3, 8]), r.choice([0, 1.5, 4])]
    return make(r, r.choice([1, 3, 10, 20, 40]), r.randint(1, 8), r.choice([40, 150, 400]), mix)


def cases() -> list[str]:
    r = random.Random(8111)
    old = old_cases()
    cs = [old[2], old[5], old[6], old[8], old[12]]
    cs += [
        # tab stops: none, at the cursor, in the last column; the wrap flag; ESC 7 and 8 do not save them
        "30 4\n\\ta\\tb\\tc\\td\\r\\n\\e[3g\\tx\\r\\e[4C\\eH\\e[9C\\eH\\r\\t1\\t2\\t3\\r\\n\\t\\e[g\\r\\ta\\e7\\e[3g\\e8\\tb\\r\\n\\eH\\t\\eH\\r\\tz\n",
        "12 5\n\\e[1;9H\\e[g\\r\\tabc\\e[1;12Hx\\eH\\e[gy\\e[0gz\\e[2g\\e[99;0g\\t\\e[?0g!\\r\\n\\e[1;4H\\eH\\e[H\\t.\\b\\b\\t,\n",
        "1 2\n\\t\\eH\\ta\\t\\e[gb\\e[3g\\tc\\e[?1049hd\\e[?1049l\n",
        # alternate screen: what is shared, what comes back; the background of the blanks; twice on or off
        "10 4\n\\e[31mmain\\e[?1049l\\e[42m\\e[?1049h\\e7\\e[1;1Halt\\e[?1049h\\e[m\\e[2;3r\\e[?25l\\e[?7l\\a\\eH\\e[?1049lX\\e[?1049l\\e[4;1H\\n\\e[3;1H\\n\\n\\e8Y\\r\\tT\n",
        "5 3\nabcde\\e[?1049h\\r\\nf\\e[?7l\\e[?1049l\\e7g\\e[?7hhijk\\e8\\e[?1049hZ\n",
        # the history does not grow; scrolling with a region; ESC c inside the alternate screen
        "10 3\n1\\r\\n2\\r\\n3\\r\\n4\\r\\n\\e[?1049h5\\r\\n6\\r\\n7\\r\\n8\\e[2S\\e[?1049l9\\r\\n\\e[3g\\e[?1049hgone\\ec\\e[?1049lnew\\r\\n\\n\\n\\e[7m\\e[?1049h\\e[S\\e[1;2r\\n\\n\\n\\e[mT\\tU\n",
    ]
    cs.append(make(r, 20, 4, 200, MIX + [10, 0]))
    cs.append(make(r, 9, 5, 300, MIX + [2, 5]))
    cs.append(make(r, 33, 8, 600, [6, 2, 6, 6, 8, 10, 4, 3, 2, 6, 5]))
    cs.append(make(r, 120, 30, 4000, MIX + [4, 1]))
    return cs
