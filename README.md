# OMSU Violation Track

OMSU Violation Track is a containerized Flask and SQLite campus-violation log for Occidental Mindoro State University – Mamburao Campus. It is configured for the single School Entrance station.

## Run with Docker

From this directory:

```powershell
docker build -t guardlog .
docker run --rm -p 5000:5000 -v "${PWD}/data:/app/data" -e SECRET_KEY="replace-with-a-private-value" guardlog
```

Or use Compose:

```powershell
docker compose up --build
```

Open [http://localhost:5000](http://localhost:5000). SQLite data persist under `./data` through the `/app/data` volume. The app binds to port 5000 inside the container.

## Demo guide

The app starts with an empty student and guard registry so campus staff can enter their own records.

1. Open **Students** to add students. You can optionally include an initial violation in the student form, or open a student's profile later to record violations and review their date-sorted timeline.
2. Record violations by selecting a registered guard or choosing manual entry for an unregistered guard. A student is flagged once the record count reaches three. Use **Edit** beside a violation in the violations list or student timeline to correct its student, guard, type, date/time, or remarks.
3. The dashboard includes violation totals by type, monthly trends, and each program's share of all unique violators (students with at least one violation). Download the student's timeline PDF from their profile, or use **PDF report** on the dashboard for the SAS consolidated report.
4. Open **Guards** to register campus security staff; registered names are available in the violation forms.

The location is fixed to **School Entrance**. Student programs and violation types are constrained to the requested campus lists. Year level is selected from 1–4, and section from A–F. Search students by name, student number, program, year, or section; search violation records by student, guard, type, program, year, or section. Student and violation lists can also be sorted by violations, date, program, year level, or section.

## Local development

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Set `GUARDLOG_DATA_DIR` to change the database and upload location. Set `SECRET_KEY` to a private random value before deployment. For an internet-facing deployment, place the app behind HTTPS and add institutional authentication and retention policies appropriate to campus operations.
