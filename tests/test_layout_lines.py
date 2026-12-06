"""Line grouping on synthetic word boxes (no PDF needed)."""

from app.layout.lines import group_lines, segments
from app.layout.types import Word

W, H = 612.0, 792.0


def word(i: int, text: str, x0: float, top: float, h: float = 9.0) -> Word:
    return Word(id=f"p1w{i}", page=1, text=text, x0=x0, top=top, x1=x0 + 6 * len(text), bottom=top + h,
                page_width=W, page_height=H)


def test_offset_sidebar_does_not_chain_rows_together():
    # main column rows every 10.5 pt; a sidebar printed ~5 pt lower sits between them
    words, i = [], 0
    for r, (desc, amt) in enumerate([("On peak", "$41.52"), ("Mid peak", "$17.42"), ("Off peak", "$89.45")]):
        top = 450 + 10.5 * r
        words += [word(i, desc, 40, top), word(i + 1, amt, 380, top)]
        words += [word(i + 2, "·", 420, top + 5 + 4.4, h=0.24), word(i + 3, f"${r}.00", 426, top + 5)]
        i += 4
    lines = group_lines(words, 1)
    main = [ln for ln in lines if ln.x0 < 100]
    assert [ln.text for ln in main] == ["On peak $41.52", "Mid peak $17.42", "Off peak $89.45"]
    side = [ln for ln in lines if ln.x0 >= 400]
    assert len(side) == 3 and all(ln.words[0].text == "·" for ln in side)


def test_same_row_with_small_jitter_stays_one_line():
    words = [word(0, "Total", 40, 100), word(1, "due", 80, 101.2), word(2, "123.45", 380, 99.4)]
    lines = group_lines(words, 1)
    assert len(lines) == 1 and lines[0].text == "Total due 123.45"


def test_bullet_splits_segments():
    words = [word(0, "CTC", 40, 100), word(1, "$0.83", 380, 100), word(2, "·", 420, 104, h=0.24),
             word(3, "$1.93", 426, 99.5)]
    (line,) = group_lines(words, 1)
    assert [[w.text for w in s] for s in segments(line, W)] == [["CTC"], ["$0.83"], ["$1.93"]]
