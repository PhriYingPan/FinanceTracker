"""Plain-text table rendering for terminal output."""

from __future__ import annotations

MISSING = "—"

SCALES = {
    "raw": (1.0, ""),
    "thousands": (1e3, "thousands"),
    "millions": (1e6, "millions"),
    "billions": (1e9, "billions"),
}


def choose_scale(values: list[float]) -> str:
    """Pick one scale for a whole table so columns stay comparable."""
    magnitudes = [abs(v) for v in values if v]
    if not magnitudes:
        return "raw"
    peak = max(magnitudes)
    if peak >= 1e11:
        return "billions"
    if peak >= 1e8:
        return "millions"
    if peak >= 1e5:
        return "thousands"
    return "raw"


def format_value(value: float | None, kind: str, scale: str) -> str:
    if value is None:
        return MISSING
    if kind == "percent":
        return f"{value * 100:,.1f}%"
    if kind == "ratio":
        return f"{value:,.2f}"
    if kind == "per_share":
        return f"{value:,.2f}"
    divisor = SCALES[scale][0]
    decimals = 0 if kind == "shares" or divisor == 1 else 2
    return f"{value / divisor:,.{decimals}f}"


def render_table(title: str, subtitle: str, headers: list[tuple[str, str]],
                 rows: list[tuple[str, list[str]]]) -> str:
    """headers: (label, sublabel) per column. rows: (row label, formatted cells)."""
    label_width = max([len(r[0]) for r in rows] + [len(title)]) if rows else len(title)
    widths = []
    for index, (head, sub) in enumerate(headers):
        cells = [r[1][index] for r in rows if index < len(r[1])]
        widths.append(max([len(head), len(sub)] + [len(c) for c in cells] + [10]))

    lines = [title]
    if subtitle:
        lines.append(subtitle)
    lines.append("")

    header_line = " " * label_width + "  " + "  ".join(
        head.rjust(width) for (head, _), width in zip(headers, widths)
    )
    sub_line = " " * label_width + "  " + "  ".join(
        sub.rjust(width) for (_, sub), width in zip(headers, widths)
    )
    rule = "-" * len(header_line)

    lines += [header_line, sub_line, rule]
    for label, cells in rows:
        padded = [
            cells[i].rjust(widths[i]) if i < len(cells) else MISSING.rjust(widths[i])
            for i in range(len(headers))
        ]
        lines.append(label.ljust(label_width) + "  " + "  ".join(padded))
    return "\n".join(lines)
