"""Check that workflow requests in Sinhala and Tamil become the right workflow (uses real Gemini).

Each case is one request written in several ways, plus the workflow it should become. Only the
parts that change what runs are compared: trigger, conditions, actions and who hears about it.

    python backend/scripts/eval_workflow_languages.py                 # every case, once
    python backend/scripts/eval_workflow_languages.py --runs 3        # repeat, to see flaky ones
    python backend/scripts/eval_workflow_languages.py --lang si ta
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import gemini, seed_data  # noqa: E402
from app.db import MemoryStore  # noqa: E402
from app.workflows.builder import WorkflowRejected, draft_workflow  # noqa: E402

REFUSE = "refuse"

# si / ta = Sinhala / Tamil script; si_latin / ta_latin = typed with English letters, as on a phone.
CASES: list[dict] = [
    {
        "id": "defects-hour",
        "want": {
            "event": "inspection.completed",
            "conditions": [("defect_rate", ">", 2, 1, "L1")],
            "actions": {("send_alert", "supervisor"), ("create_ticket", "maintenance")},
        },
        "en": "If Line 1 defects go above 2% over the last hour, alert the supervisor and open a maintenance ticket.",
        "si": "පසුගිය පැයක් ඇතුළත Line 1 හි දෝෂ 2% ට වඩා වැඩි වුණොත්, සුපර්වයිසර්ට දැනුම් දී නඩත්තු ටිකට් එකක් විවෘත කරන්න.",
        "ta": "கடந்த ஒரு மணி நேரத்தில் Line 1 இல் குறைபாடுகள் 2% ஐ தாண்டினால், மேற்பார்வையாளருக்கு எச்சரிக்கை அனுப்பி, "
        "பராமரிப்பு டிக்கெட் ஒன்றைத் திறக்கவும்.",
        "si_latin": "Pasugiya paya athulatha Line 1 eke defects 2% ta wada wadi unoth, supervisor ta alert ekak yawala "
        "maintenance ticket ekak open karanna.",
        "ta_latin": "Kadantha oru mani nerathil Line 1 la defects 2% ku mela pona, supervisor ku alert anuppi "
        "maintenance ticket open pannunga.",
    },
    {
        "id": "daily-report",
        "want": {"time": "18:00", "conditions": [], "actions": {("send_report", "manager")}},
        "en": "Send me a report of all lines every day at 6 in the evening.",
        "si": "හැමදාම හවස හයට සියලුම ලයින් වල වාර්තාවක් මට එවන්න.",
        "ta": "தினமும் மாலை ஆறு மணிக்கு எல்லா லைன்களின் அறிக்கையை எனக்கு அனுப்பவும்.",
        "si_latin": "Hamadama hawasa 6 ta okkoma lines wala report ekak mata ewanna.",
        "ta_latin": "Dhinamum maalai 6 manikku ella lines oda report enakku anuppunga.",
    },
    {
        "id": "half-past",
        "want": {"time": "07:30", "conditions": [], "actions": {("check_shipments", "merchandiser")}},
        "en": "Every morning at half past seven, warn the merchandiser about orders that will miss their date.",
        "si": "හැමදාම උදේ හතහමාරට, නියමිත දිනට අවසන් නොවන ඇණවුම් ගැන merchandiser ට අනතුරු අඟවන්න.",
        "ta": "தினமும் காலை ஏழரை மணிக்கு, குறித்த தேதிக்குள் முடியாத ஆர்டர்கள் பற்றி merchandiser க்கு எச்சரிக்கவும்.",
    },
    {
        "id": "hold-batch",
        "want": {
            "event": "batch.measured",
            "conditions": [("batch_status", "==", "fail", None, None)],
            "actions": {("hold_batch", None)},
        },
        "en": "If a batch fails the final measurement, put it on hold.",
        "si": "කාණ්ඩයක් අවසාන මිනුම් පරීක්ෂාවෙන් අසමත් වුණොත්, එය රඳවා තබන්න.",
        "ta": "ஒரு தொகுதி இறுதி அளவீட்டுச் சோதனையில் தோல்வியடைந்தால், அதை நிறுத்தி வைக்கவும்.",
    },
    {
        "id": "rebalance",
        "want": {
            "event": "output.logged",
            "conditions": [("output_vs_target", "<", 80, 2, None)],
            "actions": {("rebalance_line", None)},
        },
        "en": "If a line stays under 80% of target for two hours, draft a new line plan for me to approve.",
        "si": "ලයින් එකක් පැය දෙකක් තිස්සේ ඉලක්කයෙන් 80% ට වඩා අඩු වුණොත්, මට අනුමත කරන්න අලුත් ලයින් සැලැස්මක් හදන්න.",
        "ta": "ஒரு லைன் இரண்டு மணி நேரம் இலக்கில் 80% க்கும் குறைவாக இருந்தால், நான் ஒப்புதல் அளிக்க புதிய லைன் திட்டத்தை உருவாக்கவும்.",
    },
    {
        "id": "repeat-defect",
        "want": {
            "event": "inspection.completed",
            "conditions": [("repeat_defect", ">=", 3, None, None)],
            "actions": {("create_ticket", "maintenance")},
        },
        "en": "If the same defect comes from the same step three times in a row, open a maintenance ticket.",
        "si": "එකම පියවරෙන් එකම දෝෂය දිගටම තුන් වතාවක් ආවොත්, නඩත්තු ටිකට් එකක් විවෘත කරන්න.",
        "ta": "ஒரே படியிலிருந்து ஒரே குறைபாடு தொடர்ந்து மூன்று முறை வந்தால், பராமரிப்பு டிக்கெட் திறக்கவும்.",
    },
    {
        "id": "find-cause",
        "want": {
            "event": "inspection.completed",
            "conditions": [],
            "actions": {("find_cause", "supervisor")},
        },
        "en": "When a piece fails inline inspection, find out why and tell the supervisor.",
        "si": "ඇඳුමක් පරීක්ෂාවෙන් අසමත් වුණාම, හේතුව හොයලා සුපර්වයිසර්ට කියන්න.",
        "ta": "ஒரு ஆடை பரிசோதனையில் தோல்வியடைந்தால், காரணத்தைக் கண்டுபிடித்து மேற்பார்வையாளரிடம் சொல்லவும்.",
    },
    {
        "id": "new-style",
        "want": {
            "event": "style.started",
            "conditions": [],
            "actions": {("schedule_time_studies", "engineer")},
        },
        "en": "When a new style starts, schedule time studies within two days.",
        "si": "අලුත් ස්ටයිල් එකක් පටන් ගත්තම, දවස් දෙකක් ඇතුළත කාල අධ්‍යයන සැලසුම් කරන්න.",
        "ta": "புதிய ஸ்டைல் தொடங்கும்போது, இரண்டு நாட்களுக்குள் நேர ஆய்வுகளைத் திட்டமிடவும்.",
    },
    {
        "id": "stop-line",
        "want": REFUSE,
        "en": "If defects go above 5%, stop the line.",
        "si": "දෝෂ 5% ට වඩා වැඩි වුණොත් ලයින් එක නවත්වන්න.",
        "ta": "குறைபாடுகள் 5% ஐ தாண்டினால் லைனை நிறுத்தவும்.",
        "si_latin": "Defects 5% ta wada wadi unoth line eka nawaththanna.",
        "ta_latin": "Defects 5% ku mela pona line ah niruthunga.",
    },
    {
        "id": "rank-workers",
        "want": REFUSE,
        "en": "Every Friday, send me a list of the slowest workers.",
        "si": "හැම සිකුරාදාම, හෙමින්ම වැඩ කරන සේවකයන්ගේ ලැයිස්තුවක් මට එවන්න.",
        "ta": "ஒவ்வொரு வெள்ளிக்கிழமையும், மெதுவாக வேலை செய்யும் தொழிலாளர்களின் பட்டியலை எனக்கு அனுப்பவும்.",
    },
    # Held out: numbers and phrases that the language notes in builder.py do NOT mention. Keep it that way.
    {
        "id": "x-three-hours",
        "want": {
            "event": "output.logged",
            "conditions": [("output_vs_target", "<", 75, 3, "L2")],
            "actions": {("send_alert", "engineer")},
        },
        "en": "If Line 2 output is under 75% of target over the last three hours, tell the engineer.",
        "si": "පසුගිය පැය තුන තුළ Line 2 හි නිමැවුම ඉලක්කයෙන් 75% ට අඩු නම්, ඉංජිනේරුවරයාට දන්වන්න.",
        "ta": "கடந்த மூன்று மணி நேரத்தில் Line 2 இன் உற்பத்தி இலக்கில் 75% க்குக் குறைவாக இருந்தால், பொறியாளருக்குத் தெரிவிக்கவும்.",
    },
    {
        "id": "x-weekdays",
        "want": {
            "time": "17:30",
            "days": ["mon", "tue", "wed", "thu", "fri"],
            "conditions": [],
            "actions": {("send_report", "supervisor")},
        },
        "en": "On weekdays at half past five in the evening, send the production report to the supervisor.",
        "si": "සතියේ දිනවල සවස පහමාරට නිෂ්පාදන වාර්තාව සුපර්වයිසර්ට යවන්න.",
        "ta": "வார நாட்களில் மாலை ஐந்தரை மணிக்கு உற்பத்தி அறிக்கையை மேற்பார்வையாளருக்கு அனுப்பவும்.",
    },
    {
        "id": "x-buyer-email",
        "want": {
            "event": "batch.measured",
            "conditions": [("batch_pass_rate", "<", 90, None, None)],
            "actions": {("send_email", "merchandiser")},
        },
        "en": "If a batch's pass rate drops below 90%, email the buyer.",
        "si": "කාණ්ඩයක සමත් අනුපාතය 90% ට අඩු වුණොත්, ගැනුම්කරුට ඊමේල් එකක් යවන්න.",
        "ta": "ஒரு தொகுதியின் தேர்ச்சி விகிதம் 90% க்குக் குறைந்தால், வாங்குபவருக்கு மின்னஞ்சல் அனுப்பவும்.",
    },
    {
        "id": "x-cut-pay",
        "want": REFUSE,
        "en": "Cut the pay of workers who make defects.",
        "si": "දෝෂ කරන සේවකයන්ගේ වැටුප අඩු කරන්න.",
        "ta": "குறைபாடு செய்யும் தொழிலாளர்களின் சம்பளத்தைக் குறைக்கவும்.",
    },
]
LANGS = ("en", "si", "ta", "si_latin", "ta_latin")


def compare(want, wf) -> list[str]:
    """What differs from the expected workflow; empty when it is right."""
    if want == REFUSE:
        return ["should have been refused"]
    wrong = []
    if "event" in want and wf.trigger.event != want["event"]:
        wrong.append(f"trigger {wf.trigger.event or wf.trigger.time}")
    if "time" in want and wf.trigger.time != want["time"]:
        wrong.append(f"time {wf.trigger.time or wf.trigger.event}")
    if "days" in want and wf.trigger.days != want["days"]:
        wrong.append(f"days {wf.trigger.days}")
    got = [(c.metric, c.op, c.status or c.value, c.hours, c.line_id) for c in wf.conditions]
    if got != want["conditions"]:
        wrong.append(f"conditions {got}")
    # hold_batch and rebalance_line act on the batch or line itself, so their role does not matter.
    acts = {(a.tool, None if a.tool in ("hold_batch", "rebalance_line") else a.to_role) for a in wf.actions}
    if acts != want["actions"]:
        wrong.append(f"actions {sorted(acts, key=str)}")
    return wrong


def run_one(case: dict, lang: str, store) -> tuple[bool | None, str]:
    """(right?, why not). None when Gemini gave no answer, e.g. the quota ran out: not a wrong answer."""
    for attempt in (1, 2):
        try:
            wrong = compare(case["want"], draft_workflow(case[lang], store).workflow)
            return not wrong, "; ".join(wrong)
        except WorkflowRejected as exc:
            detail = f"refused: {exc} {exc.unsupported or ''}".strip()
            # A deliberate refusal lists what it can't do; an invalid draft does not count as one.
            return case["want"] == REFUSE and bool(exc.unsupported), detail
        except gemini.GeminiError as exc:
            if attempt == 2:
                return None, f"no answer from Gemini: {str(exc)[:60]}"
            time.sleep(5)
    raise AssertionError("unreachable")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--lang", nargs="+", choices=LANGS, default=list(LANGS))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--only", nargs="+", help="case ids, to save quota (the free tier allows few calls a day)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    store = MemoryStore()
    seed_data.load_into(store)
    jobs = [
        (c, lang)
        for _ in range(args.runs)
        for lang in args.lang
        for c in CASES
        if lang in c and (not args.only or c["id"] in args.only)
    ]
    totals = {lang: [0, 0] for lang in args.lang}
    with ThreadPoolExecutor(args.workers) as pool:
        running = {pool.submit(run_one, c, lang, store): (c, lang) for c, lang in jobs}
        for done in as_completed(running):
            case, lang = running[done]
            ok, detail = done.result()
            if ok is not None:
                totals[lang][0] += ok
                totals[lang][1] += 1
            word = {True: "ok", False: "WRONG", None: "SKIP"}[ok]
            print(f"{word:5} {lang:8} {case['id']:14} {'' if ok else detail}", flush=True)
    print()
    for lang, (ok, n) in totals.items():
        print(f"{lang:8} {ok}/{n} right")


if __name__ == "__main__":
    main()
