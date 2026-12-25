# V3 private Android aggregate reader candidate
Based on the pinned read-only monitor V3 08c06077f1379b4e055c0f6b79fcc6f3e80dd983.
The existing host may generate a private small text file with export_android.py
using the SAME valid authorized snapshot. No extra broker read, no identifiers,
prices or credentials, no new service, no write API. The file is explicitly not
independently authenticated. If source time, schema, counts or observation
boundaries are inconsistent, export/import is rejected. Do not generate a
receipt from missing input, or share personal receipt data publicly.

Both proposed apps use the same native Java parser and non-exported
Activity, via explicit Android document selection. The app screen is evidence
display only, no orders, API login, accessibility actions or state enabling
trading. No new Android permission. A selected content URI is read once,
bounded to 4096 ASCII bytes. No persistence or automatic polling. The original
stored check and audit times are displayed; even references fresh at check
time are not current executable quotes. A local import needs a device test;
a source compile or host test is not an installed signed production APK.
For the private Owner source, apply the separately provided patch to the exact
verified 7816 baseline; private source is not published in this repository.

This test branch must not be merged for deployment automatically. The public
standard Linux runner checks only disposable Handy debug compilation and
synthetic tests, saves no artifact/cache and uses no signing keys.
