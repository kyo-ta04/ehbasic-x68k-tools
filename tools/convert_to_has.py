#!/usr/bin/env python3
"""Stage 1: EhBASIC 68K source -> HAS dialect mechanical conversion.

Converts only mechanically certain items:
  1. Column-1 address labels (alone / with DC.x / with DS.x) gain a colon.
     EQU symbol definitions keep no colon (HAS form: `symbol equ value`).
  2. Directives with confirmed dotted HAS forms:
     DC.B/W/L -> .dc.b/w/l, INCLUDE -> .include (quotes dropped),
     CPU -> .cpu, END -> .end, ALIGN -> .align.
Kept as-is and reported as differences:
  EQU (undotted form confirmed in real HAS sources),
  ORG in .s (placement decision pending),
  colon+EQU definitions, double-quoted DC.B string.
Added 2026-12-14 after first real assembly (HAS060.X v3.09+91):
  3. Workspace layout in .inc (ORG 0 + DS labels) -> EQU offsets.
     HAS rejects relocatable label as d16(An) displacement
     (676 errors); original layout arithmetic is preserved exactly,
     a3-relative semantics unchanged. Workspace allocation itself
     remains a later placement decision.
  4. Branch .s suffix stripped (679 sites): HAS auto-shortens when
     in range; 13 sites were out of short range in HAS layout.
  5. SUPMODE ON commented out (no HAS equivalent; 1 error).

Idempotent: applying to converted output changes nothing.
Original files are never modified. The EhBASIC sources themselves are
not part of this package; the user supplies a locally obtained copy
(see NOTICE.md) and the generated files stay on the user's machine.

Usage:
  python3 convert_to_has.py --src <dir with basic68k.asm/.inc> --out <dir>
"""
import argparse, hashlib, re, json, sys, collections
from pathlib import Path

FILES = [("basic68k.asm", "basic68k_has.s"), ("basic68k.inc", "basic68k_has.inc")]
# SHA-256 of the verified input revision (EhBASIC 3.54 sources as
# distributed in satoshiokue/EhBASIC68k-EMU). Conversion rules and
# stage-2 patch anchors are pinned to this revision.
EXPECTED_SHA256 = {
    "basic68k.asm": "a069f993d561ccf37081641c154e09f9618debd9f5826404338e81cda2f3be43",
    "basic68k.inc": "42cbab431ee387e3769b6d47324324a06889578dcf7a1d6ef0ca6443b4f8cd62",
}

LABEL_RE = re.compile(r"^([A-Za-z_][\w]*)(:?)([ \t].*)?$")
DIRECTIVES = {
    "dc.b": ".dc.b", "dc.w": ".dc.w", "dc.l": ".dc.l",
    "cpu": ".cpu", "end": ".end", "align": ".align",
}

def split_comment(line):
    """Split code/comment at ';' outside quotes. Returns (code, comment)."""
    in_s = in_d = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == ";" and not in_s and not in_d:
            return line[:i], line[i:]
    return line, ""

def convert_line(line, stats, diffs, fname, lineno):
    if not line or line.startswith(";"):
        return line
    code, comment = split_comment(line)
    if not code.strip():
        return line
    out = code

    # 1. column-1 label handling
    if not code[0].isspace():
        m = LABEL_RE.match(code)
        if m:
            name, colon, rest = m.group(1), m.group(2), m.group(3) or ""
            rest_stripped = rest.strip()
            op = rest_stripped.split()[0].lower() if rest_stripped else ""
            if colon and op == "equ":
                diffs.append((fname, lineno, "colon-equ", line.strip()))
            elif not colon and op != "equ":
                out = name + ":" + rest
                stats["label_colon_added"] += 1
                code = out
            elif not colon and op == "equ":
                stats["equ_no_colon_kept"] += 1

    # 2. directive dotted forms (op position: first or second field)
    m = re.match(r"^(\S+[ \t]+|[ \t]*)(\.?[A-Za-z]+\.[bwlBWL]|\.?[A-Za-z]+)([ \t].*)?$", out)
    if m:
        head, op, tail = m.group(1), m.group(2), m.group(3) or ""
        low = op.lower()
        if low in DIRECTIVES and not op.startswith("."):
            out = head + DIRECTIVES[low] + tail
            stats[f"directive_{low}"] += 1
        elif low == "include":
            operand = tail.strip().strip('"').strip("'")
            out = head + ".include\t" + operand
            stats["directive_include"] += 1
            diffs.append((fname, lineno, "include-quotes-dropped", line.strip()))
        elif low == "org":
            diffs.append((fname, lineno, "org-kept", line.strip()))
        elif low == "supmode":
            out = ";" + out.strip() + "\t; (no HAS equivalent; commented out in conversion)"
            stats["supmode_commented"] += 1
            diffs.append((fname, lineno, "supmode-commented", line.strip()))
        elif low.startswith("ds."):
            stats["ds_undotted_kept"] += 1
        elif low == "equ":
            stats["equ_undotted_kept"] += 1

    # 4. strip .s from branch instructions (HAS auto-shortens)
    m = re.match(r"^([ \t]*)(bra|bsr|bcc|bcs|beq|bge|bgt|bhi|ble|bls|blt|bmi|bne|bpl|bvc|bvs|dbra|dbcc|dbcs|dbeq|dbge|dbgt|dbhi|dble|dbls|dblt|dbmi|dbne|dbpl|dbvc|dbvs)\.[sS]([ \t].*)?$", out, re.IGNORECASE)
    if m:
        out = m.group(1) + m.group(2) + (m.group(3) or "")
        stats["branch_s_stripped"] += 1

    if '"' in code:
        diffs.append((fname, lineno, "double-quote-string", line.strip()))
    return out + comment

DS_RE = re.compile(r"^(?:([A-Za-z_][\w]*):?)?[ \t]+ds\.([bwlBWL])[ \t]+(\S+)[ \t]*$")
LABEL_ALONE_RE = re.compile(r"^([A-Za-z_][\w]*):?[ \t]*$")

def parse_num(tok):
    tok = tok.strip()
    if tok.startswith("$"):
        return int(tok[1:], 16)
    return int(tok, 10)

def convert_inc_layout(lines, stats, diffs):
    """Workspace .inc: ORG 0 + DS labels -> EQU offsets (layout preserved).
    Lines already in EQU form pass through (idempotent)."""
    if not any(DS_RE.match(split_comment(ln)[0].rstrip()) or
               re.match(r"^[ \t]*org[ \t]", split_comment(ln)[0], re.IGNORECASE)
               for ln in lines):
        return lines
    out = []
    offset = 0
    for i, ln in enumerate(lines):
        code, comment = split_comment(ln)
        stripped = code.strip()
        m = DS_RE.match(code.rstrip())
        if m:
            name, size, count = m.group(1), m.group(2).lower(), parse_num(m.group(3))
            step = {"b": 1, "w": 2, "l": 4}[size] * count
            if name:
                out.append(f"{name}\tequ\t${offset:04X}\t{comment}".rstrip())
                stats["workspace_ds_to_equ"] += 1
            else:
                out.append(f"; (workspace reserve ${offset:04X} +{step})\t{comment}".rstrip())
                stats["workspace_reserve"] += 1
            offset += step
            continue
        m = LABEL_ALONE_RE.match(code.rstrip())
        if m and code and not code[0].isspace():
            out.append(f"{m.group(1)}\tequ\t${offset:04X}\t{comment}".rstrip())
            stats["workspace_label_to_equ"] += 1
            continue
        if re.match(r"^[ \t]*org[ \t]", code, re.IGNORECASE):
            base = parse_num(stripped.split()[1])
            assert base == 0, f"workspace ORG base {base} != 0"
            out.append("; " + stripped + "\t; (workspace offsets below are absolute EQU values)")
            stats["workspace_org_removed"] += 1
            continue
        if re.match(r"^[ \t]*\.?align[ \t]", code, re.IGNORECASE):
            n = parse_num(stripped.split()[1])
            new = (offset + n - 1) // n * n
            out.append(f"; align {n}: workspace offset ${offset:04X} -> ${new:04X}\t{comment}".rstrip())
            stats["workspace_align"] += 1
            diffs.append(("basic68k.inc", i + 1, "align-offset",
                          f"offset ${offset:04X} -> ${new:04X}"))
            offset = new
            continue
        out.append(ln)
    stats["workspace_size"] = offset
    return out

def convert_file(src_name, lines, stats, diffs):
    if src_name.endswith(".inc"):
        lines = convert_inc_layout(lines, stats, diffs)
    return [convert_line(ln, stats, diffs, src_name, i + 1)
            for i, ln in enumerate(lines)]

def label_defs(lines):
    defs = []
    for ln in lines:
        if ln and not ln[0].isspace() and not ln.startswith(";"):
            m = LABEL_RE.match(split_comment(ln)[0])
            if m:
                defs.append(m.group(1))
    return defs

def reference_count(lines, labels):
    """Count identifier occurrences of defined labels in code (comments and
    quoted strings stripped), excluding the definition occurrence itself."""
    labelset = set(labels)
    counts = collections.Counter()
    for ln in lines:
        code = split_comment(ln)[0]
        code = re.sub(r"'[^']*'", "''", code)
        code = re.sub(r'"[^"]*"', '""', code)
        for tok in re.findall(r"[A-Za-z_][\w]*", code):
            if tok in labelset:
                counts[tok] += 1
    for lab in labels:
        counts[lab] -= 1  # definition occurrence
    return counts

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", required=True,
                    help="directory containing basic68k.asm and basic68k.inc")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--allow-unverified", action="store_true",
                    help="convert even if input SHA-256 differs from the "
                         "verified revision (results are then unpinned)")
    args = ap.parse_args(argv)
    src_dir, out_dir = Path(args.src), Path(args.out)
    for src_name, _ in FILES:
        path = src_dir / src_name
        if not path.is_file():
            print(f"error: {path} not found", file=sys.stderr)
            return 2
        # Line endings are not part of the revision identity: a CRLF
        # copy (e.g. checked out / extracted on Windows) is the same
        # source. Normalize before hashing; conversion itself reads
        # with splitlines(), so CRLF input converts identically.
        digest = hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if digest != EXPECTED_SHA256[src_name]:
            print(f"warning: {src_name} SHA-256 {digest} != verified "
                  f"{EXPECTED_SHA256[src_name]}", file=sys.stderr)
            if not args.allow_unverified:
                print("error: input revision is not the verified one; "
                      "pass --allow-unverified to convert anyway",
                      file=sys.stderr)
                return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"files": {}, "diffs": []}
    all_before, all_after = [], []
    for src_name, out_name in FILES:
        src_lines = (src_dir / src_name).read_text(encoding="utf-8", errors="replace").splitlines()
        stats = collections.Counter()
        diffs = []
        out_lines = convert_file(src_name, src_lines, stats, diffs)
        # idempotence: convert again, must be identical
        stats2 = collections.Counter(); diffs2 = []
        out2 = convert_file(src_name, out_lines, stats2, diffs2)
        idempotent = (out_lines == out2)
        (out_dir / out_name).write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")
        defs_before, defs_after = label_defs(src_lines), label_defs(out_lines)
        report["files"][src_name] = {
            "lines": len(src_lines),
            "stats": dict(stats),
            "label_defs_before": len(defs_before),
            "label_defs_after": len(defs_after),
            "label_defs_identical": defs_before == defs_after,
            "idempotent": idempotent,
            "changed_lines": sum(1 for a, b in zip(src_lines, out_lines) if a != b),
        }
        report["diffs"].extend(
            {"file": f, "line": n, "kind": k, "text": t} for f, n, k, t in diffs)
        all_before += src_lines
        all_after += out_lines
    labels = label_defs(all_before)
    refs_before = reference_count(all_before, labels)
    refs_after = reference_count(all_after, labels)
    report["total_label_defs"] = len(labels)
    report["total_references_before"] = sum(refs_before.values())
    report["total_references_after"] = sum(refs_after.values())
    report["references_identical"] = refs_before == refs_after
    report["unreferenced_labels"] = sorted(l for l in labels if refs_before[l] == 0)
    (out_dir / "conversion-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
