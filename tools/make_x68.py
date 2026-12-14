#!/usr/bin/env python3
"""Stage 2: basic68k_has.s/.inc -> Human68k .X form (basic68k_x68.s/.inc).

Layout rearrangement + DOS F-line I/O wrapper. Original EhBASIC sources and
the stage-1 conversion outputs are not modified. Every patch asserts its
exact occurrence count so silent drift fails loudly. Patch anchors are
labels and single instruction lines only; no original code blocks are
embedded in this script. The generated sources are a locally produced
derivative and are not redistributed with this package (see NOTICE.md).

Usage:
  python3 make_x68.py --in <dir with basic68k_has.s/.inc> --out <dir>
  (default mode is the unified console/redirect auto-detect wrapper;
   --script / --interactive force the older single-mode wrappers)
"""
import argparse, pathlib, re, sys

_ap = argparse.ArgumentParser(description="Stage 2: HAS form -> Human68k .X form")
_ap.add_argument("--in", dest="in_dir", required=True,
                 help="directory containing basic68k_has.s and basic68k_has.inc")
_ap.add_argument("--out", dest="out_dir", required=True, help="output directory")
_ap.add_argument("--script", action="store_true", help="script-only wrapper")
_ap.add_argument("--interactive", action="store_true",
                 help="interactive-only wrapper")
_args = _ap.parse_args()
IN_DIR = pathlib.Path(_args.in_dir)
OUT_DIR = pathlib.Path(_args.out_dir)
RAM_SIZE = 0x40000          # 256KB EhBASIC RAM block in .bss
INBUF_SIZE = 0x10000        # 64KB stdin preload buffer in .bss (script mode)
# Input mode: unified (default) auto-detects at entry. First version
# probed DOS _SEEK on handle 0, but on Kyo's Windows kg68k/run68x
# v2.3.3 the console was misdetected as a redirect (script path:
# nothing until Ctrl-Z, then Ready and exit) -- that binary's _SEEK
# evidently succeeds (>=0) for the console, unlike the iwadon fork
# source here (Win32 SetFilePointer / generic fseek, console fails
# with DOSE_CANTSEEK). Detection now uses DOS _FILEDATE (0xff57)
# get mode on handle 0: run68x returns 0 for non-disk handles
# (Win32 GetFileType != FILE_TYPE_DISK; generic S_ISCHR/S_ISBLK)
# and a nonzero DOS datetime for a regular file, so >0 = redirect
# script path, <=0 = _INPOUT interactive. A command-line -s / -i
# (scanned in the PSP command-line buffer) overrides either way, so
# the mode stays forceable even if a run68x variant's _FILEDATE
# differs. _IOCTRL cannot be used: run68x Ioctrl() returns a fixed
# 0x80C1 for handle 0 regardless of redirection.
# --script / --interactive force the old single modes at build time.
MODE = ("script" if _args.script
        else "interactive" if _args.interactive
        else "unified")

src = (IN_DIR / "basic68k_has.s").read_text(encoding="utf-8")
inc = (IN_DIR / "basic68k_has.inc").read_text(encoding="utf-8")
patches = []

def patch_re(text, pattern, repl, count, note):
    """Regex patch; anchors are labels / single instruction lines only,
    so no original code blocks are embedded in this script."""
    text, n = re.subn(pattern, repl, text, count=0, flags=re.MULTILINE)
    assert n == count, f"patch {note!r}: expected {count}, found {n}"
    patches.append((note, count))
    return text

def replace_routine(text, label, next_label, new_body, note):
    """Replace the routine between two labels, preserving the comment
    banner that precedes next_label. The old body is located purely
    by its label boundaries and is not reproduced here."""
    assert text.count(f"{label}:\n") == 1, note
    start = text.index(f"{label}:\n")
    end = text.index(f"{next_label}:\n", start)
    segment = text[start:end]
    banner = segment.rfind("\n;***")
    tail = segment[banner:] if banner >= 0 else "\n"
    patches.append((note, 1))
    return text[:start] + new_body.rstrip("\n") + "\n" + tail + text[end:]

def insert_after_in_routine(text, label, line_pattern, inserted, note):
    start = text.index(f"{label}:\n")
    m = re.search(line_pattern, text[start:], flags=re.MULTILINE)
    assert m, note
    pos = start + m.end()
    patches.append((note, 1))
    return text[:pos] + inserted + text[pos:]

# --- 1. reset vectors / ORG removal, .text section -------------------------
# Span from the ORG $0 line to the .include line (line anchors only);
# trailing blank lines of the span are preserved.
_m = re.search(r"^\tORG\t\$00000000\n.*?^(?=\t\.include\t)",
               src, flags=re.MULTILINE | re.DOTALL)
assert _m, "remove ORG $0 + INIVEC"
_trailing = _m.group(0)[len(_m.group(0).rstrip("\n")):]
src = (src[:_m.start()]
       + "\t.text\n; (stage2: reset vectors removed; .X entry is code_start)"
       + _trailing + src[_m.end():])
patches.append(("remove ORG $0 + INIVEC", 1))
src = patch_re(src, r"^\tORG\t\t\$0000c0.*\n",
               "; (stage2: ORG $C0 removed; code lives in .text)\n",
               1, "remove ORG $C0")

# --- 2. ACIA equates removal ------------------------------------------------
src = patch_re(src, r"^ACIAC:.*\n^ACIAD:.*\n",
               "; (stage2: ACIAC/ACIAD $E001/$E000 removed; DOS F-line I/O)\n",
               1, "remove ACIA equates")

# --- 3. VEC_OUT body -> DOS _PUTCHAR ($FF02) --------------------------------
new_out = """VEC_OUT:
; (stage2 wrapper: d0.b -> DOS _PUTCHAR; all registers preserved)
\tMOVEM.l\td0-d2/a0-a1,-(sp)
\tMOVE.w\td0,-(sp)
\tdc.w\t$ff02\t\t\t; _PUTCHAR
\tADDQ.l\t#2,sp
\tMOVEM.l\t(sp)+,d0-d2/a0-a1
\tRTS
"""
src = replace_routine(src, "VEC_OUT", "VEC_IN", new_out,
                      "VEC_OUT -> _PUTCHAR")

# --- 4. VEC_IN body -> stdin preload buffer serve ---------------------------
new_in = """VEC_IN:
; (stage2 wrapper: serve bytes from the stdin preload buffer filled at
;  entry. Carry set + Z per byte when a byte is returned, carry clear
;  when empty -- same contract as the ACIA version. Ctrl-Z ($1A) exits
;  to Human68k via _EXIT. On EOF, exit only when the caller is the
;  line-input loop (LAB_1359); CTRL-C check / GET see "no byte".)
\tMOVEM.l\td1-d2/a0-a1,-(sp)
\tLEA\tinpos,a0
\tMOVE.l\t(a0),d1
\tLEA\tinlen,a1
\tCMP.l\t(a1),d1
\tBHS\tVIN_EOF
\tLEA\tinbuf,a0
\tMOVEQ\t#0,d0
\tMOVE.b\t(a0,d1.l),d0
; Peek rule: the CTRL-C check (VEC_CC) must not consume type-ahead.
; With a preload buffer every byte is instantly available, so without
; this the check eats the first byte of the next input line (ccbyte
; recovery only serves GET, not line input). Only Ctrl-C is consumed.
\tCMP.b\t#$03,d0
\tBEQ\tVIN_TAKE
\tMOVE.l\t16(sp),d2\t\t; return address
\tLEA\tVCC_RET(pc),a1
\tCMP.l\ta1,d2
\tBEQ\tVIN_NONE
VIN_TAKE:
\tADDQ.l\t#1,d1
\tLEA\tinpos,a0
\tMOVE.l\td1,(a0)
\tCMP.b\t#$1A,d0
\tBEQ\tVIN_EXIT
\tANDI.l\t#$FF,d0\t\t\t; Z per byte, carry clear
\tORI.b\t#1,CCR\t\t\t; carry set: got a byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_NONE:
\tMOVEQ\t#0,d0\t\t\t; Z set, carry clear: no byte (peek)
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_EOF:
\tMOVE.l\t16(sp),d1\t\t; return address
\tLEA\tLAB_1359+4(pc),a0\t; line-input JSR V_INPT(a3) return site
\tCMP.l\ta0,d1
\tBEQ\tVIN_EXIT
\tMOVEQ\t#0,d0\t\t\t; Z set, carry clear: no byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_EXIT:
\tdc.w\t$ff00\t\t\t; _EXIT
"""
if MODE == "interactive":
    # DOS _INPOUT ($FF06), arg word on stack: $FF = return a key byte
    # if one is waiting, else 0 (non-blocking; verified in run68x
    # src/doscall.c case 0x06 -- Windows PeekConsoleInputA/ReadConsoleInputA,
    # $FE = peek without consuming, <$FE = output). We always use $FF
    # and keep a 1-byte pushback so the CTRL-C check (VEC_CC) never
    # eats type-ahead: a non-Ctrl-C byte polled by VEC_CC is stashed
    # in pbbyte and served to the next real input call. Ctrl-Z exits.
    # A negative return (run68x/Linux getchar EOF) exits only from
    # the line-input loop, mirroring script-mode EOF handling.
    new_in = """VEC_IN:
; (stage2 interactive wrapper: DOS _INPOUT $FF06 polling + 1-byte
;  pushback. Carry set + Z per byte when a byte is returned, carry
;  clear when none -- same contract as the ACIA version. The CTRL-C
;  check (VEC_CC) must not consume type-ahead: a non-Ctrl-C byte it
;  polls is stashed in pbbyte for the next real input call.
;  Ctrl-Z ($1A) exits to Human68k via _EXIT.)
\tMOVEM.l\td1-d2/a0-a1,-(sp)
\tLEA\tpbflag,a0
\tTST.b\t(a0)
\tBEQ\tVIN_POLL
\tLEA\tpbbyte,a0
\tMOVEQ\t#0,d0
\tMOVE.b\t(a0),d0
\tCMP.b\t#$03,d0
\tBEQ\tVIN_TAKEPB
\tMOVE.l\t16(sp),d2\t\t; return address
\tLEA\tVCC_RET(pc),a1
\tCMP.l\ta1,d2
\tBEQ\tVIN_NONE\t\t; peek: leave pushback in place
VIN_TAKEPB:
\tLEA\tpbflag,a0
\tCLR.b\t(a0)
\tBRA\tVIN_BYTE
VIN_POLL:
\tMOVE.w\t#$00FF,-(sp)\t\t; _INPOUT: input if waiting, else 0
\tdc.w\t$ff06\t\t\t; _INPOUT
\tADDQ.l\t#2,sp
\tTST.l\td0
\tBMI\tVIN_EOF\t\t\t; negative: EOF (run68x/Linux getchar)
\tANDI.l\t#$FF,d0
\tBEQ\tVIN_NONE\t\t; no key waiting
\tCMP.b\t#$FF,d0
\tBEQ\tVIN_EOF\t\t\t; $FF: EOF byte (run68x/Linux getchar -1)
\tCMP.b\t#$03,d0
\tBEQ\tVIN_BYTE\t\t; Ctrl-C always passes through
\tMOVE.l\t16(sp),d2\t\t; return address
\tLEA\tVCC_RET(pc),a1
\tCMP.l\ta1,d2
\tBNE\tVIN_BYTE
\tLEA\tpbbyte,a0\t\t; CTRL-C check: stash type-ahead
\tMOVE.b\td0,(a0)
\tLEA\tpbflag,a0
\tMOVE.b\t#$01,(a0)
\tBRA\tVIN_NONE
VIN_BYTE:
\tCMP.b\t#$1A,d0
\tBEQ\tVIN_EXIT\t\t; Ctrl-Z: exit to Human68k
\tANDI.l\t#$FF,d0\t\t\t; Z per byte, carry clear
\tORI.b\t#1,CCR\t\t\t; carry set: got a byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_NONE:
\tMOVEQ\t#0,d0\t\t\t; Z set, carry clear: no byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_EOF:
\tMOVE.l\t16(sp),d1\t\t; return address
\tLEA\tLAB_1359+4(pc),a0\t; line-input JSR V_INPT(a3) return site
\tCMP.l\ta0,d1
\tBEQ\tVIN_EXIT
\tMOVEQ\t#0,d0\t\t\t; Z set, carry clear: no byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_EXIT:
\tdc.w\t$ff00\t\t\t; _EXIT
"""
if MODE == "unified":
    # Unified wrapper: inmode (set at entry by the _SEEK probe) selects
    # script serve (preload buffer) vs interactive _INPOUT polling.
    # Both paths keep the ACIA contract, peek rule, Ctrl-Z exit, and
    # EOF-only-from-line-input behaviour of the single-mode wrappers.
    new_in = """VEC_IN:
; (stage2 unified wrapper: inmode!=0 serves the stdin preload buffer
;  (redirect), inmode==0 polls DOS _INPOUT (console). Carry set + Z
;  per byte when a byte is returned, carry clear when none -- same
;  contract as the ACIA version. The CTRL-C check (VEC_CC) must not
;  consume type-ahead in either mode. Ctrl-Z ($1A) exits via _EXIT.)
\tMOVEM.l\td1-d2/a0-a1,-(sp)
\tLEA\tinmode,a0
\tTST.b\t(a0)
\tBNE\tVIN_SCRIPT
; --- interactive path: _INPOUT $FF06 polling + 1-byte pushback ---
\tLEA\tpbflag,a0
\tTST.b\t(a0)
\tBEQ\tVIN_POLL
\tLEA\tpbbyte,a0
\tMOVEQ\t#0,d0
\tMOVE.b\t(a0),d0
\tCMP.b\t#$03,d0
\tBEQ\tVIN_TAKEPB
\tMOVE.l\t16(sp),d2\t\t; return address
\tLEA\tVCC_RET(pc),a1
\tCMP.l\ta1,d2
\tBEQ\tVIN_NONE\t\t; peek: leave pushback in place
VIN_TAKEPB:
\tLEA\tpbflag,a0
\tCLR.b\t(a0)
\tBRA\tVIN_BYTE
VIN_POLL:
\tMOVE.w\t#$00FF,-(sp)\t\t; _INPOUT: input if waiting, else 0
\tdc.w\t$ff06\t\t\t; _INPOUT
\tADDQ.l\t#2,sp
\tTST.l\td0
\tBMI\tVIN_EOF\t\t\t; negative: EOF (run68x/Linux getchar)
\tANDI.l\t#$FF,d0
\tBEQ\tVIN_NONE\t\t; no key waiting
\tCMP.b\t#$FF,d0
\tBEQ\tVIN_EOF\t\t\t; $FF: EOF byte (run68x/Linux getchar -1)
\tCMP.b\t#$03,d0
\tBEQ\tVIN_BYTE\t\t; Ctrl-C always passes through
\tMOVE.l\t16(sp),d2\t\t; return address
\tLEA\tVCC_RET(pc),a1
\tCMP.l\ta1,d2
\tBNE\tVIN_BYTE
\tLEA\tpbbyte,a0\t\t; CTRL-C check: stash type-ahead
\tMOVE.b\td0,(a0)
\tLEA\tpbflag,a0
\tMOVE.b\t#$01,(a0)
\tBRA\tVIN_NONE
; --- script path: serve the preload buffer ---
VIN_SCRIPT:
\tLEA\tinpos,a0
\tMOVE.l\t(a0),d1
\tLEA\tinlen,a1
\tCMP.l\t(a1),d1
\tBHS\tVIN_EOF
\tLEA\tinbuf,a0
\tMOVEQ\t#0,d0
\tMOVE.b\t(a0,d1.l),d0
\tCMP.b\t#$03,d0
\tBEQ\tVIN_TAKE
\tMOVE.l\t16(sp),d2\t\t; return address
\tLEA\tVCC_RET(pc),a1
\tCMP.l\ta1,d2
\tBEQ\tVIN_NONE\t\t; peek: do not advance inpos
VIN_TAKE:
\tADDQ.l\t#1,d1
\tLEA\tinpos,a0
\tMOVE.l\td1,(a0)
VIN_BYTE:
\tCMP.b\t#$1A,d0
\tBEQ\tVIN_EXIT\t\t; Ctrl-Z: exit to Human68k
\tANDI.l\t#$FF,d0\t\t\t; Z per byte, carry clear
\tORI.b\t#1,CCR\t\t\t; carry set: got a byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_NONE:
\tMOVEQ\t#0,d0\t\t\t; Z set, carry clear: no byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_EOF:
\tMOVE.l\t16(sp),d1\t\t; return address
\tLEA\tLAB_1359+4(pc),a0\t; line-input JSR V_INPT(a3) return site
\tCMP.l\ta0,d1
\tBEQ\tVIN_EXIT
\tMOVEQ\t#0,d0\t\t\t; Z set, carry clear: no byte
\tMOVEM.l\t(sp)+,d1-d2/a0-a1
\tRTS
VIN_EXIT:
\tdc.w\t$ff00\t\t\t; _EXIT
"""
src = replace_routine(src, "VEC_IN", "VEC_LD", new_in,
                      f"VEC_IN -> {MODE} input")

# --- 4b. label the CTRL-C check return site for the peek rule ---------------
src = insert_after_in_routine(
    src, "VEC_CC", r"^\tJSR\t\tV_INPT\(a3\).*\n",
    "VCC_RET:\t; (stage2: return site label for wrapper peek rule)\n",
    "label VCC_RET")

# --- 5. code_start: stdin preload + .bss RAM block --------------------------
new_entry = """; (stage2 entry: preload stdin to EOF via DOS _READ, then hand EhBASIC
;  the .bss RAM block. run68x on Linux has no working non-blocking
;  console input (_CINSNS/_KEYSNS are stubs, _INPOUT blocks), so input
;  is script-mode: the whole stream is read before the banner.)
\tLEA\tinbuf,a2
\tMOVE.l\t#%d,d2
\tMOVEQ\t#0,d3
CS_RD:
\tMOVE.l\td2,-(sp)
\tMOVE.l\ta2,-(sp)
\tCLR.w\t-(sp)\t\t\t; handle 0 = stdin
\tdc.w\t$ff3f\t\t\t; _READ
\tLEA\t10(sp),sp
\tTST.l\td0
\tBLE\tCS_DONE
\tADDA.l\td0,a2
\tADD.l\td0,d3
\tSUB.l\td0,d2
\tBNE\tCS_RD
CS_DONE:
\tLEA\tinlen,a0
\tMOVE.l\td3,(a0)
\tLEA\tinpos,a0
\tCLR.l\t(a0)
\tLEA\tram_block,a0\t\t; tell BASIC where RAM starts (.bss)
\tMOVE.l\t#ram_size,d0\t\t; tell BASIC how big RAM is
\tBRA\tLAB_COLD
""" % INBUF_SIZE
if MODE == "interactive":
    new_entry = """; (stage2 interactive entry: no stdin preload; VEC_IN polls DOS
;  _INPOUT. Hand EhBASIC the .bss RAM block.)
\tLEA\tram_block,a0\t\t; tell BASIC where RAM starts (.bss)
\tMOVE.l\t#ram_size,d0\t\t; tell BASIC how big RAM is
\tBRA\tLAB_COLD
"""
if MODE == "unified":
    new_entry = """; (stage2 unified entry: choose input mode. Command line -s / -i
;  (PSP at a0 on entry, command-line pointer at PSP+$20, length byte
;  then text) forces script / interactive. Otherwise probe stdin
;  with DOS _FILEDATE handle 0, dt=0 (get): run68x returns 0 for a
;  console / non-disk handle and a nonzero DOS datetime for a
;  regular-file redirect. >0 takes the preload script path,
;  <=0 takes _INPOUT interactive polling. The earlier _SEEK probe
;  misdetected the Windows console as a redirect on kg68k/run68x
;  v2.3.3, and _IOCTRL is a fixed-value stub in run68x.)
\tMOVEA.l\t$20(a0),a1\t\t; command-line buffer
\tMOVEQ\t#0,d1
\tMOVE.b\t(a1)+,d1\t\t; length byte
CS_SCAN:
\tSUBQ.l\t#1,d1
\tBMI\tCS_PROBE
\tMOVE.b\t(a1)+,d0
\tCMP.b\t#'-',d0
\tBNE\tCS_SCAN
\tSUBQ.l\t#1,d1
\tBMI\tCS_PROBE
\tMOVE.b\t(a1)+,d0
\tCMP.b\t#'s',d0
\tBEQ\tCS_SCRIPT
\tCMP.b\t#'S',d0
\tBEQ\tCS_SCRIPT
\tCMP.b\t#'i',d0
\tBEQ\tCS_INTER
\tCMP.b\t#'I',d0
\tBEQ\tCS_INTER
\tBRA\tCS_SCAN
CS_PROBE:
\tCLR.l\t-(sp)\t\t\t; dt 0 = get file date/time
\tCLR.w\t-(sp)\t\t\t; handle 0 = stdin
\tdc.w\t$ff57\t\t\t; _FILEDATE
\tLEA\t6(sp),sp
\tTST.l\td0
\tBLE\tCS_INTER
CS_SCRIPT:
\tLEA\tinmode,a0
\tMOVE.b\t#$01,(a0)\t\t; script mode: preload stdin to EOF
\tLEA\tinbuf,a2
\tMOVE.l\t#%d,d2
\tMOVEQ\t#0,d3
CS_RD:
\tMOVE.l\td2,-(sp)
\tMOVE.l\ta2,-(sp)
\tCLR.w\t-(sp)\t\t\t; handle 0 = stdin
\tdc.w\t$ff3f\t\t\t; _READ
\tLEA\t10(sp),sp
\tTST.l\td0
\tBLE\tCS_DONE
\tADDA.l\td0,a2
\tADD.l\td0,d3
\tSUB.l\td0,d2
\tBNE\tCS_RD
CS_DONE:
\tLEA\tinlen,a0
\tMOVE.l\td3,(a0)
\tLEA\tinpos,a0
\tCLR.l\t(a0)
CS_INTER:
\tLEA\tram_block,a0\t\t; tell BASIC where RAM starts (.bss)
\tMOVE.l\t#ram_size,d0\t\t; tell BASIC how big RAM is
\tBRA\tLAB_COLD
""" % INBUF_SIZE
src = patch_re(src,
               r"^\tMOVEA\.l\t#ram_addr,a0.*\n^\tMOVE\.l\t#ram_size,d0.*\n",
               lambda m: new_entry, 1, f"code_start {MODE} + ram_block")

# --- 6. absolute stack resets -> a3-relative --------------------------------
_stack_comments = iter(["stack = RAM start + 1k",
                        "stack reset, flush stack"])
src = patch_re(src, r"^\tMOVE\.l\t#ram_addr\+ram_base,sp.*\n",
               lambda m: ("\tLEA\tram_base(a3),sp\t\t; (stage2) "
                          + next(_stack_comments) + "\n"),
               2, "stack a3-relative")

# --- 7. RAMBASE absolute -> a3-relative -------------------------------------
src = patch_re(src, r"^\tLEA\t\tram_base,a0\t\t\t; (.*)\n",
               lambda m: ("\tLEA\t\tram_base(a3),a0\t\t; (stage2) "
                          + m.group(1) + "\n"),
               1, "RAMBASE a3-relative")

# --- 8. append .data/.bss before .end ---------------------------------------
new_end = """; (stage2: Human68k sections)
\t.data
inpos:\tdc.l\t0
inlen:\tdc.l\t0
\t.bss
\t.even
ram_block:
\tds.b\tram_size
inbuf:
\tds.b\t%d
\t.text
\t.end\tcode_start
""" % INBUF_SIZE
if MODE == "interactive":
    new_end = """; (stage2 interactive: Human68k sections)
\t.data
pbflag:\tdc.b\t0
pbbyte:\tdc.b\t0
\t.bss
\t.even
ram_block:
\tds.b\tram_size
\t.text
\t.end\tcode_start
"""
if MODE == "unified":
    new_end = """; (stage2 unified: Human68k sections)
\t.data
inpos:\tdc.l\t0
inlen:\tdc.l\t0
inmode:\tdc.b\t0
pbflag:\tdc.b\t0
pbbyte:\tdc.b\t0
\t.bss
\t.even
ram_block:
\tds.b\tram_size
inbuf:
\tds.b\t%d
\t.text
\t.end\tcode_start
""" % INBUF_SIZE
src = patch_re(src, r"^\t\.end\tcode_start\n",
               lambda m: new_end, 1, "append .data/.bss")

# --- 9. .inc: ram_addr/ram_size ---------------------------------------------
inc = patch_re(inc, r"^ram_addr\tEQU\t.*\n^ram_size\tEQU\t.*\n",
               lambda m: ("; (stage2: ram_addr removed; RAM block is .bss ram_block)\n"
                          "ram_size\tEQU\t$%X\t\t; RAM size (256KB .bss block)\n"
                          % RAM_SIZE),
               1, "inc ram_size 256KB")

OUT_DIR.mkdir(parents=True, exist_ok=True)
(OUT_DIR / "basic68k_x68.s").write_text(src, encoding="utf-8", newline="\n")
(OUT_DIR / "basic68k_x68.inc").write_text(inc, encoding="utf-8", newline="\n")

# label definition census (same rough rule as stage 1 report: col-0 label:)
def labels(text):
    return re.findall(r"(?m)^([A-Za-z_][A-Za-z0-9_]*):", text)
before = labels((IN_DIR / "basic68k_has.s").read_text(encoding="utf-8"))
after = labels(src)
print("patches:", patches)
print("labels before/after:", len(before), len(after))
print("removed:", sorted(set(before) - set(after)))
print("added:", sorted(set(after) - set(before)))
print("sizes:", len(src), len(inc))
