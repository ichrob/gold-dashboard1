"""Signed-APK Termux supervisor. No network server or credentials; NOT a sandbox."""
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time


def launch_failure(code):
    return dict(status='launch-failed', output=code, exitCode=-999)


def execute(script, timeout=20, output_limit=8192):
    if not isinstance(script,str) or not 1<=len(script.encode())<=6000 or '\x00' in script:
        raise ValueError('Invalid task')
    prefix=os.environ.get('PREFIX','/data/data/com.termux/files/usr')
    try:
        work=Path.home()/'bob-work'
        work.mkdir(mode=0o700,exist_ok=True)
    except (OSError, RuntimeError):
        return launch_failure('TERMUX_RUNNER_WORKDIR_FAILED')
    # No inherited tokens or stdin/password prompts. This is still the Termux UID.
    # Preserve only documented, non-credential Termux runtime metadata.
    # RUN_COMMAND and the interactive terminal can have different environments.
    # Do not synthesize values, source login scripts, or inherit arbitrary secrets.
    allowed = (
        'HOME','PREFIX','PATH','TMPDIR','LANG','ANDROID_ROOT','ANDROID_DATA',
        'LD_LIBRARY_PATH','TERMUX__HOME','TERMUX__PREFIX','TERMUX__ROOTFS',
        'TERMUX__PROJECT_DIR','TERMUX__APPS_DIR','TERMUX_APP__DATA_DIR',
        'TERMUX_APP__FILES_DIR','TERMUX_APP__PACKAGE_NAME','TERMUX_APP__USER_ID',
        'TERMUX_APP__AM_SOCKET_SERVER_ENABLED',
    )
    env={k:v for k,v in os.environ.items() if k in allowed}
    # Keep the official Termux runtime library only if already inherited.
    # Never add a preload or pass arbitrary loader paths from the environment.
    preload = os.environ.get('LD_PRELOAD')
    if prefix == '/data/data/com.termux/files/usr' and preload == prefix + '/lib/libtermux-exec.so':
        env['LD_PRELOAD'] = preload
    shell=str(Path(prefix)/'bin/bash')
    try:
        process=subprocess.Popen([shell,'--noprofile','--norc','-c',script],cwd=work,env=env,
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
    except FileNotFoundError:
        return launch_failure('TERMUX_RUNNER_SHELL_MISSING')
    except PermissionError:
        return launch_failure('TERMUX_RUNNER_SHELL_DENIED')
    except OSError:
        return launch_failure('TERMUX_RUNNER_SHELL_START_FAILED')
    output=bytearray();status='completed';deadline=time.monotonic()+timeout
    selector=selectors.DefaultSelector();selector.register(process.stdout,selectors.EVENT_READ)
    try:
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0:status='timeout';break
            events=selector.select(min(.2,remaining))
            if events:
                block=os.read(process.stdout.fileno(),4096)
                if not block:break
                available=output_limit-len(output)
                output.extend(block[:available])
                if len(block)>available:
                    status='output-limit';break
        # Kill remaining children even after shell exits; detached daemons forbidden.
    finally:
        if status=='completed':
            try:process.wait(timeout=.2)
            except subprocess.TimeoutExpired:pass
        try:os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        process.wait();selector.close();process.stdout.close()
    return dict(status=status,output=output.decode('utf-8',errors='replace').encode()[:output_limit].decode('utf-8',errors='ignore'),exitCode=process.returncode)


if __name__=='__main__':
    try:result=execute(sys.argv[1])
    except Exception:result=launch_failure('TERMUX_RUNNER_INTERNAL_FAILED')
    print(json.dumps(result,ensure_ascii=True))
