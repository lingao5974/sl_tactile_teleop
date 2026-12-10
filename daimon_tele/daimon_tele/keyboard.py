#!/usr/bin/env python3

import select
import sys
import termios
import tty
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def raw_terminal() -> Iterator[None]:
    """进入终端 raw 模式，便于单键控制。"""

    if not sys.stdin.isatty():
        yield
        return
    old_attrs = termios.tcgetattr(sys.stdin)
    try:
        tty.setcbreak(sys.stdin.fileno())
        yield
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_attrs)


def read_key(timeout_s: float = 0.02) -> str | None:
    """非阻塞读取一个按键，Enter 统一返回 enter。"""

    if not sys.stdin.isatty():
        return None
    ready, _, _ = select.select([sys.stdin], [], [], timeout_s)
    if not ready:
        return None
    ch = sys.stdin.read(1)
    if ch in ("\n", "\r"):
        return "enter"
    return ch.lower()
