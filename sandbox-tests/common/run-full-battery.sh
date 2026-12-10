#!/usr/bin/env bash
# Komplette Testreihe der Sandbox - Standard nach jedem Update/Neubau und vor einem AppImage-Release.
#
# Aufruf (von ueberall):
#   sandbox-tests/common/run-full-battery.sh <freecad-install-dir|AppImage> [ergebnis-ordner]
#
# Beispiele:
#   sandbox-tests/common/run-full-battery.sh /home/maxx/freecad-sandbox/install
#   sandbox-tests/common/run-full-battery.sh /home/maxx/freecad-sandbox/appimage/FreeCAD_sandbox-...AppImage
#
# Laeuft nacheinander (zusammen etwa 45 Minuten):
#   1. alle sandbox-tests/<thema>/test_*/test_*.py (run-all-tests.sh)
#   2. Gelenktyp-Matrix, Ziehen und Simulation (jointtype-matrix/run_matrix.py)
#   3. Drag-Rundumtest am Projekt PROJ_CNC3018 (ziehen/drag_sweep.py)
#   4. FreeCAD-Tests der Nachbar-Repos MotionProfiles und FCProject (fehlen sie, wird das gemeldet)
#   5. OndselSolver ohne FreeCAD (solver/run-solver-tests.sh, solver/run_point_on_curve_test.sh)
#
# Ergebnis: Zusammenfassung auf dem Bildschirm und in <ergebnis-ordner>/zusammenfassung.txt, die
# vollen Logs daneben. Exit-Code 0 nur, wenn alles bestanden hat.

set -u

INSTALL="${1:?Aufruf: run-full-battery.sh <freecad-install-dir|AppImage> [ergebnis-ordner]}"
OUT="${2:-$(mktemp -d -t sandbox-battery-XXXXXX)}"
mkdir -p "$OUT"

TESTS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV_ROOT="$(cd "${TESTS_ROOT}/../.." && pwd)"   # Ordner mit assembly-solver-sandbox, MotionProfiles, FCProject
SUMMARY="${OUT}/zusammenfassung.txt"
: > "$SUMMARY"
FAILED=0

note() { echo "$*" | tee -a "$SUMMARY"; }

# Laeuft ein Testskript ueber run-test.sh und meldet dessen letzte RESULT-Zeile.
run_one() {
    local label="$1" script="$2" timeout="$3" log="${OUT}/$4.log"
    shift 4
    env "$@" KINEMATIC_TEST_TIMEOUT="$timeout" ./common/run-test.sh "$INSTALL" "$script" > "$log" 2>&1
    local result
    result="$(grep -a 'RESULT' "$log" | tail -1 | sed 's/Msg:.*$//')"
    [[ "$result" == "RESULT: PASS"* ]] || FAILED=1
    note "${label}: ${result:-kein Ergebnis (siehe $log)}"
}

cd "$TESTS_ROOT"
note "Testreihe gegen ${INSTALL} ($(date '+%Y-%m-%d %H:%M'))"

# 1. alle Testfaelle
./common/run-all-tests.sh "$INSTALL" > "${OUT}/alle-tests.log" 2>&1
rc=$?
[[ $rc -eq 0 ]] || FAILED=1
note "Alle Tests: $(grep -ac 'RESULT: PASS' "${OUT}/alle-tests.log") bestanden, Exit-Code ${rc}"
sed -n '/=== Zusammenfassung/,$p' "${OUT}/alle-tests.log" | grep -a "FEHLER" | tee -a "$SUMMARY"

# 2.+3. Matrix und Rundumtest
run_one "Matrix Ziehen" jointtype-matrix/run_matrix.py 500 matrix-ziehen JTM_MODE=drag
run_one "Matrix Simulation" jointtype-matrix/run_matrix.py 500 matrix-simulation JTM_MODE=sim
run_one "Drag-Rundumtest" ziehen/drag_sweep.py 800 drag-sweep

# 4. Nachbar-Repos
for t in MotionProfiles/tests/fc_simulation_check.py MotionProfiles/tests/fc_taskpanel_check.py \
         FCProject/tests/fc_docobserver_rename_check.py FCProject/tests/fc_sync_binder_check.py \
         FCProject/tests/fc_multi_object_file_check.py; do
    if [[ -f "${DEV_ROOT}/${t}" ]]; then
        run_one "$t" "${DEV_ROOT}/${t}" 500 "$(basename "$t" .py)"
    else
        note "${t}: fehlt unter ${DEV_ROOT} - uebersprungen"
    fi
done

# 5. OndselSolver ohne FreeCAD
(cd solver && ./run-solver-tests.sh) > "${OUT}/solver-tests.log" 2>&1
rc=$?
[[ $rc -eq 0 ]] || FAILED=1
note "Solver-Tests: Exit-Code ${rc}"
(cd solver && ./run_point_on_curve_test.sh) > "${OUT}/point-on-curve.log" 2>&1
result="$(grep -a 'RESULT' "${OUT}/point-on-curve.log" | tail -1)"
[[ "$result" == "RESULT: PASS"* ]] || FAILED=1
note "Punkt-auf-Kurve (Solver): ${result:-kein Ergebnis}"

if [[ $FAILED -eq 0 ]]; then
    note "GESAMT: alles bestanden"
else
    note "GESAMT: FEHLER - Logs in ${OUT}"
fi
exit $FAILED
