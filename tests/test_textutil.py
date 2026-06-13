from swarm.textutil import head_tail


def test_short_text_unchanged():
    assert head_tail("hello", head=10, tail=10) == "hello"


def test_exact_fit_unchanged():
    text = "a" * 20
    assert head_tail(text, head=10, tail=10) == text


def test_long_text_keeps_head_and_tail():
    text = "START" + "x" * 100 + "END"
    out = head_tail(text, head=5, tail=3)
    assert out.startswith("START")
    assert out.endswith("END")
    assert "[100 chars omitted]" in out


def test_default_budget():
    text = "h" * 2000 + "m" * 2000 + "t" * 2000
    out = head_tail(text)
    assert out.startswith("h" * 1500)
    assert out.endswith("t" * 1500)
    assert "[3000 chars omitted]" in out
