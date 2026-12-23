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
    d = r"C:\cognate-test\p1"
    run("initdb", [initdb, "-D", d, "-U", "tree", "-A", "trust", "-E", "UTF8", "--locale=C"], {"PG_RESTRICT_EXEC": "1"})
    run("python starts python starts postgres", [sys.executable, "-c", f"import subprocess;print(subprocess.run([r'{postgres}','-V'],capture_output=True))"])
    # the same Postgres, outside the package
    copy = r"C:\cognate-test\pgcopy"
    shutil.copytree(os.path.dirname(pg), copy)
    run("initdb from a copy", [copy + r"\bin\initdb.exe", "-D", r"C:\cognate-test\p2", "-U", "tree", "-A", "trust", "-E", "UTF8", "--locale=C"])
    if os.path.exists(r"C:\cognate-test\p2\PG_VERSION"):
        log = open(r"C:\cognate-test\server.log", "w")
        p = subprocess.Popen([postgres, "-D", r"C:\cognate-test\p2", "-p", "5598"], stdout=log, stderr=log, stdin=subprocess.DEVNULL, creationflags=0x08000000)
        time.sleep(6)
        try:
            import psycopg
            say("query", psycopg.connect("postgresql://tree@127.0.0.1:5598/postgres").execute("select version()").fetchone())
        except Exception as e: say("query FAILED", repr(e))
        say("server", p.poll(), open(r"C:\cognate-test\server.log").read()[-1500:])
        run("pg_ctl stop", [os.path.join(pg, "pg_ctl.exe"), "stop", "-w", "-t", "20", "-m", "fast", "-D", r"C:\cognate-test\p2"])
        run("pg_ctl start", [os.path.join(pg, "pg_ctl.exe"), "start", "-w", "-t", "15", "-D", r"C:\cognate-test\p2", "-l", r"C:\cognate-test\s2.log", "-o", "-p 5597"])
        say(open(r"C:\cognate-test\s2.log").read()[-800:] if os.path.exists(r"C:\cognate-test\s2.log") else "no log")
except Exception: say(traceback.format_exc())
say("END"); out.close()
