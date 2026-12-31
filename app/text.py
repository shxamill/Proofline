def line_range(start: int, end: int) -> str:
    return f"Line {start}" if start == end else f"Lines {start}–{end}"
