# Bob Oracle A1 — unabhängiger 30-Minuten-Startwächter

Status (2026-11-20): `bob-oracle-a1-retry` als Cloudflare Worker veröffentlicht, Cron `*/30 * * * *` aktiv, **Oracle-Apply bewusst deaktiviert**, solange keine geprüfte OCI-API-Anbindung vorliegt.

## Funktionsweise

- Cloudflare Cron läuft serverseitig unabhängig von Samsung und Oracle Cloud Shell.
- Nur `eu-zurich-1`, OCI Resource Manager: übernimmt **ausschließlich** den zuvor geprüften Terraform-Plan (`FROM_PLAN_JOB_ID`).
- Stoppt bei laufenden Jobs, bei einer im aktuellen Stack-State **oder der aktuellen OCI-Compute-Instanzliste des BobOCR-Compartments** belegten A1-Instanz, unbekannten Fehlern, kaputtem/fehlendem Plan und unklaren Zuständen. Ein älterer erfolgreicher reiner Netzwerk-Apply gilt ausdrücklich nicht als Beweis einer erstellten VM. **Vor jedem Apply wird außerdem der konkrete JSON-Terraform-Plan von Oracle geladen und geprüft:** erlaubt ist genau `oci_core_instance.bob` als einzige Änderung, mit 1 OCPU, 4 GB RAM, 50 GB Bootvolume, geprüftem Ubuntu-Image und bereits vorhandenem isoliertem Subnetz ohne öffentliche IP. Ein alter `4 to add`-Plan wird strikt abgewiesen. Wenn `GetStackTfState` nicht lesbar oder ungültig ist, gibt es keinen neuen Apply.
- Pro geprüftem Plan sind höchstens drei Apply-Jobs innerhalb von 24 Stunden ab erfolgreichem Planabschluss zulässig. Bereits angelegte manuelle Apply-Jobs zählen mit. Ein Neustart des Workers setzt das Budget nicht zurück.
- Wiederholt frühestens nach 25 Minuten und nur nach einem im letzten Apply-Log bestätigten Oracle-Kapazitätsfehler. Die Cron-Triggers liegen 30 Minuten auseinander.
- Ein deterministischer `opc-retry-token` pro fehlgeschlagenem Apply und geprüftem Plan reduziert das Risiko doppelter Jobs bei zeitgleich ausgeführten Worker-Instanzen. OCI bewahrt Retry-Tokens bis zu 24 Stunden; nach diesem Zeitraum ist das kein dauerhafter globaler Lock. Die Wartezeit beginnt am OCI-Feld `timeFinished` (Ende des Fehlversuchs), nicht bei `timeCreated`. Fehlende oder ungültige Abschlusszeitstempel sperren neue Applies.
- Keine Echtgeldausführung, keine neuen Handelsberechtigungen, keine Änderungen am bestehenden Cloudflare-Bob-Wächter.
- HTTP-Zugriff liefert immer 404; keine extern auslösbare Provisionierung.
- Keine Kosten-/SKU-Freigabe durch den Worker. Der Terraform-Plan muss vor Aktivierung explizit als **Always Free, Zürich, 1 OCPU, 4 GB RAM, 50 GB Boot, kein Public IP** geprüft sein. Danach `PLAN_VERIFIED_ALWAYS_FREE=true` nur gemeinsam mit zwei weiteren Schaltern setzen.

## Vor Aktivierung sicher hinterlegen

Im Cloudflare-Dashboard unter **Workers & Pages > bob-oracle-a1-retry > Settings > Variables and Secrets**:

| Name | Typ | Wert |
| --- | --- | --- |
| `OCI_TENANCY_OCID` | Secret | Oracle Tenancy OCID |
| `OCI_USER_OCID` | Secret | OCID des eigens eingeschränkten API-Benutzers |
| `OCI_API_FINGERPRINT` | Secret | API-Key-Fingerprint |
| `OCI_PRIVATE_KEY_PEM` | Secret | zugehöriger **PKCS#8** RSA Private Key; niemals in GitHub/Chat |
| `OCI_STACK_OCID` | Secret | OCID des bestehenden geprüften Resource-Manager-Stacks |
| `OCI_PLAN_JOB_OCID` | Secret | OCID des bereits geprüften erfolgreichen Plan-Jobs |

Die private Schlüsseldatei ist **kein** Oracle-/DEGIRO-PIN und darf nicht in Bob-Logs, Chat-Nachrichten oder GitHub stehen. Bei PKCS#1 den Schlüssel lokal sicher nach PKCS#8 konvertieren (z. B. `openssl pkcs8 -topk8 -nocrypt`). Nur API-Rechte für den vorhandenen Oracle Resource-Manager-Stack und dessen Jobs einrichten (OCI benötigt `ORM_JOB_MANAGE`, `ORM_STACK_USE` und zum Prüfen des aktuellen Terraform-States `ORM_STACK_READ`). Zusätzlich benötigt der API-Benutzer **`inspect instances` im dedizierten Compartment `BobOCR`**. Ohne diesen Leseschritt wird niemals ein neuer Apply eingereicht.

Die drei Standardschalter bleiben bis zur abgeschlossenen Prüfung **false**:
`ENABLED`, `ALLOW_APPLY`, `PLAN_VERIFIED_ALWAYS_FREE`.

Nach Schlüsselanlage und Überprüfung zunächst mit deaktiviertem Apply Log/Status prüfen, dann alle drei Schalter bewusst auf `true` setzen. Bei jedem anderen Fehler bleiben sie `false`. Keine automatische Kostenfreigabe. Oracle Free Trial/Always-Free-Kontingente und Kontolimits sind separat zu prüfen.

## Read-only-Abgleich vor späterer Freigabe (kein Apply)

Das aus früheren nutzerseitigen Dateien rekonstruierte Prüfskript liegt unter `ops/oracle_a1_retry/cloudshell_preflight.py`. Es benötigt nur eine bereits authentifizierte Oracle Cloud Shell und die OCID des bestehenden Stacks. Kein zusätzlicher API-Schlüssel in GitHub oder im Chat ist hierfür nötig.

```bash
python3 ops/oracle_a1_retry/cloudshell_preflight.py '<bestehende-Zürich-Stack-OCID>'
```

Es führt ausschließlich `oci ... get/list` aus und meldet kategorisierte Instanz-/Terraform-State- und Jobstatus ohne Rohlogs, private Schlüssel oder vollständige OCIDs.

**Ausgabepräzisierung nach dem Samsung-Test vom 20.11.2026, 16:26 CH:** Der Test meldete `COMPUTE_INSTANCE=UNAVAILABLE`, `TERRAFORM_STATE_INSTANCE=ABSENT` und `PLAN_CONFIGURATION=PUBLIC_IP_NOT_PROHIBITED`. Deshalb darf der Abgleich nicht `COMPUTE_TF_DISAGREEMENT=false` ausgeben, solange eine Seite nicht lesbar ist. Die neue Diagnose verwendet dann `UNKNOWN` und gibt nur eine sichere Ursache unter `COMPUTE_LOOKUP_ERROR` aus (z. B. `NOT_AUTHORIZED_OR_NOT_FOUND`, `CLI_ARGUMENT_ERROR` oder `OTHER_CLI_ERROR`). Rohfehler und Zugangsdaten bleiben lokal. Sie druckt außerdem `STATE_SUBNET_PROHIBITS_PUBLIC_IP` und `PLAN_VNIC_ASSIGN_PUBLIC_IP` nur als `TRUE`/`FALSE`/`NULL`/`MISSING_IN_PLAN`/`UNKNOWN_IN_TERRAFORM_PLAN` bzw. `UNAVAILABLE` aus. Dies erklärt den Widerspruch, ohne einen fehlenden öffentlichen IP-Schutz durch Annahmen zu ersetzen.

Die archivierte, aus Oracle heruntergeladene `main.tf` setzt `assign_public_ip=false`, und der Subnetz-State enthält `prohibit_public_ip_on_vnic=true`. Ein **alter Plan** oder ein nicht aufgelöstes Planfeld kann trotzdem beim Plan-Validator scheitern. Die Meldung `PUBLIC_IP_NOT_PROHIBITED` bedeutet nur, dass der gespeicherte **Plan** den strikten Nachweis nicht erbringt, nicht dass nachweislich eine öffentliche IP zugeteilt wurde. Ein Plan wird nicht automatisch erneuert und es wird nichts ausgerollt.

Die historischen, widersprüchlichen Shell-Meldungen `Bob-Instanz vorhanden` und später `ABSENT` ersetzen keine aktuelle direkte Instanzabfrage. Das Programm autorisiert keinen Apply. Die drei Schutzschalter bleiben aus, bis Oracle-Konto, Always-Free-Plan, tatsächlicher Compute-Bestand und API-Rechte ausdrücklich geprüft wurden.

## Tests, Beobachtung, Not-Aus

Lokale Schutzlogiktests: `node ops/oracle_a1_retry/worker.test.mjs`.
Cloudflare: Worker > Observability > Logs; Statuscodes `disabled`, `job_in_progress`, `already_succeeded`, `not_a_capacity_failure`, `apply_submitted`.
Not-Aus: `ENABLED=false` in Cloudflare.
Die bestehende Cloud-Shell-`bob-a1-v4.sh` nicht parallel starten, solange die Cloudflare-Automatik aktiv ist. Cloudflare Cron kann verzögert starten, daher sind 30 Minuten eine Soll-Frequenz, kein Echtzeitversprechen.

## Befund aus Oracle-Terraform-Export vom 20.11.2026

Das hochgeladene Terraform-State enthält Netzwerk, isolierte Security List und privates Subnetz, **keine erstellte OCI-Compute-Instanz**. Das frühere Cloud-Shell-Skript meldete dagegen am 19.11. nach `oci compute instance list` eine vorhandene `bob-ocr-zurich`-Instanz. Deshalb muss vor jeder Aktivierung die **aktuelle OCI-Compute-Liste** verifiziert werden; ein fehlender Terraform-State-Eintrag allein beweist keine fehlende VM. Die originale `main.tf` setzt `assign_public_ip=false`, `prohibit_public_ip_on_vnic=true` und enthält weder Security-List-Regeln noch NAT-/Service-Gateway-Route. Das ist ein absichtlich isolierter Teststand: eine spätere VM wäre damit nicht für Fern-OCR/Updates aus Bob erreichbar. Das ist **nicht** automatisch ein Grund, öffentliche Ports zu öffnen. Netzwerkzugang für spätere OCR-Nutzung erst separat ohne Mehrkosten, mit Authentifizierung und minimalen Firewall-Regeln entwerfen und überprüfen. Der Import/Status beweist keinen konkreten `Out of host capacity`-Fehler; dafür ist das Apply-Job-Log nötig.

Die Sicherheitsprüfung gegen Doppelstarts ist nur Quellcode-Test und ersetzt **keinen** authentifizierten OCI-Joblauf. Der bei Cloudflare bereits veröffentlichte Worker erhält Codeänderungen nicht allein durch den GitHub-Merge: ein gesonderter kontrollierter Worker-Rollout ist erforderlich, solange der Apply-Schalter auf `false` bleibt.

Für den Vergleich mit dem Worker kann dem Cloud-Shell-Prüfer als zweites Argument die bereits konfigurierte Plan-Job-OCID übergeben werden. Ohne diese ID untersucht er den neuesten erfolgreichen Kandidaten. `BOB_PLAN_WINDOW` bezeichnet Bobs 24-Stunden-Regel ab Oracle-Abschlusszeit. Eine unlesbare Zeit und ein Ablauf stoppen die Planprüfung. Der Prüfer legt keine Jobs an. Eine erfolgreiche Leseprüfung belegt keine CreateJob-Berechtigung des API-Benutzers.

Bei einem später ausdrücklich freigegebenen Apply enthält `apply_rejected` zusätzlich einen bekannten OCI-Fehlercode (sonst `unknown`) sowie die verfügbare `opc-request-id` für den Audit-Abgleich. Oracle-Fehlermeldungen und Request-Inhalte werden nicht protokolliert.

### Historischen CreateJob-404 untersuchen

`python3 ops/oracle_a1_retry/audit_create_job.py --compartment <BobOCR-OCID> --principal <API-Benutzer-OCID>` liest die Züricher Audit-Ereignisse vom 22.11.2026 zwischen 12:45 und 14:45 UTC mit der vorhandenen OCI-Anmeldung. Alternativ liest `--file export.json` einen vorhandenen CLI-Export vollständig offline. Die kompakte Ausgabe enthält nur Uhrzeit, HTTP-Status, Request-ID und den optionalen Benutzervergleich. Ein leerer Treffer gilt nur für das ausgewertete Zeitfenster und Compartment. Ein 404 belegt keine bestimmte IAM-Ursache. Für die weitere Prüfung vorhandene Policy-Statements für ORM_JOB_MANAGE und ORM_STACK_USE mit Benutzer, Compartment und geprüftem Stack abgleichen.

### Read-only Cloudflare preflight (opt-in)

Set `DIAGNOSTICS_ONLY=true` only with all three existing provisioning switches explicitly `false`. The scheduled path will perform only signed GETs using the existing OCI secrets: stack job list, Terraform state, Compute list, latest successful plan (or pinned plan) and its JSON content. It does not need a pinned plan to diagnose, does not create or renew any job, and logs only categorized results and HTTP codes (no OCIDs or raw response bodies). The public HTTP handler stays 404. Disable by removing the flag or setting it to false. Do not enable any apply switch based solely on a readable preflight: free-tier quota, IAM CreateJob authorization, approved plan and current capacity still require separate evidence. Diagnostic opt-in and actual worker rollout are separate from merging this code.

### Optional one-slot PLAN-only request (not deployed)

Only after explicit owner authorization of this existing stack, independent review, and IAM checks, the existing worker can submit a single official PLAN job (not Apply). Set `PLAN_ONLY_REQUEST_AT` to an expressly approved exact UTC half-hour slot (canonical ISO-8601 with milliseconds); keep `DIAGNOSTICS_ONLY=true` and all three Apply flags false. It must match the actual scheduled event and a ten-minute execution window, and is not renewed. The normal diagnostic continues on other slots. No public trigger or new job scheduler. Before submitting, the worker rejects existing active/unknown jobs, the same named request, or a fresh successful plan, and queries actual regional tenancy premium-job limit (must be explicitly zero) and available concurrent free jobs. Any unavailable limit or nonzero premium blocks submission. A deterministic retry token is scoped to the approved slot and existing stack. OCI denial is reported, not bypassed; no additional IAM permissions are granted by code. Provider upgrades are disabled; no Apply, Destroy, deployment of OCI resources, or automatic migration. A submitted PLAN is not evidence of capacity, correctness, or a valid free VM. Existing active read-only version remains unchanged pending review and authorized activation.

The Limits API route is validated against the official Oracle Python SDK (https://github.com/oracle/oci-python-sdk/blob/master/src/oci/limits/limits_client.py): actual wire paths use `/20190729/limitValues` and `/20190729/services/resource-manager/limits/concurrent-job-count/resourceAvailability`, despite the API reference URL containing 20181025. Before enabling any PLAN request, optionally set `PLAN_QUOTA_CHECK_AT` to one exact existing UTC half-hour slot with `PLAN_ONLY_REQUEST_AT` absent and all Apply switches false. This one-slot preflight performs only the two signed quota GETs and reports categorical success or denial without a job submission, secrets or new scheduler. If both request variables are present the quota attempt is disabled; Apply is not entered while either one is present. Remove the expired quota setting before scheduling a separately authorized PLAN slot. Re-check quotas immediately before any PLAN. Successful preflight does not prove CreateJob permission or capacity. For future separately approved Compute provisioning, the plan shape must match actual Always Free entitlement (currently public reference 2 OCPU/12 GB total in home region) and measured existing usage; a PLAN is not capacity reservation.
