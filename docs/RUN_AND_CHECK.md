# How to run RoadRisk and what to check

## Run (about 3 minutes)
1. Install Python 3.10 or newer (python.org). Check: `python --version`.
2. Unzip the project and open a terminal in the `roadrisk` folder.
3. `pip install -r requirements.txt`
4. `python app.py`
5. Open http://127.0.0.1:5000 in Chrome. Leave the terminal open while you use it. Stop with Ctrl+C.
6. Optional self-test: `python tests/test_smoke.py` should print six lines starting with `ok`.

Windows tip: if `python` is not found, try `py app.py`. If port 5000 is busy: `set PORT=5001` then `python app.py`, and open port 5001.

## What to check, page by page
**Map (/)**
- Roughly 1,600 stretches are drawn; the right panel says "1606 stretches (631 km...)".
- Top 20 list on the left; click item 1 (score 71.4): the panel shows reasons, data confidence 58% and fixes with published effects.
- Change Time of day to Night: the list changes. Untick Rural only: Hyderabad-side stretches appear.
- Type 60 in the budget box, click Plan: a list of fixes appears and the percentage line is shown.
- Background map tiles need internet; if grey, the roads are still correct.

**Validation (/validation)**
- Section 1 shows 1,606 stretches and about 65% data confidence.
- Section 3 shows 16 of 22 black spots matched; the Fairness check table shows 13/16 in the top 20%.
- "Where the weights come from" lists a source for every weight.

**Report (/report)**
- Press Print / save as PDF: a clean one-page style district report.

## Before you record or submit
- Browser console (F12) should show no red errors except failed map-tile requests when offline.
- Test on a second laptop or a fresh folder: unzip, install, run. This catches missing files.
- Do not claim an accuracy number. Say "screening tool", and say what fails (Mukundapuram, Chautuppal, IIT Hyderabad spot; night and rain not modelled well).
