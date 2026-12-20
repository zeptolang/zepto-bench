import random


def cases() -> list[str]:
    r = random.Random(202)
    cs = [
        "5 L\n",
        "1 R\n\n   \n\n",
        "1 L\nab ж 🙂🙂 c",
        "4 R\n\n\n  漢字 漢字漢字漢 x yz\n   \n\nконец  \n\n\n",
        "8 C\na bb ccc dddd eeeee ffffff ggggggg hhhhhhhh iiiiiiiii\n",
        "10 L\nno\u00a0break here\u3000wide ok\n",
        "3 C\nabcdefghi j k lmn opqr s\n",
        "12 R\nStraße café\nΩmega ≤ ∞ — “quoted” …\n\n🙂🚀🎉 🎉\n",
    ]
    alphabets = ["abcdefghijklmnopqrstuvwxyz", "абвгдежзиклмнопрстуфхцчшщъыьэюя", "αβγδεζηθικλμν", "漢字仮名交文日本語", "éèüößñçå", "🙂🚀🎉🌍", "0123456789.,;!?-"]

    def text(n, longest):
        parts = []
        for _ in range(n):
            a = r.choice(alphabets)
            ln = longest if r.random() < 0.03 else r.randint(1, 9)
            parts.append("".join(r.choice(a) for _ in range(ln)))
            x = r.random()
            parts.append("\n\n" if x < 0.03 else " \n  \n" if x < 0.04 else "\n" if x < 0.15 else "  " if x < 0.2 else " ")
        return "".join(parts)

    for n, w, a, longest in [(40, 20, "C", 47), (300, 33, "R", 100), (2000, 7, "C", 35), (3000, 72, "L", 200), (5000, 200, "C", 700)]:
        cs.append(f"{w} {a}\n{text(n, longest)}")
    return cs
