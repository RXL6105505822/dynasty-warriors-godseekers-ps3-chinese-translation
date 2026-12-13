# -*- coding: utf-8 -*-
"""Boot RPCS3 --no-gui with patched ISO, wait, send Ctrl+S to create a savestate, then stop."""
import subprocess, time, os, sys, glob, ctypes
from ctypes import wintypes

ROOT = r"C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator"
EXE = os.path.join(ROOT, "rpcs3.exe")
ISO = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\data\patch2\game.zh-v4.iso"
SAVES = os.path.join(ROOT, "savestates")
LOG = os.path.join(ROOT, "log", "RPCS3.log")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def windows_of_pid(pid):
    out = []

    def cb(hwnd, lparam):
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            out.append((hwnd, buf.value))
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


def send_ctrl_s():
    inp = (INPUT * 4)()
    seq = [("ctrl_down", 0x11, 0), ("s_down", 0x53, 0), ("s_up", 0x53, 2), ("ctrl_up", 0x11, 2)]

    def fill(i, vk, up):
        inp[i].type = 1
        inp[i].u.ki.wVk = vk
        inp[i].u.ki.wScan = 0
        inp[i].u.ki.dwFlags = up

    for i, (_, vk, up) in enumerate(seq):
        fill(i, vk, up)
    user32.SendInput(4, ctypes.byref(inp), ctypes.sizeof(INPUT))


def main():
    before = set(os.listdir(SAVES)) if os.path.isdir(SAVES) else set()
    fg = user32.GetForegroundWindow()
    p = subprocess.Popen([EXE, "--no-gui", ISO], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("started pid", p.pid, flush=True)
    deadline = time.time() + 150
    hwnd = None
    while time.time() < deadline:
        time.sleep(5)
        ws = windows_of_pid(p.pid)
        if ws:
            hwnd = ws[0][0]
            print("windows:", [(hex(h), t) for h, t in ws], flush=True)
            if hwnd:
                break
        if p.poll() is not None:
            print("process exited early", p.returncode, flush=True)
            return
    if not hwnd:
        print("no window found", flush=True)
        p.terminate()
        return
    time.sleep(40)  # let it boot to title
    print("sending ctrl+s", flush=True)
    user32.SetForegroundWindow(hwnd)
    time.sleep(1)
    send_ctrl_s()
    time.sleep(8)
    after = set(os.listdir(SAVES)) if os.path.isdir(SAVES) else set()
    new = after - before
    print("new savestates:", new, flush=True)
    for f in new:
        print(" ", f, os.path.getsize(os.path.join(SAVES, f)), flush=True)
    try:
        p.terminate()
        p.wait(timeout=20)
    except Exception:
        pass
    user32.SetForegroundWindow(fg)
    print("done", flush=True)


if __name__ == "__main__":
    main()
