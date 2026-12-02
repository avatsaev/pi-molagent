"""gaussian_input.py -- the text of one Gaussian input, for every gaussian skill: Link 0 lines, the route line,
the title, charge and multiplicity, the coordinates, the blocks after them (Gen/GenECP, SCRF Read, ...), and the
blank line Gaussian needs at the end. Stdlib."""


def route_line(chunks):
    """The route: '#' and the non-empty chunks, separated by spaces."""
    return "# " + " ".join(str(c).strip() for c in chunks if str(c).strip())


def com_text(link0, route, title, charge, multiplicity, atoms, blocks=()):
    """link0 [(key, value)] written %key=value; route a whole '#' line; atoms [(symbol, x, y, z)], positions at 8
    decimals; blocks [text], each followed by one blank line. The text ends with an empty line. title None: no
    title, charge, multiplicity or atoms (Geom=AllCheck reads them from the checkpoint)."""
    lines = [f"%{k}={v}" for k, v in link0]
    lines += [route, ""]
    if title is not None:
        lines += [title, "", f"{charge} {multiplicity}"]
        lines += [f"{el:<3} {x:>16.8f} {y:>16.8f} {z:>16.8f}" for el, x, y, z in atoms]
        lines.append("")
    for block in blocks:
        clean = str(block).strip()
        if clean:
            lines.extend(clean.splitlines())
            lines.append("")
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    return "\n".join(lines).rstrip("\n") + "\n\n"
