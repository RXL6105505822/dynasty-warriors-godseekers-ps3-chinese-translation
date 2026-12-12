# -*- coding: utf-8 -*-
"""Run RPCS3 (no-gui, headless) on an ISO for N seconds, then kill and report boot/crash state.

Usage:
  py -3 tools/rpcs3_test.py --iso <path> --wait 200 [--clear-cache] [--tag name]
Parses <emu>/log/RPCS3.log: last 'Emulator::BootGame' path, 'Boot successful',
'Access violation', 'Emulation has been frozen'.
Saves a copy of the log to data/rpcs3-debug/RPCS3-<tag>.log
"""
import argparse, json, os, re, shutil, subprocess, sys, time

EMU = r"C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator"
RPCS3 = os.path.join(EMU, "rpcs3.exe")
LOG = os.path.join(EMU, "log", "RPCS3.log")
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(PROJECT, "data", "rpcs3-debug")


def clear_caches():
    shutil.rmtree(os.path.join(EMU, "cache", "BLJM61347"), ignore_errors=True)
    caches = os.path.join(EMU, "dev_hdd1", "caches")
    if os.path.isdir(caches):
        for n in os.listdir(caches):
            try:
                p = os.path.join(caches, n)
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iso", required=True)
    ap.add_argument("--wait", type=int, default=200)
    ap.add_argument("--clear-cache", action="store_true")
    ap.add_argument("--tag", default="test")
    ap.add_argument("--no-log-copy", action="store_true")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    if args.clear_cache:
        clear_caches()
    iso = os.path.abspath(args.iso)
    if not os.path.exists(iso):
        print(json.dumps({"error": f"iso not found: {iso}"}))
        return
    # remove old log so the parse only sees this run
    try:
        os.remove(LOG)
    except Exception:
        pass
    proc = subprocess.Popen([RPCS3, "--no-gui", "--headless", iso], cwd=EMU,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    crashed = None
    frozen = None
    boot_ok = False
    while time.time() - t0 < args.wait:
        time.sleep(5)
        if proc.poll() is not None:
            break
        # try reading log (may be locked; ignore)
        try:
            txt = open(LOG, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        if "Access violation" in txt:
            crashed = True
        if "Boot successful" in txt:
            boot_ok = True
        if "Emulation has been frozen" in txt:
            frozen = True
        if crashed:
            # give the emulator a few seconds to write the crash block fully
            time.sleep(8)
            break
    alive = proc.poll() is None
    if alive:
        proc.terminate()
    try:
        proc.wait(timeout=20)
    except Exception:
        proc.kill()
    time.sleep(2)
    # read log after exit
    txt = ""
    try:
        txt = open(LOG, encoding="utf-8", errors="replace").read()
    except Exception as e:
        txt = f"<log read error {e}>"
    if not args.no_log_copy:
        try:
            shutil.copy(LOG, os.path.join(OUT, f"RPCS3-{args.tag}.log"))
        except Exception:
            pass
    lines = txt.split("\n")
    last_boot = None
    logs = []
    for i, l in enumerate(lines):
        if "Emulator::BootGame" in l:
            last_boot = (i + 1, l.strip()[:220])
        if "Access violation" in l:
            logs.append(("CRASH", i + 1, l.strip()[:220]))
        if "Emulation has been frozen" in l:
            logs.append(("FROZEN", i + 1, l.strip()[:220]))
        if "Boot successful" in l:
            logs.append(("BOOT_OK", i + 1, l.strip()[:120]))
    result = {
        "iso": iso, "tag": args.tag, "elapsed_s": round(time.time() - t0, 1),
        "process_alive_at_end": alive,
        "boot_successful": any(x[0] == "BOOT_OK" for x in logs),
        "crash": "Access violation" in txt,
        "frozen": "Emulation has been frozen" in txt,
        "last_boot": last_boot,
        "markers": logs[-8:],
        "log_lines": len(lines),
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
