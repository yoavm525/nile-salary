# Nile Salary

Splits the accountant's combined payslip PDF (all workers in one file) into
one PDF per worker, saved in the same folder as the original and named
`YYYY_MM_First_Last.pdf` (e.g. `2026_11_דנה_כהן.pdf`).
Tick **PDF**, **PNG** or both to choose what is saved: the PNG is a picture
of each page (`2026_11_דנה_כהן.png`; a second page gets `_p2`).

## Use
**Split payslips tab:** open **Nile Salary** from the Desktop, press **Open
payslips PDF…**, check the names in the list (a red row = no name found;
double-click any row to change its file name), then **Split into files** and
**Open folder**. You can also drop the PDF onto the Nile Salary icon.

**Corrections:** when the accountant sends a corrected slip for some workers,
press **Add correction PDF…** (one or more files). For each worker in a
correction file, the correction becomes their only slip (matched by ID
number, else by name): it is what gets split and compared. Corrected rows are
blue. A later correction for the same worker wins. Opening a new main file
removes the corrections.

**Compare with EZShift tab:** press **Load EZShift report…** and choose one or
more EZShift salary reports (xlsx). For every worker in a report, the slip's
"נטו לתשלום" is compared with the report's "ברוטו מחושב" (matched by ID
number): red = different, yellow = less than 1 shekel apart (rounding),
green = the same, orange = in a report but no payslip. Workers in no loaded
report stay grey. Loading more reports adds their workers and keeps the ones
already shown; a worker in two reports gets the amounts added up. The same
report exported twice is noticed and not counted again.

**Extra pay:** double-click a worker on the compare tab to tell the program
about pay EZShift doesn't know about, so it is expected instead of red:
a **bonus every month** (added to EZShift's gross), **complete salary to**
(topped up to this amount when lower), or money **only in this month** with a
note (e.g. pay missed last month). Expected = max(gross + bonus, complete-to)
+ this month's one-offs. Saved on this PC in `Documents\Nile Salary\workers.json`
(never in this repo).

**Divisions tab:** make categories (starts with שחורי, אוגנדה, חומוס, הנהלה;
add, rename, delete, reorder) and sort the workers into them: select workers
(Ctrl/Shift for several), pick a division, **Move**. Click a division on the
left to see only its workers. When splitting, each worker's files go into a
subfolder named after their division, next to the PDF; workers without a
division stay in the main folder. Saved on this PC in
`Documents\Nile Salary\divisions.json` (never in this repo). Settings are
kept in Documents, not AppData: a program started from inside some apps gets a
private copy of AppData, so settings saved there were lost when the program was
opened from the Desktop. Files saved by older versions in AppData are copied over
automatically.

Note on the EZShift file: on each worker's "סך הכל" row the gross is in the
column just right of the "ברוטו מחושב" header (the header row is one column
short). See `ezshift.py`.

## How names are found
Each slip page has a header row (מס' עובד, מחלקה, שם עובד, תעודת זהות…) and the
values right under it. The name sits there as two pieces of text: the right one
is the last name, the left one the first name (either can be several words).
The month is the MM/YYYY next to "תלוש משכורת לחודש". Pages are grouped by
ID number, so a slip that runs over two pages stays in one file.
See `splitter.py`. The net pay is the amount just left of "נטו לתשלום".

## Develop
    python -m pip install -r requirements.txt -r requirements-dev.txt
    python -m pytest -q
    python app.py
    python -m PyInstaller --noconfirm --onefile --windowed --name "Nile Salary" --icon assets/nile-salary.ico --add-data "assets;assets" app.py

The logo is `assets/Nile Salary Logo.png`; `nile-salary.ico` (16-256 px) and
`icon-256.png` are made from it.

Version is `VERSION` in `app.py` (SemVer 0.x).

## Daily hours (for EZShift's entry screen)

The **Daily hours** tab reads the month's clock-ins and clock-outs and the tips
from nile-manager (its read-only `/api/reports/month-shifts` page, version 0.6.0
or later), using the nile-manager web login: `nile_manager.json` in the data
folder (`{"username", "password", "url"}`), or nile-manager's own
`web_auth.json` on this PC. Each month read is kept in the data folder's
`shifts` folder.

For each day it shows the tips (cash + card) and every shift, in four groups:

| Group | When | Hours counted | Per hour |
|---|---|---|---|
| Hummus | day shift, Fri/Sat | 06:00-18:00 | 70 |
| Hauling | day shift, Sun-Thu | 08:00-19:00 | 60 |
| Ladin | evening, Ladin worker, not Friday | 17:00-03:00 | 60 |
| Uganda (bar) | every other shift | as clocked | 50 + the day's tips / bar hours |

A day shift starts before 15:00, or before 17:00 and ends within the day
hours (a short afternoon job). When nile-manager has the day logged, the bar's
per hour is the one it logged; a bar worker whose logged hours differ from the
clock, or who was logged with no clock times, is shown in red.

Ladin workers are those in the לדין division and nile-manager's ignored staff
marked Ladin. A clock-in before 05:00 belongs to the day before. Evening clock-ins under 30
minutes are left out as mistakes; day shifts (Hummus, Hauling) count from 10
minutes, since a hauling job can be short. Double-click a shift to move it to another
group; **Rates...** changes the rates. Both are saved in `days.json`.
