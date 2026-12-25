#!/usr/bin/env bash
# Run the assembled APKs on the disposable workflow emulator.
set -euo pipefail
apk_root=android_companion/app/build/outputs/apk
report=android_companion/app/build/outputs/androidTest-results/instrumentation.txt
mkdir -p "$(dirname "$report")"
adb install -t -r "$apk_root/debug/app-debug.apk"
adb install -t -r "$apk_root/androidTest/debug/app-debug-androidTest.apk"

classes=(WorkflowDeviceTest GeminiChatDeviceTest DegiroReadOnlyDeviceTest BobScreenDemoUiTest StopLossMockOrderDeviceTest NativeResearchScheduleTest DetailUploadReceiptDeviceTest HandsetArchiveLocalStateDeviceTest)
qualified=("${classes[@]/#/ch.bob.degirocompanion.}")
selection=$(IFS=,; echo "${qualified[*]}")
adb shell am instrument -w -r -e class "$selection" \
    ch.bob.degirocompanion.stable.voicetest.test/androidx.test.runner.AndroidJUnitRunner \
    | tr -d '\r' | tee "$report"

# am instrument can exit zero on a failed assertion or an empty selection.
grep -Eq '^OK \([1-9][0-9]* tests?\)$' "$report"
grep -Fxq 'INSTRUMENTATION_CODE: -1' "$report"
for class in "${qualified[@]}"; do
    grep -Fxq "INSTRUMENTATION_STATUS: class=$class" "$report"
done
