"""Exact, independently regenerated, monotonic order-review hardening."""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = "android_companion/app/src/"
GATE = ROOT + "main/java/ch/bob/degirocompanion/OrderReviewGate.kt"
TEST = ROOT + "test/java/ch/bob/degirocompanion/OrderReviewGateTest.kt"
OLD = '        val reserved=try { ledger.reserveOnce(s.request.orderId) } catch (_: Exception) { false }\n'
NEW = ('        if(!log(s.request,fresh,s.id,"PASSED","PRE_RESERVATION_AUDIT")) return Result("AUDIT_FAILED")\n'
       + OLD)
ANCHOR = '    @Test fun auditFailureBlocksAndConsumesApproval() {\n'
INSERT = '''    @Test fun liveHandoffAuditFailureBlocksBeforeReservation() {
        val s=prepare(false);go(s)
        ledger.failAudit=true
        assertEquals("AUDIT_FAILED",gate.consume(screen()).code)
        assertTrue(ledger.reserved.isEmpty())
        ledger.failAudit=false
        assertEquals("NO_SNAPSHOT",gate.consume(screen()).code)
    }

'''
RULES = {GATE:(OLD,NEW),TEST:(ANCHOR,INSERT+ANCHOR)}

def replace_exact(text, before, after):
    if text.count(after)==1:
        return text
    if text.count(before)!=1 or after in text:
        raise ValueError("Recipe anchor absent or ambiguous")
    return text.replace(before,after,1)

def git(*args,cwd=None):
    return subprocess.check_output(["git",*args],cwd=cwd)

def verify(cwd=None):
    paths=set(git("diff","--cached","--name-only","--no-renames","-z",cwd=cwd).decode().split("\0")[:-1])
    if paths!=set(RULES):
        raise ValueError("Unexpected recipe change scope")
    for path,(before,after) in RULES.items():
        old=git("show","HEAD:"+path,cwd=cwd).decode("utf-8")
        new=git("show",":"+path,cwd=cwd).decode("utf-8")
        if old==new or replace_exact(old,before,after)!=new:
            raise ValueError("Not the exact monotonic hardening")
        if not git("ls-files","-s","--",path,cwd=cwd).startswith(b"100644 "):
            raise ValueError("Unexpected source mode")
    print("Exact order-audit-v1 recipe verified; no other files.")

def self_test():
    with tempfile.TemporaryDirectory() as work:
        d=Path(work)
        git("init","-q",cwd=d)
        for path,(before,after) in RULES.items():
            t=Path(path).read_text()
            # Test both original and already-applied source without editing the checkout.
            if t.count(after)==1:t=t.replace(after,before,1)
            f=d/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(t)
        git("add",".",cwd=d)
        git("-c","user.name=Fixture","-c","user.email=fixture@example.invalid","commit","-qm","fixture",cwd=d)
        for path,(before,after) in RULES.items():
            f=d/path;f.write_text(replace_exact(f.read_text(),before,after))
        git("add",".",cwd=d)
        verify(d)
        f=d/GATE;f.write_text(f.read_text()+"\n// unexpected\n")
        git("add",".",cwd=d)
        try:verify(d)
        except ValueError:pass
        else:raise AssertionError("Tampering accepted")
        print("Tampered candidate rejected; original checkout untouched.")

def apply_fixture():
    # Only intended for the read-only Android PR runner, followed by git restore.
    for path,(before,after) in RULES.items():
        f=Path(path)
        original=f.read_text()
        if git("show","HEAD:"+path).decode()!=original:
            raise ValueError("Fixture requires unchanged checkout")
    for path,(before,after) in RULES.items():
        f=Path(path)
        f.write_text(replace_exact(f.read_text(),before,after))

if __name__=="__main__":
    if sys.argv[1:]==["--self-test"]:self_test()
    elif sys.argv[1:]==["--apply-fixture"]:apply_fixture()
    elif not sys.argv[1:]:verify()
    else:raise SystemExit("Unknown mode")
