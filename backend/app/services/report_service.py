"""
Generates a polished PDF report for a completed interview using reportlab.
"""
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)

from app.config import settings
from app import models

os.makedirs(settings.REPORT_STORAGE_DIR, exist_ok=True)


def _detailed_scores(interview: models.Interview) -> dict[str, float]:
    dimensions = ("technical", "communication", "confidence", "reasoning", "examples", "problem_solving")
    rows = []
    for round_obj in interview.rounds:
        for qa in round_obj.qa_pairs:
            scores = (qa.evaluation_details or {}).get("scores", {})
            if scores:
                rows.append(scores)
    defaults = {
        "technical": interview.technical_score or 0.0,
        "communication": interview.communication_score or 0.0,
        "confidence": interview.confidence_score or 0.0,
        "reasoning": interview.overall_score or 0.0,
        "examples": interview.overall_score or 0.0,
        "problem_solving": interview.overall_score or 0.0,
    }
    result = {}
    for key in dimensions:
        values = [float(row[key]) for row in rows if row.get(key) is not None]
        result[key] = round(sum(values) / len(values), 1) if values else round(defaults[key], 1)
    return result



def generate_pdf_report(interview: models.Interview, user: models.User) -> str:
    filename = f"report_{interview.id}.pdf"
    filepath = os.path.join(settings.REPORT_STORAGE_DIR, filename)

    doc = SimpleDocTemplate(filepath, pagesize=A4, topMargin=20 * mm, bottomMargin=20 * mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TitleCustom", parent=styles["Title"], textColor=colors.HexColor("#1E3A8A"))
    h2_style = ParagraphStyle("H2Custom", parent=styles["Heading2"], textColor=colors.HexColor("#1E40AF"))
    body_style = styles["BodyText"]

    story = []
    story.append(Paragraph("AI Mock Interview Report", title_style))
    story.append(Paragraph("Machine Learning Engineer &mdash; Campus Placement Track", body_style))
    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", color=colors.HexColor("#93C5FD")))
    story.append(Spacer(1, 12))

    meta = [
        ["Candidate", user.full_name],
        ["Email", user.email],
        ["Interview Date", interview.started_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")],
        ["Status", interview.status.value.replace("_", " ").title()],
        ["Decision", interview.decision or "N/A"],
    ]
    meta_table = Table(meta, colWidths=[120, 350])
    meta_table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#334155")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 8))
    story.append(Paragraph("Important: this is an AI assessment recommendation. It does not guarantee employment; the final hiring decision belongs to authorized HR personnel.", body_style))
    story.append(Spacer(1, 16))

    story.append(Paragraph("Overall Scores", h2_style))
    detailed = _detailed_scores(interview)
    score_data = [
        ["Metric", "Score (out of 10)"],
        ["Technical", f"{detailed['technical']}"],
        ["Communication", f"{detailed['communication']}"],
        ["Confidence", f"{detailed['confidence']}"],
        ["Reasoning", f"{detailed['reasoning']}"],
        ["Examples", f"{detailed['examples']}"],
        ["Problem Solving", f"{detailed['problem_solving']}"],
        ["Integrity", f"{round((interview.integrity_score or 100) / 10, 1)}"],
        ["Overall", f"{interview.overall_score or 0}"],
    ]
    score_table = Table(score_data, colWidths=[200, 200])
    score_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(score_table)
    story.append(Spacer(1, 16))

    story.append(Paragraph("Round-by-Round Breakdown", h2_style))
    round_data = [["Interview Stage", "Technical", "Communication", "Confidence", "Benchmark"]]
    for r in sorted(interview.rounds, key=lambda x: x.round_index):
        round_data.append([
            settings.ROUND_LABELS.get(r.round_name, r.round_name.replace("_", " ").title()),
            f"{r.technical_score or 0}",
            f"{r.communication_score or 0}",
            f"{r.confidence_score or 0}",
            "Met" if r.advanced_to_next else "Developing",
        ])
    round_table = Table(round_data, colWidths=[170, 75, 95, 75, 65])
    round_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2563EB")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
    ]))
    story.append(round_table)
    story.append(Spacer(1, 16))


    story.append(Paragraph("Question-by-Question Analysis", h2_style))
    for r in sorted(interview.rounds, key=lambda x: x.round_index):
        for idx, qa in enumerate(sorted(r.qa_pairs, key=lambda x: x.asked_at), 1):
            label = "Follow-up" if qa.is_followup else f"Q{idx}"
            story.append(Paragraph(f"<b>{label}: {escape(qa.question_text or '')}</b>", body_style))
            story.append(Paragraph(f"<b>Candidate:</b> {escape(qa.transcript or 'No scored answer')}", body_style))
            if qa.score is not None:
                story.append(Paragraph(f"<b>Score:</b> {qa.score:.1f}/10 &nbsp;&nbsp; <b>Evaluation:</b> {escape(qa.feedback or '')}", body_style))
                details = qa.evaluation_details or {}
                detected = details.get('detected_concepts') or []
                missing = details.get('missing_concepts') or []
                if detected: story.append(Paragraph(f"<b>Recognized concepts:</b> {', '.join(detected[:6])}", body_style))
                if missing: story.append(Paragraph(f"<b>Could improve with:</b> {', '.join(missing[:4])}", body_style))
            story.append(Spacer(1, 8))
    story.append(Spacer(1, 10))

    def bullet_list(title, items):
        story.append(Paragraph(title, h2_style))
        for item in (items or []):
            story.append(Paragraph(f"&bull; {item}", body_style))
        story.append(Spacer(1, 12))

    bullet_list("Strengths", interview.strengths)
    bullet_list("Areas to Improve", interview.weaknesses)
    bullet_list("Learning Recommendations", interview.recommendations)

    story.append(HRFlowable(width="100%", color=colors.HexColor("#93C5FD")))
    story.append(Spacer(1, 6))
    story.append(Paragraph(
        f"Generated on {datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y, %I:%M %p')} IST by AI Mock Interview System",
        ParagraphStyle("Footer", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#94A3B8")),
    ))

    doc.build(story)
    return filepath
