import ctypes, os, shutil, subprocess, sys, time, traceback
out = open(r"C:\cognate-test\probe.txt", "w", buffering=1)
def say(*a): print(*a, file=out)
try:
    n = ctypes.c_uint32(300); buf = ctypes.create_unicode_buffer(300)
    say("identity", ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), buf), buf.value)
    payload = os.path.dirname(os.path.dirname(sys.executable)); pg = os.path.join(payload, "postgres", "bin")
    app = os.path.join(os.path.dirname(os.path.dirname(payload)), "cognate.exe")
    def run(name, args, env={}, t=60):
        try:
            r = subprocess.run(args, env={**os.environ, **env}, capture_output=True, text=True, timeout=t, stdin=subprocess.DEVNULL)
            say("##", name, "->", r.returncode, (r.stdout + r.stderr)[-1500:])
        except Exception as e: say("##", name, "FAILED", repr(e))
    postgres = os.path.join(pg, "postgres.exe"); initdb = os.path.join(pg, "initdb.exe")
    run("electron", [app, "-p", "process.windowsStore + ' ' + process.versions.electron"], {"ELECTRON_RUN_AS_NODE": "1"})
    run("postgres -V directly", [postgres, "-V"])
    run("postgres -V through cmd", f'cmd.exe /c ""{postgres}" -V"')
    run("python through cmd", f'cmd.exe /c ""{sys.executable}" -V"')
    run("identity through cmd", 'cmd.exe /c "whoami /groups"')
    run("initdb -V", [initdb, "-V"])
    ip = [sys.executable, r"C:\cognate-test\in_package.py"]
    run("wrapped: postgres -V through cmd", ip + [os.environ["COMSPEC"], "/c", postgres, "-V"])
    d = r"C:\cognate-test\Zo\u00eb p1"
    args = ["-D", d, "-U", "tree", "-A", "trust", "-E", "UTF8", "--locale=C"]
    run("wrapped initdb", ip + [initdb] + args)
    if not os.path.exists(d + r"\PG_VERSION"):
        run("wrapped initdb, unrestricted", ip + [initdb] + args, {"PG_RESTRICT_EXEC": "1"})
    slog = r"C:\cognate-test\s.log"
    pg_ctl = os.path.join(pg, "pg_ctl.exe")
    with open(r"C:\cognate-test\ctl.log", "w") as f:
        r = subprocess.run(ip + [pg_ctl, "start", "-w", "-t", "20", "-D", d, "-l", slog, "-o", "-p 5597"], stdout=f, stderr=f, stdin=subprocess.DEVNULL)
    say("## wrapped pg_ctl start ->", r.returncode, open(r"C:\cognate-test\ctl.log").read(), open(slog).read()[-900:] if os.path.exists(slog) else "no log")
    def query(port):
        try:
            import psycopg
            say("query", psycopg.connect(f"postgresql://tree@127.0.0.1:{port}/postgres").execute("select version()").fetchone())
        except Exception as e: say("query FAILED", repr(e))
    query(5597)
    run("stop, not wrapped", [pg_ctl, "stop", "-w", "-t", "20", "-m", "fast", "-D", d])
    run("status, not wrapped", [pg_ctl, "status", "-D", d])
except Exception: say(traceback.format_exc())
say("END"); out.close()
