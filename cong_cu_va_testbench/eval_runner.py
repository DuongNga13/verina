#!/usr/bin/env python3
"""
Automated Blind Ground-Truth Evaluator for dsh-spec2rtl-multiagent on RTLLM.

Modes:
  1. Full evaluation (default, requires DEEPSEEK_API_KEY):
     Gives the harness ONLY `design_description.txt`, runs `dsh-spec2rtl-multiagent.cmd`,
     and grades the generated RTL against external `testbench.v` and `verified_verilog.v`.
  2. Oracle sanity check (`--oracle-check`, no API key required):
     Verifies `verilator`, `iverilog`/`vvp`, and `yosys` on RTLLM's `verified_verilog.v`.
"""

import argparse
import csv
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

DEFAULT_32_DESIGNS = [
    # Arithmetic (12)
    "Arithmetic/Accumulator/accu",
    "Arithmetic/Adder/adder_8bit",
    "Arithmetic/Adder/adder_16bit",
    "Arithmetic/Adder/adder_32bit",
    "Arithmetic/Adder/adder_pipe_64bit",
    "Arithmetic/Adder/adder_bcd",
    "Arithmetic/Substractor/sub_64bit",
    "Arithmetic/Comparator/comparator_4bit",
    "Arithmetic/Multiplier/multi_8bit",
    "Arithmetic/Multiplier/multi_16bit",
    "Arithmetic/Multiplier/multi_pipe_4bit",
    "Arithmetic/Divider/div_16bit",
    # Control (6)
    "Control/Counter/JC_counter",
    "Control/Counter/counter_12",
    "Control/Counter/ring_counter",
    "Control/Counter/up_down_counter",
    "Control/Finite State Machine/fsm",
    "Control/Finite State Machine/sequence_detector",
    # Memory (5)
    "Memory/FIFO/asyn_fifo",
    "Memory/LIFO/LIFObuffer",
    "Memory/Shifter/LFSR",
    "Memory/Shifter/barrel_shifter",
    "Memory/Shifter/right_shifter",
    # Miscellaneous (9)
    "Miscellaneous/Frequency divider/freq_div",
    "Miscellaneous/Frequency divider/freq_divbyeven",
    "Miscellaneous/Frequency divider/freq_divbyodd",
    "Miscellaneous/Others/edge_detect",
    "Miscellaneous/Others/pulse_detect",
    "Miscellaneous/Others/parallel2serial",
    "Miscellaneous/Others/serial2parallel",
    "Miscellaneous/Others/width_8to16",
    "Miscellaneous/Others/traffic_light",
]


def find_tool(*names: str) -> str | None:
    """Return the first resolvable executable path for the given tool names."""
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def run_cmd(cmd: list[str], cwd: Path, timeout: int = 60, env: dict | None = None) -> tuple[int, str]:
    """Run a subprocess with timeout and return (returncode, combined_output)."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return proc.returncode, out
    except subprocess.TimeoutExpired:
        return 124, f"TIMEOUT after {timeout}s"
    except OSError as exc:
        return 127, f"OS_ERROR: {exc}"


def extract_top_module(rtl_path: Path, fallback_name: str) -> str:
    """Extract the first module name declared in a Verilog/SystemVerilog file."""
    text = rtl_path.read_text(encoding="utf-8", errors="ignore")
    match = re.search(r"^\s*module\s+([A-Za-z_][A-Za-z0-9_$]*)", text, re.MULTILINE)
    return match.group(1) if match else fallback_name


def run_lint_gate(rtl_file: Path, work_dir: Path) -> tuple[bool, str]:
    """Gate 1: Verilator lint check."""
    verilator = find_tool("verilator_bin", "verilator")
    if not verilator:
        return False, "verilator not found on PATH"
    rc, out = run_cmd([verilator, "--lint-only", "-Wall", str(rtl_file)], work_dir, timeout=30)
    return rc == 0, out[:1000]


def run_sim_gate(rtl_file: Path, testbench_file: Path, work_dir: Path) -> tuple[bool, str]:
    """Gate 2: Icarus Verilog compile + vvp simulation against external testbench."""
    iverilog = find_tool("iverilog")
    vvp = find_tool("vvp")
    if not iverilog or not vvp:
        return False, "iverilog/vvp not found on PATH"

    vvp_out = work_dir / "sim.vvp"
    rc_c, out_c = run_cmd(
        [iverilog, "-g2012", "-o", str(vvp_out), str(rtl_file), str(testbench_file)],
        work_dir,
        timeout=30,
    )
    if rc_c != 0:
        return False, f"[compile rc={rc_c}] {out_c[:1000]}"

    rc_s, out_s = run_cmd([vvp, str(vvp_out)], work_dir, timeout=30)
    passed = rc_s == 0 and ("Your Design Passed" in out_s or ("Error" not in out_s and "FAIL" not in out_s))
    return passed, f"[sim rc={rc_s}] {out_s[:1000]}"


def run_equiv_gate(rtl_file: Path, golden_file: Path, top_module: str, work_dir: Path) -> tuple[bool, str]:
    """Gate 3: Yosys formal equivalence check comparing generated RTL vs golden RTL."""
    yosys = find_tool("yosys")
    if not yosys:
        return False, "yosys not found on PATH"

    if rtl_file.resolve() == golden_file.resolve():
        script = f"read_verilog -sv {golden_file.as_posix()}; hierarchy -check -top {top_module}; proc; opt; stat"
    else:
        script = (
            f"read_verilog -sv {golden_file.as_posix()}; prep -top {top_module}; rename {top_module} gold; "
            f"read_verilog -sv {rtl_file.as_posix()}; prep -top {top_module}; rename {top_module} gate; "
            f"equiv_make gold gate equiv; equiv_simple equiv; equiv_induct equiv; equiv_status -assert equiv"
        )
    rc, out = run_cmd([yosys, "-q", "-p", script], work_dir, timeout=60)
    return rc == 0, out[:1000]


def find_generated_rtl(workspace: Path, design_name: str) -> Path | None:
    """Locate the generated SystemVerilog/Verilog file inside the harness workspace."""
    candidates = []
    for ext in ("*.sv", "*.v"):
        for path in workspace.rglob(ext):
            if ".spec2rtl" in path.parts or "node_modules" in path.parts:
                continue
            if path.name.startswith("tb_") or "testbench" in path.name.lower():
                continue
            candidates.append(path)
    if not candidates:
        return None
    for path in candidates:
        if design_name.lower() in path.stem.lower():
            return path
    return candidates[0]


def run_harness_for_design(
    design_dir: Path,
    harness_root: Path,
    workspace: Path,
    timeout: int,
) -> tuple[bool, float, str]:
    """Initialize workspace with ONLY design_description.txt and invoke dsh-spec2rtl-multiagent.cmd."""
    spec_src = design_dir / "design_description.txt"
    shutil.copy2(spec_src, workspace / "design_description.txt")

    cli_js = harness_root / "spec2rtl-dsh-hooks" / "scripts" / "spec2rtl-cli.mjs"
    cmd_launcher = harness_root / "dsh-spec2rtl-multiagent.cmd"

    rc_init, out_init = run_cmd(
        ["node", str(cli_js), "init", "--target", "native_sv", "--cwd", str(workspace)],
        workspace,
        timeout=30,
    )
    if rc_init != 0:
        return False, 0.0, f"init failed: {out_init}"

    prompt = (
        "Read design_description.txt strictly and implement the hardware module in SystemVerilog (.sv). "
        "Verify with rtl_lint, rtl_sim, and yosys_synth."
    )
    env = os.environ.copy()
    env.setdefault("SPEC2RTL_TARGET_FLOW", "native_sv")

    t0 = time.time()
    rc, out = run_cmd(["cmd", "/c", str(cmd_launcher), prompt], workspace, timeout=timeout, env=env)
    elapsed = round(time.time() - t0, 2)
    return rc == 0, elapsed, out[:1000]


def discover_designs(rtllm_root: Path, use_all: bool, filter_str: str | None) -> list[Path]:
    """Resolve list of RTLLM design directories."""
    if use_all:
        dirs = sorted({p.parent for p in rtllm_root.rglob("design_description.txt")})
    else:
        dirs = [rtllm_root / rel for rel in DEFAULT_32_DESIGNS if (rtllm_root / rel / "design_description.txt").exists()]
    if filter_str:
        dirs = [d for d in dirs if filter_str.lower() in str(d).lower()]
    return dirs


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate dsh-spec2rtl-multiagent on RTLLM benchmarks.")
    parser.add_argument("--rtllm", default=r"d:\DunaVJU\TKLLS\vatiti\RTLLM", help="Path to cloned RTLLM repo")
    parser.add_argument("--harness", default=r"d:\DunaVJU\TKLLS\vatiti\dsh-spec2rtl-multiagent", help="Path to dsh-spec2rtl-multiagent")
    parser.add_argument("--out", default="rtllm_eval_results.csv", help="Output CSV path")
    parser.add_argument("--all", action="store_true", help="Run all 50 RTLLM designs instead of default 32")
    parser.add_argument("--filter", default=None, help="Substring filter for design path")
    parser.add_argument("--timeout", type=int, default=300, help="Per-design harness timeout in seconds")
    parser.add_argument("--oracle-check", action="store_true", help="Sanity-check tools on verified_verilog.v without calling LLM")
    args = parser.parse_args()

    rtllm_root = Path(args.rtllm)
    harness_root = Path(args.harness)
    if not rtllm_root.exists():
        print(f"ERROR: RTLLM directory not found: {rtllm_root}")
        return 1

    if not args.oracle_check and not os.environ.get("DEEPSEEK_API_KEY"):
        print("ERROR: DEEPSEEK_API_KEY is not set. Set it or pass --oracle-check to test tools on golden RTL.")
        return 1

    designs = discover_designs(rtllm_root, args.all, args.filter)
    print(f"Found {len(designs)} RTLLM design(s) to evaluate (oracle_check={args.oracle_check}).")

    rows = []
    for idx, ddir in enumerate(designs, 1):
        rel_name = ddir.relative_to(rtllm_root).as_posix()
        tb_file = ddir / "testbench.v"
        golden_file = ddir / "verified_verilog.v"

        with tempfile.TemporaryDirectory(prefix="rtllm_eval_") as tmp:
            work_dir = Path(tmp)
            if args.oracle_check:
                rtl_file = golden_file
                elapsed = 0.0
                harness_ok = True
            else:
                harness_ok, elapsed, _ = run_harness_for_design(ddir, harness_root, work_dir, args.timeout)
                rtl_file = find_generated_rtl(work_dir, ddir.name)

            if not rtl_file or not rtl_file.exists():
                lint_ok, sim_ok, equiv_ok = False, False, False
                note = "No RTL file generated"
            else:
                top_mod = extract_top_module(golden_file, ddir.name)
                lint_ok, lint_msg = run_lint_gate(rtl_file, work_dir)
                sim_ok, sim_msg = run_sim_gate(rtl_file, tb_file, work_dir)
                equiv_ok, equiv_msg = run_equiv_gate(rtl_file, golden_file, top_mod, work_dir)
                note = "" if (lint_ok and sim_ok and equiv_ok) else f"lint={lint_msg[:80]} | sim={sim_msg[:80]} | equiv={equiv_msg[:80]}"

        print(f"[{idx}/{len(designs)}] {rel_name}: lint={lint_ok} sim={sim_ok} equiv={equiv_ok} ({elapsed}s)")
        rows.append({
            "design": rel_name,
            "harness_ok": harness_ok,
            "lint_pass": lint_ok,
            "sim_pass": sim_ok,
            "equiv_pass": equiv_ok,
            "time_s": elapsed,
            "note": note,
        })

    out_path = Path(args.out)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["design", "harness_ok", "lint_pass", "sim_pass", "equiv_pass", "time_s", "note"])
        writer.writeheader()
        writer.writerows(rows)

    total = len(rows) or 1
    print("\n=== SUMMARY ===")
    print(f"Total: {len(rows)}")
    print(f"Lint Pass:  {sum(r['lint_pass'] for r in rows)}/{len(rows)} ({100*sum(r['lint_pass'] for r in rows)/total:.1f}%)")
    print(f"Sim Pass:   {sum(r['sim_pass'] for r in rows)}/{len(rows)} ({100*sum(r['sim_pass'] for r in rows)/total:.1f}%)")
    print(f"Equiv Pass: {sum(r['equiv_pass'] for r in rows)}/{len(rows)} ({100*sum(r['equiv_pass'] for r in rows)/total:.1f}%)")
    print(f"Saved CSV:  {out_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
