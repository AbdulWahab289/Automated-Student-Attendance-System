"""Printable PDF reports."""
from datetime import date
from pathlib import Path

from fpdf import FPDF

# A Unicode font so that names in any alphabet it covers print correctly.
FONTS = [("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
         ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
NAVY, BLUE, RED, GREY = (22, 33, 61), (47, 98, 240), (180, 35, 24), (110, 118, 135)


class Report(FPDF):
    def __init__(self, title, subtitle):
        super().__init__()
        self.family_name, self.unicode = "Helvetica", False
        for regular, bold in FONTS:
            if Path(regular).exists() and Path(bold).exists():
                self.add_font("body", "", regular)
                self.add_font("body", "B", bold)
                self.family_name, self.unicode = "body", True
                break
        self.set_auto_page_break(True, margin=16)
        self.add_page()
        self.set_fill_color(*NAVY)
        self.rect(0, 0, 210, 32, "F")
        self.set_fill_color(255, 255, 255)      # or every table cell below is filled navy
        self.set_text_color(255, 255, 255)
        self.text_line(title, 18, bold=True, y=7)
        self.text_line(subtitle, 10, y=19)
        self.set_text_color(*NAVY)
        self.set_y(40)

    def clean(self, value):
        text = str(value)
        return text if self.unicode else text.encode("latin-1", "replace").decode("latin-1")

    def use(self, size, bold=False):
        self.set_font(self.family_name, "B" if bold else "", size)

    def text_line(self, value, size, bold=False, y=None, x=None):
        self.use(size, bold)
        if y is not None:
            self.set_y(y)
        if x is not None:
            self.set_x(x)
        self.cell(0, size * 0.55, self.clean(value), new_x="LMARGIN", new_y="NEXT")

    def grid(self, header, rows, widths, red=()):
        self.use(9)
        with super().table(col_widths=widths, line_height=6.5, borders_layout="HORIZONTAL_LINES",
                           text_align="LEFT") as table:
            table.row([self.clean(cell) for cell in header])
            for index, row in enumerate(rows):
                self.set_text_color(*(RED if index in red else NAVY))
                table.row([self.clean(cell) for cell in row])
        self.set_text_color(*NAVY)

    def footer(self):
        self.set_y(-12)
        self.set_text_color(*GREY)
        self.use(8)
        self.cell(0, 6, f"AttendEase, {date.today():%d %b %Y}, page {self.page_no()}", align="R")


def _percent(value):
    return "-" if value is None else f"{value}%"


def class_report(course, period, summaries, minimum):
    pdf = Report(f"Attendance report: {course}", period)
    pdf.text_line(f"{len(summaries)} students. Minimum attendance {minimum}%; students below it are in red.", 10)
    pdf.ln(3)
    if summaries:
        pdf.grid(["Student", "Number", "Classes", "Present", "Late", "Absent", "Excused", "Attendance"],
                 [[s["name"], s["registration_number"], s["classes"], s["Present"], s["Late"],
                   s["Absent"], s["Excused"], _percent(s["percent"])] for s in summaries],
                 (48, 30, 17, 17, 13, 16, 18, 22),
                 red={i for i, s in enumerate(summaries) if s["at_risk"]})
    return bytes(pdf.output())


def student_report(course, student, history, photo=None):
    pdf = Report(student["name"], f"{student['registration_number']}, {course}")
    left = 10
    if photo:
        pdf.image(str(photo), x=10, y=40, w=30, h=30)
        left = 46
    pdf.text_line(f"Attendance: {_percent(student['percent'])}", 20, bold=True, y=42, x=left)
    pdf.text_line(f"Present {student['Present']}    Late {student['Late']}    Absent {student['Absent']}"
                  f"    Excused {student['Excused']}    Classes {student['classes']}", 10, x=left)
    if student["advice"]:
        pdf.text_line(student["advice"], 10, x=left)
    pdf.set_y(78)
    if history:
        pdf.grid(["Date", "Status", "Recorded by"],
                 [[f"{row[3]:%a, %d %b %Y}", row[5], "Camera" if row[6] == "Face" else "Teacher"]
                  for row in history], (70, 50, 50),
                 red={i for i, row in enumerate(history) if row[5] == "Absent"})
    else:
        pdf.text_line("No attendance recorded yet.", 10)
    return bytes(pdf.output())
