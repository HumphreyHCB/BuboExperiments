#!/usr/bin/env python3
import argparse
import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path


COMP_RE = re.compile(r"^Compilation:\s*(.+)$")
BLOCK_RE = re.compile(r"^Block\s+(\d+)$")
LOOP_RE = re.compile(r"^In loop:\s*(.+)$")
SAFEPOINT_TEXT = "Found AMD64HotSpotSafepointOp in this block"


from typing import Dict, List, Optional

@dataclass
class Block:
    bid: int
    loop: Optional[str] = None
    successors: List[int] = field(default_factory=list)
    has_safepoint: bool = False


@dataclass
class Compilation:
    name: str
    blocks: Dict[int, Block] = field(default_factory=dict)


def gv_escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def safe_name(s):
    return re.sub(r"[^0-9A-Za-z._-]+", "_", s)[:100]


def parse_log(path):
    comps = []
    current_comp = None
    current_block = None
    waiting_for_bubo_marker_line = False
    mode = None

    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()

    for raw in lines:
        line = raw.strip()

        if line == "=== HumphreysDebugDataPhase ===":
            current_comp = Compilation("<unknown>")
            current_block = None
            waiting_for_bubo_marker_line = False
            mode = None
            continue

        if line == "=== End HumphreysDebugDataPhase ===":
            if current_comp is not None:
                comps.append(current_comp)
            current_comp = None
            current_block = None
            waiting_for_bubo_marker_line = False
            mode = None
            continue

        if current_comp is None:
            continue

        m = COMP_RE.match(line)
        if m:
            current_comp.name = m.group(1)
            continue

        m = BLOCK_RE.match(line)
        if m:
            bid = int(m.group(1))
            current_block = Block(bid)
            current_comp.blocks[bid] = current_block
            waiting_for_bubo_marker_line = False
            mode = None
            continue

        if line == "Successors:":
            mode = "successors"
            continue

        if line == "Predecessors:":
            mode = "predecessors"
            continue

        m = LOOP_RE.match(line)
        if m and current_block is not None:
            loop = m.group(1).strip()
            current_block.loop = None if loop == "<none>" else loop
            continue

        if line == "BuboLoopMakers:":
            waiting_for_bubo_marker_line = True
            continue

        if waiting_for_bubo_marker_line:
            if line == SAFEPOINT_TEXT and current_block is not None:
                current_block.has_safepoint = True
            waiting_for_bubo_marker_line = False

        if mode == "successors" and current_block is not None:
            if line.startswith("->"):
                current_block.successors.append(int(line.replace("->", "").strip()))

    return comps


def write_summary_csv(comps, out_path):
    loop_blocks = defaultdict(lambda: defaultdict(int))
    safepoint_blocks = defaultdict(lambda: defaultdict(int))

    for comp in comps:
        for block in comp.blocks.values():
            if block.loop is None:
                continue

            loop_blocks[comp.name][block.loop] += 1

            if block.has_safepoint:
                safepoint_blocks[comp.name][block.loop] += 1

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "compilation",
            "loop",
            "loop_blocks",
            "safepoint_blocks",
            "has_safepoint",
        ])

        for comp in sorted(loop_blocks):
            for loop in sorted(loop_blocks[comp]):
                total = loop_blocks[comp][loop]
                safepoints = safepoint_blocks[comp].get(loop, 0)

                writer.writerow([
                    comp,
                    loop,
                    total,
                    safepoints,
                    "yes" if safepoints else "no",
                ])


def compilation_to_dot(comp, index):
    colours = [
        "lightblue",
        "lightgreen",
        "lightpink",
        "gold",
        "orange",
        "violet",
        "khaki",
        "plum",
    ]

    loops = sorted({b.loop for b in comp.blocks.values() if b.loop is not None})
    loop_colour = {loop: colours[i % len(colours)] for i, loop in enumerate(loops)}

    out = []
    out.append(f"digraph CFG_{index} {{")
    out.append("  rankdir=LR;")
    out.append("  graph [fontsize=20, ranksep=1.2, nodesep=0.8, overlap=false, splines=true];")
    out.append("  node [shape=box, style=filled, fontname=\"Helvetica\", fontsize=10];")
    out.append(f"  label=\"{gv_escape(comp.name)}\";")
    out.append("  labelloc=top;")
    out.append("  labeljust=left;")

    for bid, block in sorted(comp.blocks.items()):
        label = f"B{bid}\\nLoop: {block.loop if block.loop else '<none>'}"

        if block.has_safepoint:
            label += "\\nSAFEPOINT"

        fill = "white" if block.loop is None else loop_colour[block.loop]

        attrs = [
            f'label="{label}"',
            f'fillcolor="{fill}"',
        ]

        if block.has_safepoint:
            attrs.append('color="red"')
            attrs.append('penwidth=4')

        out.append(f"  b{bid} [{', '.join(attrs)}];")

    for bid, block in sorted(comp.blocks.items()):
        for succ in block.successors:
            if succ in comp.blocks:
                out.append(f"  b{bid} -> b{succ};")

    out.append("}")
    return "\n".join(out)


def write_dot_files(comps, dots_dir):
    dots_dir = Path(dots_dir)
    dots_dir.mkdir(parents=True, exist_ok=True)

    for i, comp in enumerate(comps, start=1):
        out_path = dots_dir / f"{i:03d}_{safe_name(comp.name)}.dot"
        out_path.write_text(compilation_to_dot(comp, i), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("log", help="HumphreysDebugDataPhase log file")
    parser.add_argument("-o", "--out", default="safepoints_per_loop.csv")
    parser.add_argument("--dots-dir", default="dots")
    args = parser.parse_args()

    comps = parse_log(args.log)

    write_summary_csv(comps, args.out)
    write_dot_files(comps, args.dots_dir)

    print(f"[OK] Wrote CSV: {args.out}")
    print(f"[OK] Wrote DOT files to: {args.dots_dir}")


if __name__ == "__main__":
    main()