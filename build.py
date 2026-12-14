#!/usr/bin/env python3
"""Build EhBASIC for Human68k (.X) from a locally supplied EhBASIC source.

This package contains only the conversion tools. The EhBASIC sources,
HAS060.X / HLK.X and run68x are obtained by the user separately
(see README.md and NOTICE.md); everything generated here stays on
the user's machine.

Examples:
  # conversion only (produces build/basic68k_x68.s + basic68k.inc)
  python3 build.py --src <dir with basic68k.asm/.inc>

  # conversion + assemble + link with run68x
  python3 build.py --src <dir> --run68 <run68[.exe]> \
      --has <HAS060.X> --hlk <HLK.X>
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Expected outputs for the verified input revision (unified wrapper).
EXPECTED = {
    "basic68k_has.s": (280641,
                       "9a9fa6bca093c188ee0f7fef41c8926d7bd5171645653336877657bfa9070743"),
    "basic68k_has.inc": (6472,
                         "bdad54a159f9235310276302c83b620aa5971e23978ada2773b18fa5a2b522e2"),
    "basic68k_x68.s": (284418,
                       "29d4a109709636cdfa40683c689207dfc1d70e41675795753a4ea2312dcc6917"),
    "basic68k_x68.inc": (6508,
                         "9be1bfca405038a58072aeae03c3ee33c66f4f4b4530b6878de6298ba1e5b4dd"),
}
EXPECTED_OBJ_SIZE = 14202   # basic68k_x68.o (HAS060.X v3.09+91)
EXPECTED_X_SIZE = 14022     # basic68k_x68.x (HLK.X v3.01)
EXPECTED_WARNINGS = 49      # style warnings only, 0 errors


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], **kw)


def check_file(path, expected_size, expected_sha=None):
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    ok = len(data) == expected_size and (
        expected_sha is None or digest == expected_sha)
    print(f"{'OK ' if ok else 'NG '} {path.name}: {len(data)} bytes "
          f"sha256={digest}")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", required=True,
                    help="directory containing basic68k.asm and basic68k.inc "
                         "(obtained separately; not in this package)")
    ap.add_argument("--work", default=str(HERE / "build"),
                    help="build directory (default: ./build)")
    ap.add_argument("--run68", help="path to run68 / run68.exe")
    ap.add_argument("--has", help="path to HAS060.X")
    ap.add_argument("--hlk", help="path to HLK.X")
    ap.add_argument("--allow-unverified", action="store_true",
                    help="convert even if the input revision differs "
                         "(output checks are then skipped)")
    args = ap.parse_args(argv)

    for name, value in (("--run68", args.run68), ("--has", args.has),
                        ("--hlk", args.hlk)):
        if value and not Path(value).is_file():
            print(f"error: {name} file not found: {value} "
                  f"(check the actual file name, e.g. hlk301.x vs HLK.X)",
                  file=sys.stderr)
            return 2
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    stage1 = [py, HERE / "tools" / "convert_to_has.py",
              "--src", args.src, "--out", work]
    if args.allow_unverified:
        stage1.append("--allow-unverified")
    r = run(stage1, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        return r.returncode

    r = run([py, HERE / "tools" / "make_x68.py",
             "--in", work, "--out", work],
            capture_output=True, text=True)
    print(r.stdout, end="")
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
        return r.returncode

    # HAS reads `.include basic68k.inc`, so the stage-2 .inc is
    # provided under that name for assembly.
    shutil.copyfile(work / "basic68k_x68.inc", work / "basic68k.inc")

    if not args.allow_unverified:
        ok = all(check_file(work / name, size, sha)
                 for name, (size, sha) in EXPECTED.items())
        if not ok:
            print("error: generated sources differ from the verified "
                  "outputs", file=sys.stderr)
            return 1

    if args.run68 and args.has and args.hlk:
        r = run([args.run68, args.has, "-o", "basic68k_x68.o",
                 "basic68k_x68.s"], cwd=work,
                capture_output=True)
        out = r.stdout + r.stderr
        warnings = out.count(b"Warning")
        print(f"HAS060.X: exit {r.returncode}, {warnings} warnings "
              f"(expected 0 errors, {EXPECTED_WARNINGS} style warnings)")
        if r.returncode != 0:
            print(out.decode("shift_jis", errors="replace"))
            return r.returncode
        if not args.allow_unverified:
            if warnings != EXPECTED_WARNINGS or not check_file(
                    work / "basic68k_x68.o", EXPECTED_OBJ_SIZE):
                print("error: object file differs from the verified "
                      "build", file=sys.stderr)
                return 1
        r = run([args.run68, args.hlk, "basic68k_x68.o",
                 "-o", "basic68k_x68.x"], cwd=work)
        if r.returncode != 0:
            return r.returncode
        if not args.allow_unverified and not check_file(
                work / "basic68k_x68.x", EXPECTED_X_SIZE):
            print("error: .X file differs from the verified build",
                  file=sys.stderr)
            return 1
        print(f"built: {work / 'basic68k_x68.x'}")
        print("run (interactive):  run68 basic68k_x68.x")
        print("run (redirect):     run68 basic68k_x68.x < program.txt")
    else:
        print("conversion done. To assemble, supply --run68/--has/--hlk, "
              "or assemble build/basic68k_x68.s manually "
              "(keep build/basic68k.inc beside it).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
