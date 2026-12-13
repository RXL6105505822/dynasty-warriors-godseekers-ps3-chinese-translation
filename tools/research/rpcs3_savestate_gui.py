# -*- coding: utf-8 -*-
"""Try creating an RPCS3 savestate in GUI mode (temporarily disables fullscreen)."""
import subprocess, time, os, sys, ctypes, shutil
from ctypes import wintypes

ROOT = r"C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator"
EXE = os.path.join(ROOT, "rpcs3.exe")
ISO = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\data\patch2\game.zh-v4.iso"
SAVES = os.path.join(ROOT, "savestates")
CFG = os.path.join(ROOT, "config", "config.yml")
BAK = CFG + ".research_bak"

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def windows_of_pid(pid):
    out = []

    def cb(hwnd, lparam):
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid:
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 200)
            user32.GetWindowTextW(hwnd, buf, n + 200)
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            out.append((hwnd, buf.value, user32.IsWindowVisible(hwnd), (r.right - r.left) * (r.bottom - r.top)))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _I(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 24)]
    _fields_ = [("type", wintypes.DWORD), ("u", _I)]


def post_key(hwnd, vk, scan, up):
    lparam = 1 | (scan << 16) | (1 << 24)
    if up:
        lparam |= (1 << 30) | (1 << 31)
    user32.PostMessageW(hwnd, 0x0100 if not up else 0x0101, vk, lparam)


def send_ctrl_s():
    inp = (INPUT * 4)()
    for i, (vk, up) in enumerate([(0x11, 0), (0x53, 0), (0x53, 2), (0x11, 2)]):
        inp[i].type = 1
        inp[i].u.ki.wVk = vk
        inp[i].u.ki.dwFlags = up
    user32.SendInput(4, ctypes.byref(inp), ctypes.sizeof(INPUT))
    # legacy keybd_event as fallback
    user32.keybd_event(0x11, 0, 0, 0)
    user32.keybd_event(0x53, 0, 0, 0)
    user32.keybd_event(0x53, 0, 2, 0)
    user32.keybd_event(0x11, 0, 2, 0)


def main():
    before = set(os.listdir(SAVES)) if os.path.isdir(SAVES) else set()
    shutil.copy2(CFG, BAK)
    txt = open(CFG, encoding="utf-8").read()
    txt2 = txt.replace("  Start games in fullscreen mode: true", "  Start games in fullscreen mode: false")
    assert txt2 != txt
    open(CFG, "w", encoding="utf-8", newline="\n").write(txt2)
    print("config patched (fullscreen off)", flush=True)
    try:
        p = subprocess.Popen([EXE, ISO], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("pid", p.pid, flush=True)
        time.sleep(50)
        ws = windows_of_pid(p.pid)
        print("windows:", [(hex(h), t, v, a) for h, t, v, a in ws], flush=True)
        # choose biggest visible window
        cand = [w for w in ws if w[2]]
        if not cand:
            print("no visible window", flush=True)
            return
        main=[]
        for h,t2,v,a in cand:
            if t2.startswith('RPCS3'):
                main.append((h,t2,v,a))
        fg0 = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg0, None)
        tid_tx = user32.GetWindowThreadProcessId(cand[0][0], None)
        user32.AttachThreadInput(tid_fg, tid_tx, True)
        targets=[w[0] for w in main[:1]] + [cand[0][0]]
        for hwnd in targets:
            user32.ShowWindow(hwnd, 9)
            time.sleep(2)
            user32.BringWindowToTop(hwnd)
            print("focus", hex(hwnd), user32.SetForegroundWindow(hwnd), "now", hex(user32.GetForegroundWindow()), flush=True)
            time.sleep(2)
            send_ctrl_s()
            for vk, scan, up in [(0x11,0x1D,0),(0x53,0x1F,0),(0x53,0x1F,1),(0x11,0x1D,1)]:
                post_key(hwnd, vk, scan, up)
            print("ctrl+s sent (input+post) to", hex(hwnd), flush=True)
            time.sleep(6)
            after = set(os.listdir(SAVES)) if os.path.isdir(SAVES) else set()
            if after - before:
                break
        time.sleep(4)
        after = set(os.listdir(SAVES)) if os.path.isdir(SAVES) else set()
        print("new savestates:", after - before, flush=True)
        for f in sorted(after - before):
            print(" ", f, os.path.getsize(os.path.join(SAVES, f)), flush=True)
    finally:
        try:
            p.terminate(); p.wait(timeout=15)
        except Exception:
            pass
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        except Exception:
            pass
        shutil.copy2(BAK, CFG)
        os.remove(BAK)
        print("config restored", flush=True)


if __name__ == "__main__":
    main()
