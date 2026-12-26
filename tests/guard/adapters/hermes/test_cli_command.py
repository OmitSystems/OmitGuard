import argparse


def parse(ctx, argv):
    setup, handler = ctx.cli["omit"]
    p = argparse.ArgumentParser()
    setup(p)
    p.set_defaults(func=handler)
    return p.parse_args(argv)


def test_trace_is_cli_not_tool(ctx):
    assert "omit" in ctx.cli and not any("trace" in n for n in ctx.tools)


def test_trace_delegates_to_human_cli_and_returns_none(ctx, monkeypatch, capsys):
    from omit_guard import cli as guard_cli
    seen = []

    def fake(argv=None, **k):
        seen.append(argv)
        print("OUT")
        return 0
    monkeypatch.setattr(guard_cli, "main", fake)
    a = parse(ctx, ["trace", "PERSON_1"])
    assert a.func(a) is None
    assert seen == [["trace", "PERSON_1"]]
    assert "OUT" in capsys.readouterr().out
    b = parse(ctx, ["trace"])
    b.func(b)
    assert seen[-1] == ["trace", "--session"]


def test_trace_refuses_when_not_tty(ctx, capsys):
    a = parse(ctx, ["trace", "PERSON_1"])
    assert a.func(a) is None
    cap = capsys.readouterr()
    assert "human terminal" in cap.err and "PERSON_1" not in cap.out


import pytest


@pytest.mark.parametrize("var", ["HERMES_AGENT", "AI_AGENT", "HERMES_SESSION_ID"])
def test_trace_refused_inside_hermes_agent_shell(ctx, monkeypatch, capsys, var):
    from omit_guard import cli as guard_cli
    monkeypatch.setattr(guard_cli, "main", lambda *a, **k: (_ for _ in ()).throw(AssertionError("reached")))
    monkeypatch.setenv(var, "1")
    a = parse(ctx, ["trace", "PERSON_1"])
    assert a.func(a) is None
    assert "human terminal" in capsys.readouterr().err
