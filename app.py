import io
import os
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta

from flask import (
    Flask,
    abort,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, or_
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


PROGRAMS = [
    "BS Information Technology",
    "BSBA Operations Management",
    "BSBA Financial Management",
    "Bachelor of Elementary Education",
]
YEAR_LEVELS = ("1", "2", "3", "4")
SECTIONS = ("A", "B", "C", "D", "E", "F")
VIOLATION_TYPES = [
    "No ID",
    "No necktie",
    "Bringing of vape",
    "Sharp things like scissors",
    "Not wearing proper attire",
]
FLAG_THRESHOLD = 3
LOCATION = "School Entrance"
db = SQLAlchemy()


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_number = db.Column(db.String(40), unique=True, nullable=False)
    first_name = db.Column(db.String(80), nullable=False)
    last_name = db.Column(db.String(80), nullable=False)
    program = db.Column(db.String(100), nullable=False)
    year_section = db.Column(db.String(40), nullable=False)
    year_level = db.Column(db.String(20), nullable=False, default="")
    section = db.Column(db.String(40), nullable=False, default="")
    violations = db.relationship(
        "Violation", back_populates="student", cascade="all, delete-orphan"
    )

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def violation_count(self):
        return len(self.violations)

    @property
    def is_flagged(self):
        return self.violation_count >= FLAG_THRESHOLD

    @property
    def violation_count_class(self):
        if self.violation_count == 1:
            return "count-level-1"
        if self.violation_count == 2:
            return "count-level-2"
        if self.violation_count == 3:
            return "count-level-3"
        if self.violation_count == 4:
            return "count-level-4"
        if self.violation_count >= 5:
            return "count-level-5"
        return "count-level-0"

    @property
    def academic_label(self):
        if self.year_level and self.section:
            return f"{self.year_level} / {self.section}"
        if self.year_level:
            return self.year_level
        if self.section:
            return self.section
        return self.year_section


class Guard(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    badge_number = db.Column(db.String(40), unique=True, nullable=False)
    station = db.Column(db.String(100), nullable=False)
    violations = db.relationship("Violation", back_populates="guard")


class Violation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False)
    guard_id = db.Column(db.Integer, db.ForeignKey("guard.id"), nullable=True)
    guard_name = db.Column(db.String(120), nullable=False)
    violation_type = db.Column(db.String(60), nullable=False)
    occurred_at = db.Column(db.DateTime, nullable=False, index=True)
    location = db.Column(db.String(100), nullable=False, default=LOCATION)
    remarks = db.Column(db.Text, nullable=True)
    photo_filename = db.Column(db.String(180), nullable=False, default="")
    student = db.relationship("Student", back_populates="violations")
    guard = db.relationship("Guard", back_populates="violations")


def migrate_existing_schema():
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("The schema migration currently requires SQLite.")

    raw_connection = db.engine.raw_connection()
    cursor = raw_connection.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("BEGIN IMMEDIATE")
        student_columns = {
            column[1] for column in cursor.execute("PRAGMA table_info(student)")
        }
        added_academic_columns = False
        if "year_level" not in student_columns:
            cursor.execute(
                "ALTER TABLE student "
                "ADD COLUMN year_level VARCHAR(20) NOT NULL DEFAULT ''"
            )
            added_academic_columns = True
        if "section" not in student_columns:
            cursor.execute(
                "ALTER TABLE student "
                "ADD COLUMN section VARCHAR(40) NOT NULL DEFAULT ''"
            )
            added_academic_columns = True
        if added_academic_columns:
            students = cursor.execute(
                "SELECT id, year_section FROM student"
            ).fetchall()
            for student_id, legacy_value in students:
                value = (legacy_value or "").strip()
                match = re.fullmatch(r"([1-4])\s*[- ]?\s*([A-Za-z].*)?", value)
                year_level = match.group(1) if match else ""
                section = (match.group(2) or "").strip() if match else value
                cursor.execute(
                    "UPDATE student SET year_level = ?, section = ? WHERE id = ?",
                    (year_level, section, student_id),
                )
        raw_connection.commit()
    except Exception:
        raw_connection.rollback()
        raise
    finally:
        cursor.close()
        raw_connection.close()

    raw_connection = db.engine.raw_connection()
    cursor = raw_connection.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.execute("BEGIN IMMEDIATE")
        violation_columns = {
            column[1]: column
            for column in cursor.execute("PRAGMA table_info(violation)")
        }
        if violation_columns["guard_id"][3]:
            cursor.execute(
                "CREATE TABLE violation_new ("
                "id INTEGER NOT NULL PRIMARY KEY, "
                "student_id INTEGER NOT NULL, "
                "guard_id INTEGER, "
                "guard_name VARCHAR(120) NOT NULL, "
                "violation_type VARCHAR(60) NOT NULL, "
                "occurred_at DATETIME NOT NULL, "
                "location VARCHAR(100) NOT NULL, "
                "remarks TEXT, "
                "photo_filename VARCHAR(180) NOT NULL, "
                "FOREIGN KEY(student_id) REFERENCES student (id), "
                "FOREIGN KEY(guard_id) REFERENCES guard (id))"
            )
            cursor.execute(
                "INSERT INTO violation_new "
                "(id, student_id, guard_id, guard_name, violation_type, "
                "occurred_at, location, remarks, photo_filename) "
                "SELECT id, student_id, guard_id, guard_name, violation_type, "
                "occurred_at, location, remarks, photo_filename FROM violation"
            )
            cursor.execute("DROP TABLE violation")
            cursor.execute("ALTER TABLE violation_new RENAME TO violation")
            cursor.execute(
                "CREATE INDEX ix_violation_occurred_at "
                "ON violation (occurred_at)"
            )
        raw_connection.commit()
    except Exception:
        raw_connection.rollback()
        raise
    finally:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        raw_connection.close()


def create_app(test_config=None):
    app = Flask(__name__)
    data_dir = os.environ.get(
        "GUARDLOG_DATA_DIR", os.path.join(app.root_path, "data")
    )
    os.makedirs(data_dir, exist_ok=True)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-secret-key"),
        SQLALCHEMY_DATABASE_URI="sqlite:///" + os.path.join(data_dir, "guardlog.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SEED_DATA=False,
    )
    if test_config:
        app.config.update(test_config)
    db.init_app(app)

    def guard_from_form():
        selected_guard = request.form.get("guard_id", "").strip()
        if not selected_guard or selected_guard == "manual":
            return None, request.form.get("guard_name", "").strip()
        try:
            guard_id = int(selected_guard)
        except ValueError:
            return None, ""
        guard = db.session.get(Guard, guard_id)
        return (guard, guard.name) if guard else (None, "")

    with app.app_context():
        db.create_all()
        migrate_existing_schema()
        if app.config["SEED_DATA"] and Student.query.count() == 0:
            seed_demo_data()

    @app.route("/")
    def dashboard():
        students = Student.query.order_by(Student.last_name, Student.first_name).all()
        violations = Violation.query.order_by(Violation.occurred_at.desc()).all()
        type_counts = Counter(v.violation_type for v in violations)
        program_rows = (
            db.session.query(
                Student.program,
                func.count(func.distinct(Violation.student_id)),
            )
            .outerjoin(Violation, Violation.student_id == Student.id)
            .group_by(Student.program)
            .order_by(Student.program)
            .all()
        )
        program_labels = [row[0] for row in program_rows]
        program_violator_counts = [row[1] for row in program_rows]
        program_violator_total = sum(program_violator_counts)
        program_rates = [
            round(violators / program_violator_total * 100, 1)
            if program_violator_total
            else 0
            for violators in program_violator_counts
        ]
        months = []
        current = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        for offset in range(5, -1, -1):
            month_number = current.month - offset
            year = current.year + (month_number - 1) // 12
            month = ((month_number - 1) % 12) + 1
            months.append(datetime(year, month, 1))
        trend_counts = []
        for index, month_start in enumerate(months):
            next_month = (
                month_start.replace(year=month_start.year + 1, month=1)
                if month_start.month == 12
                else month_start.replace(month=month_start.month + 1)
            )
            trend_counts.append(
                Violation.query.filter(
                    Violation.occurred_at >= month_start,
                    Violation.occurred_at < next_month,
                ).count()
            )
        top_students = sorted(
            (s for s in students if s.violation_count),
            key=lambda student: (-student.violation_count, student.last_name),
        )[:5]
        flagged_students = [s for s in students if s.is_flagged]
        return render_template(
            "dashboard.html",
            student_count=len(students),
            guard_count=Guard.query.count(),
            violation_count=len(violations),
            flagged_count=len(flagged_students),
            type_labels=VIOLATION_TYPES,
            type_values=[type_counts.get(t, 0) for t in VIOLATION_TYPES],
            month_labels=[month.strftime("%b %Y") for month in months],
            trend_values=trend_counts,
            program_labels=program_labels,
            program_rates=program_rates,
            program_violator_counts=program_violator_counts,
            program_violator_total=program_violator_total,
            top_students=top_students,
            flagged_students=flagged_students,
            recent_violations=violations[:6],
        )

    @app.route("/students")
    def students():
        sort_options = [
            ("name", "Student name"),
            ("violations", "Violation count"),
            ("date", "Latest violation date"),
            ("year_level", "Year level"),
            ("section", "Section"),
            ("program", "Program"),
        ]
        allowed_sorts = {value for value, _ in sort_options}
        requested_sorts = request.args.getlist("sort") or [
            request.args.get("sort", "name")
        ]
        selected_sorts = []
        for sort in requested_sorts:
            if sort in allowed_sorts and sort not in selected_sorts:
                selected_sorts.append(sort)
        if not selected_sorts:
            selected_sorts = ["name"]
        sort_slots = selected_sorts.copy()
        if len(selected_sorts) < len(sort_options):
            sort_slots.append("")

        direction = request.args.get("direction", "asc")
        if direction not in {"asc", "desc"}:
            direction = "asc"
        search_term = request.args.get("q", "").strip()

        violation_count = (
            db.select(func.count(Violation.id))
            .where(Violation.student_id == Student.id)
            .correlate(Student)
            .scalar_subquery()
        )
        latest_violation = (
            db.select(func.max(Violation.occurred_at))
            .where(Violation.student_id == Student.id)
            .correlate(Student)
            .scalar_subquery()
        )
        sort_expressions = {
            "name": (Student.last_name, Student.first_name),
            "violations": (violation_count,),
            "date": (latest_violation,),
            "section": (Student.section,),
            "program": (Student.program,),
            "year_level": (func.cast(Student.year_level, db.Integer),),
        }
        order_by = []
        for sort in selected_sorts:
            order_by.extend(
                expression.asc() if direction == "asc" else expression.desc()
                for expression in sort_expressions[sort]
            )
        if "name" not in selected_sorts:
            order_by.extend((Student.last_name.asc(), Student.first_name.asc()))
        order_by.append(Student.id.asc())
        records_query = Student.query
        if search_term:
            pattern = f"%{search_term}%"
            records_query = records_query.filter(
                or_(
                    Student.first_name.ilike(pattern),
                    Student.last_name.ilike(pattern),
                    (Student.first_name + " " + Student.last_name).ilike(pattern),
                    Student.student_number.ilike(pattern),
                    Student.program.ilike(pattern),
                    Student.year_level.ilike(pattern),
                    Student.section.ilike(pattern),
                )
            )
        records = records_query.order_by(*order_by).all()
        return render_template(
            "students.html",
            students=records,
            sort_options=sort_options,
            selected_sorts=selected_sorts,
            sort_slots=sort_slots,
            direction=direction,
            search_term=search_term,
        )

    @app.route("/students/new", methods=["GET", "POST"])
    def new_student():
        guard_records = Guard.query.order_by(Guard.name).all()
        if request.method == "POST":
            student = build_student_from_form()
            if Student.query.filter_by(student_number=student.student_number).first():
                flash("That student number is already registered.", "error")
            elif not valid_student_fields(student):
                flash("Complete all student fields.", "error")
            else:
                guard, guard_name = guard_from_form()
                guard_selection = request.form.get("guard_id", "").strip()
                violation_type = request.form.get("violation_type", "")
                remarks = request.form.get("remarks", "").strip()
                has_initial_violation = bool(
                    guard
                    or guard_name
                    or violation_type
                    or remarks
                    or (guard_selection and guard_selection != "manual")
                )
                violation_data = None

                if has_initial_violation:
                    try:
                        occurred_at = datetime.fromisoformat(
                            request.form.get("occurred_at", "")
                        )
                    except (TypeError, ValueError):
                        flash(
                            "Enter the guard name and a valid date and time for the violation.",
                            "error",
                        )
                    else:
                        if not guard_name or len(guard_name) > 120:
                            flash("Enter a valid guard name for the violation.", "error")
                        elif violation_type not in VIOLATION_TYPES:
                            flash("Choose a valid violation type.", "error")
                        else:
                            violation_data = (
                                guard,
                                guard_name,
                                violation_type,
                                occurred_at,
                                remarks,
                            )

                if not has_initial_violation or violation_data is not None:
                    db.session.add(student)
                    if violation_data:
                        guard, guard_name, violation_type, occurred_at, remarks = violation_data
                        student.violations.append(
                            Violation(
                                guard=guard,
                                guard_name=guard_name,
                                violation_type=violation_type,
                                occurred_at=occurred_at,
                                location=LOCATION,
                                remarks=remarks,
                                photo_filename="",
                            )
                        )
                    db.session.commit()
                    flash(
                        "Student record and initial violation added."
                        if violation_data
                        else "Student record added.",
                        "success",
                    )
                    return redirect(url_for("students"))
        return render_template(
            "student_form.html",
            student=None,
            programs=PROGRAMS,
            year_levels=YEAR_LEVELS,
            sections=SECTIONS,
            violation_types=VIOLATION_TYPES,
            guards=guard_records,
            now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
        )

    @app.route("/students/<int:student_id>")
    def student_detail(student_id):
        student = db.get_or_404(Student, student_id)
        history = Violation.query.filter_by(student_id=student.id).order_by(
            Violation.occurred_at.desc()
        ).all()
        return render_template(
            "student_detail.html", student=student, violations=history
        )

    @app.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
    def edit_student(student_id):
        student = db.get_or_404(Student, student_id)
        if request.method == "POST":
            updated = build_student_from_form()
            duplicate = Student.query.filter(
                Student.student_number == updated.student_number,
                Student.id != student.id,
            ).first()
            if duplicate:
                flash("That student number is already registered.", "error")
            elif not valid_student_fields(updated):
                flash("Complete all student fields.", "error")
            else:
                student.student_number = updated.student_number
                student.first_name = updated.first_name
                student.last_name = updated.last_name
                student.program = updated.program
                student.year_section = updated.year_section
                student.year_level = updated.year_level
                student.section = updated.section
                db.session.commit()
                flash("Student record updated.", "success")
                return redirect(url_for("student_detail", student_id=student.id))
        return render_template(
            "student_form.html",
            student=student,
            programs=PROGRAMS,
            year_levels=YEAR_LEVELS,
            sections=SECTIONS,
        )

    @app.route("/violations")
    def violations():
        allowed_sorts = {
            "date",
            "violation_type",
            "violations",
            "section",
            "program",
            "year_level",
        }
        sort = request.args.get("sort", "date")
        if sort not in allowed_sorts:
            sort = "date"
        direction = request.args.get("direction", "desc")
        if direction not in {"asc", "desc"}:
            direction = "desc"
        selected_type = request.args.get("violation_type", "")
        if selected_type not in VIOLATION_TYPES:
            selected_type = ""
        search_term = request.args.get("q", "").strip()

        student_violation_count = (
            db.select(func.count(Violation.id))
            .where(Violation.student_id == Student.id)
            .correlate(Student)
            .scalar_subquery()
        )
        sort_expressions = {
            "date": (Violation.occurred_at,),
            "violation_type": (Violation.violation_type,),
            "violations": (student_violation_count,),
            "section": (Student.section,),
            "program": (Student.program,),
            "year_level": (func.cast(Student.year_level, db.Integer),),
        }
        order_by = [
            expression.asc() if direction == "asc" else expression.desc()
            for expression in sort_expressions[sort]
        ]
        if sort in {"section", "program", "year_level", "violations"}:
            order_by.append(Violation.occurred_at.desc())
        records_query = Violation.query.join(Student)
        if selected_type:
            records_query = records_query.filter(
                Violation.violation_type == selected_type
            )
        if search_term:
            pattern = f"%{search_term}%"
            records_query = records_query.filter(
                or_(
                    Student.first_name.ilike(pattern),
                    Student.last_name.ilike(pattern),
                    (Student.first_name + " " + Student.last_name).ilike(pattern),
                    Student.student_number.ilike(pattern),
                    Student.program.ilike(pattern),
                    Student.year_level.ilike(pattern),
                    Student.section.ilike(pattern),
                    Violation.guard_name.ilike(pattern),
                    Violation.violation_type.ilike(pattern),
                )
            )
        records = records_query.order_by(*order_by).all()
        type_count_rows = (
            db.session.query(Violation.violation_type, func.count(Violation.id))
            .group_by(Violation.violation_type)
            .all()
        )
        violation_type_counts = dict(type_count_rows)
        return render_template(
            "violations.html",
            violations=records,
            violation_count=Violation.query.count(),
            violation_type_counts={
                kind: violation_type_counts.get(kind, 0)
                for kind in VIOLATION_TYPES
            },
            selected_type=selected_type,
            matching_count=len(records),
            sort=sort,
            direction=direction,
            search_term=search_term,
        )

    @app.route("/violations/new", methods=["GET", "POST"])
    def new_violation():
        selected_student_id = request.args.get("student_id", type=int)
        students_list = Student.query.order_by(Student.last_name).all()
        guard_records = Guard.query.order_by(Guard.name).all()
        if request.method == "POST":
            try:
                student_id = int(request.form.get("student_id", ""))
                occurred_at = datetime.fromisoformat(request.form.get("occurred_at", ""))
            except (TypeError, ValueError):
                flash("Choose a student and enter a valid guard name and date/time.", "error")
                return render_template(
                    "violation_form.html",
                    students=students_list,
                    guards=guard_records,
                    violation_types=VIOLATION_TYPES,
                    selected_student_id=selected_student_id,
                    now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
                )
            student = db.session.get(Student, student_id)
            guard, guard_name = guard_from_form()
            violation_type = request.form.get("violation_type", "")
            if not student or not guard_name or len(guard_name) > 120:
                flash("Choose a valid student and enter a guard name.", "error")
            elif violation_type not in VIOLATION_TYPES:
                flash("Choose a valid violation type.", "error")
            else:
                record = Violation(
                    student=student,
                    guard=guard,
                    guard_name=guard_name,
                    violation_type=violation_type,
                    occurred_at=occurred_at,
                    location=LOCATION,
                    remarks=request.form.get("remarks", "").strip(),
                    photo_filename="",
                )
                db.session.add(record)
                db.session.commit()
                if student.is_flagged:
                    flash(
                        f"{student.full_name} has reached {student.violation_count} "
                        "violations and is flagged for SAS referral.",
                        "warning",
                    )
                else:
                    flash("Violation logged successfully.", "success")
                return redirect(url_for("student_detail", student_id=student.id))
        return render_template(
            "violation_form.html",
            students=students_list,
            guards=guard_records,
            violation_types=VIOLATION_TYPES,
            selected_student_id=selected_student_id,
            now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
        )

    @app.route("/violations/<int:violation_id>/edit", methods=["GET", "POST"])
    def edit_violation(violation_id):
        record = db.get_or_404(Violation, violation_id)
        students_list = Student.query.order_by(Student.last_name).all()
        guard_records = Guard.query.order_by(Guard.name).all()

        if request.method == "POST":
            try:
                student_id = int(request.form.get("student_id", ""))
                occurred_at = datetime.fromisoformat(request.form.get("occurred_at", ""))
            except (TypeError, ValueError):
                flash("Choose a student and enter a valid guard name and date/time.", "error")
            else:
                student = db.session.get(Student, student_id)
                guard, guard_name = guard_from_form()
                violation_type = request.form.get("violation_type", "")
                if not student or not guard_name or len(guard_name) > 120:
                    flash("Choose a valid student and enter a guard name.", "error")
                elif violation_type not in VIOLATION_TYPES:
                    flash("Choose a valid violation type.", "error")
                else:
                    record.student = student
                    record.guard = guard
                    record.guard_name = guard_name
                    record.violation_type = violation_type
                    record.occurred_at = occurred_at
                    record.location = LOCATION
                    record.remarks = request.form.get("remarks", "").strip()
                    db.session.commit()
                    flash("Violation record updated.", "success")
                    return redirect(url_for("student_detail", student_id=student.id))

        return render_template(
            "violation_edit.html",
            record=record,
            students=students_list,
            guards=guard_records,
            violation_types=VIOLATION_TYPES,
        )

    @app.route("/guards", methods=["GET", "POST"])
    def guards():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            if not name:
                flash("Enter a guard name.", "error")
            else:
                db.session.add(
                    Guard(
                        name=name,
                        badge_number=f"internal-{uuid.uuid4().hex}",
                        station=LOCATION,
                    )
                )
                db.session.commit()
                flash("Guard registered.", "success")
                return redirect(url_for("guards"))
        guard_records = Guard.query.order_by(Guard.name).all()
        return render_template("guards.html", guards=guard_records)

    @app.route("/reports/student/<int:student_id>.pdf")
    def student_report(student_id):
        student = db.get_or_404(Student, student_id)
        records = Violation.query.filter_by(student_id=student.id).order_by(
            Violation.occurred_at.desc()
        ).all()
        story = pdf_header("Student Violation Timeline")
        story.extend(
            [
                Paragraph(
                    f"<b>{escape_pdf(student.full_name)}</b> &nbsp; | &nbsp; "
                    f"Student No.: {escape_pdf(student.student_number)}",
                    getSampleStyleSheet()["Normal"],
                ),
                Paragraph(
                    f"{escape_pdf(student.program)} — {escape_pdf(student.academic_label)}"
                    f" &nbsp; | &nbsp; Total violations: {len(records)}"
                    f"{' &nbsp; | &nbsp; SAS referral flagged' if student.is_flagged else ''}",
                    getSampleStyleSheet()["Normal"],
                ),
                Spacer(1, 14),
            ]
        )
        data = [["Date & time", "Violation", "Guard", "Location", "Remarks"]]
        data.extend(
            [
                [
                    record.occurred_at.strftime("%b %d, %Y %I:%M %p"),
                    record.violation_type,
                    record.guard_name,
                    record.location,
                    record.remarks or "—",
                ]
                for record in records
            ]
        )
        story.append(pdf_table(data, [92, 82, 88, 66, 130]))
        return pdf_response(story, f"omsu-student-violations-{student.student_number}.pdf")

    @app.route("/reports/sas.pdf")
    def sas_report():
        all_students = Student.query.order_by(Student.last_name).all()
        flagged = [student for student in all_students if student.is_flagged]
        all_violations = Violation.query.order_by(Violation.occurred_at.desc()).all()
        type_counts = Counter(record.violation_type for record in all_violations)
        story = pdf_header("Student Affairs and Services (SAS) Report")
        story.extend(
            [
                Paragraph(
                    f"Generated {datetime.now().strftime('%B %d, %Y')} &nbsp; | &nbsp; "
                    f"Students: {len(all_students)} &nbsp; | &nbsp; "
                    f"Violations: {len(all_violations)} &nbsp; | &nbsp; "
                    f"Flagged for referral: {len(flagged)}",
                    getSampleStyleSheet()["Normal"],
                ),
                Spacer(1, 14),
                Paragraph("<b>Flagged students</b>", getSampleStyleSheet()["Heading2"]),
            ]
        )
        data = [["Student", "Student No.", "Program", "Violations"]]
        data.extend(
            [
                [
                    student.full_name,
                    student.student_number,
                    student.program,
                    str(student.violation_count),
                ]
                for student in flagged
            ]
            or [["No students have reached the referral threshold.", "", "", ""]]
        )
        story.extend([pdf_table(data, [122, 85, 180, 62]), Spacer(1, 14)])
        story.append(Paragraph("<b>Summary by violation type</b>", getSampleStyleSheet()["Heading2"]))
        summary_data = [["Violation type", "Count"]]
        summary_data.extend([[kind, str(type_counts.get(kind, 0))] for kind in VIOLATION_TYPES])
        story.extend([pdf_table(summary_data, [300, 70]), Spacer(1, 14)])
        story.append(Paragraph("<b>Recent records</b>", getSampleStyleSheet()["Heading2"]))
        recent_data = [["Date & time", "Student", "Violation", "Guard"]]
        recent_data.extend(
            [
                [
                    record.occurred_at.strftime("%b %d, %Y %I:%M %p"),
                    record.student.full_name,
                    record.violation_type,
                    record.guard_name,
                ]
                for record in all_violations[:15]
            ]
            or [["No violation records yet.", "", "", ""]]
        )
        story.append(pdf_table(recent_data, [110, 150, 125, 95]))
        return pdf_response(story, "omsu-sas-referral-report.pdf")

    return app


def build_student_from_form():
    program = request.form.get("program", "")
    year_level = request.form.get("year_level", "").strip()
    section = request.form.get("section", "").strip()
    return Student(
        student_number=request.form.get("student_number", "").strip(),
        first_name=request.form.get("first_name", "").strip(),
        last_name=request.form.get("last_name", "").strip(),
        program=program if program in PROGRAMS else "",
        year_level=year_level,
        section=section,
        year_section=f"{year_level}{section}",
    )


def valid_student_fields(student):
    return all(
        [
            student.student_number,
            student.first_name,
            student.last_name,
            student.program in PROGRAMS,
            student.year_level in YEAR_LEVELS,
            student.section in SECTIONS,
        ]
    )


def pdf_header(title):
    styles = getSampleStyleSheet()
    return [
        Paragraph("Occidental Mindoro State University — Mamburao Campus", styles["Title"]),
        Paragraph("OMSU Violation Track • School Entrance", styles["Normal"]),
        Spacer(1, 8),
        Paragraph(title, styles["Heading1"]),
        Spacer(1, 12),
    ]


def pdf_table(data, widths):
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#153a35")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("LEADING", (0, 0), (-1, -1), 10),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5d2")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f4")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table


def pdf_response(story, filename):
    output = io.BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=letter, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36
    )
    document.build(story)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def escape_pdf(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def seed_demo_data():
    students = [
        Student(student_number="2024-00101", first_name="Alyssa", last_name="Reyes", program=PROGRAMS[0], year_level="3", section="A", year_section="3A"),
        Student(student_number="2024-00102", first_name="Marco", last_name="Santos", program=PROGRAMS[1], year_level="2", section="B", year_section="2B"),
        Student(student_number="2024-00103", first_name="Janelle", last_name="Cruz", program=PROGRAMS[2], year_level="4", section="A", year_section="4A"),
        Student(student_number="2024-00104", first_name="Paolo", last_name="Mendoza", program=PROGRAMS[3], year_level="1", section="A", year_section="1A"),
        Student(student_number="2024-00105", first_name="Kim", last_name="Dela Cruz", program=PROGRAMS[0], year_level="2", section="A", year_section="2A"),
        Student(student_number="2024-00106", first_name="Noel", last_name="Garcia", program=PROGRAMS[1], year_level="3", section="B", year_section="3B"),
    ]
    guards = [
        Guard(name="Ramon Villanueva", badge_number="G-001", station=LOCATION),
        Guard(name="Liza Mercado", badge_number="G-002", station=LOCATION),
        Guard(name="Joel Bautista", badge_number="G-003", station=LOCATION),
    ]
    db.session.add_all(students + guards)
    db.session.flush()
    now = datetime.now().replace(second=0, microsecond=0)
    samples = [
        (0, 0, "No ID", 1, "Student presented ID after verification."),
        (0, 1, "No necktie", 5, "Incomplete uniform."),
        (0, 2, "Bringing of vape", 11, "Vape device observed during entry."),
        (1, 2, "No ID", 8, "Advised to bring school ID."),
        (1, 0, "Sharp things like scissors", 14, "Sharp item observed during entry."),
        (2, 0, "Not wearing proper attire", 3, "Uniform not in accordance with campus policy."),
        (2, 2, "No ID", 9, "Student referred to the office."),
        (3, 1, "No ID", 4, "No ID presented at the entrance."),
        (3, 0, "Bringing of vape", 12, "Vape device observed during entry."),
        (4, 2, "Not wearing proper attire", 6, "Uniform not in accordance with campus policy."),
        (5, 1, "No ID", 7, "Temporary verification completed."),
        (4, 0, "Sharp things like scissors", 1, "Sharp item observed during entry."),
    ]
    for student_index, guard_index, kind, days_ago, remarks in samples:
        db.session.add(
            Violation(
                student=students[student_index],
                guard=guards[guard_index],
                guard_name=guards[guard_index].name,
                violation_type=kind,
                occurred_at=now - timedelta(days=days_ago),
                location=LOCATION,
                remarks=remarks,
                photo_filename="",
            )
        )
    db.session.commit()


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
