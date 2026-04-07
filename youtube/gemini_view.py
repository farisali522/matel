import datetime
import json
import threading

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.utils import timezone

from .engine_gemini import run_issue_analysis_worker, serialize_issue_analysis
from .models import DailyIssueAnalysis, RisetTask, YouTubeComment, YouTubeVideo


@login_required
def issue_analysis_api(request):
    target_date_raw = request.GET.get('date')
    try:
        target_date = datetime.date.fromisoformat(target_date_raw) if target_date_raw else timezone.localdate()
    except ValueError:
        return JsonResponse({"success": False, "error": "Invalid date"}, status=400)

    analysis = DailyIssueAnalysis.objects.filter(analysis_date=target_date).first()
    return JsonResponse({"success": True, "analysis": serialize_issue_analysis(analysis)})


@login_required
def run_issue_analysis(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Method not allowed"}, status=405)

    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        data = {}

    target_date_raw = data.get('date')
    try:
        target_date = datetime.date.fromisoformat(target_date_raw) if target_date_raw else timezone.localdate()
    except ValueError:
        return JsonResponse({"success": False, "error": "Invalid date"}, status=400)

    analysis, _ = DailyIssueAnalysis.objects.get_or_create(analysis_date=target_date)
    if analysis.status != 'Running':
        analysis.status = 'Pending'
        analysis.stop_requested = False
        analysis.error_message = ''
        analysis.save()
        threading.Thread(target=run_issue_analysis_worker, args=(target_date,), daemon=True).start()

    return JsonResponse({"success": True, "analysis": serialize_issue_analysis(analysis)})


@login_required
def stop_issue_analysis(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Method not allowed"}, status=405)

    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        data = {}

    target_date_raw = data.get('date')
    try:
        target_date = datetime.date.fromisoformat(target_date_raw) if target_date_raw else timezone.localdate()
    except ValueError:
        return JsonResponse({"success": False, "error": "Invalid date"}, status=400)

    analysis, _ = DailyIssueAnalysis.objects.get_or_create(analysis_date=target_date)
    analysis.stop_requested = True
    analysis.status = 'Stopped'
    analysis.error_message = 'Analisis dihentikan oleh pengguna.'
    analysis.generated_at = timezone.now()
    analysis.save()
    return JsonResponse({"success": True, "analysis": serialize_issue_analysis(analysis)})


def _safe_lines(items, fallback):
    return items if items else [fallback]


@login_required
def export_issue_report_pdf(request):
    target_date_raw = request.GET.get('date')
    try:
        target_date = datetime.date.fromisoformat(target_date_raw) if target_date_raw else timezone.localdate()
    except ValueError:
        return JsonResponse({"success": False, "error": "Invalid date"}, status=400)

    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except Exception:
        return HttpResponse(
            "PDF export butuh package 'reportlab'. Jalankan: pip install reportlab",
            status=500,
            content_type="text/plain; charset=utf-8",
        )

    issue_analysis = DailyIssueAnalysis.objects.filter(analysis_date=target_date).first()
    issue_data = serialize_issue_analysis(issue_analysis)
    tasks_on_date = RisetTask.objects.filter(timestamp__date=target_date).order_by('-timestamp')
    videos = list(YouTubeVideo.objects.filter(task__in=tasks_on_date).order_by('-view_count', '-id'))
    comments = list(
        YouTubeComment.objects.filter(task__in=tasks_on_date)
        .select_related('task', 'video')
        .order_by('-id')
    )

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="laporan_isu_{target_date.isoformat()}.pdf"'

    doc = SimpleDocTemplate(
        response,
        pagesize=A4,
        rightMargin=1.2 * cm,
        leftMargin=1.2 * cm,
        topMargin=1.2 * cm,
        bottomMargin=1.2 * cm,
    )

    styles = getSampleStyleSheet()
    title_style = styles['Heading1']
    title_style.fontName = 'Helvetica-Bold'
    title_style.fontSize = 16
    title_style.leading = 20

    section_style = styles['Heading2']
    section_style.fontName = 'Helvetica-Bold'
    section_style.fontSize = 11
    section_style.leading = 14
    section_style.spaceAfter = 6

    body_style = ParagraphStyle(
        'Body',
        parent=styles['BodyText'],
        fontName='Helvetica',
        fontSize=9,
        leading=13,
        alignment=TA_LEFT,
        spaceAfter=4,
    )
    small_style = ParagraphStyle(
        'Small',
        parent=body_style,
        fontSize=8,
        leading=11,
    )

    elements = []
    elements.append(Paragraph("Laporan Analisis Isu Harian MATEL", title_style))
    elements.append(Paragraph(f"Tanggal laporan: {target_date.strftime('%d %B %Y')}", body_style))
    elements.append(Spacer(1, 10))

    elements.append(Paragraph("1. Analisis Isu", section_style))
    elements.append(Paragraph(f"<b>Headline:</b> {issue_data.get('headline') or 'Belum ada headline isu.'}", body_style))
    elements.append(Paragraph(f"<b>Ringkasan:</b> {issue_data.get('summary') or 'Belum ada ringkasan isu.'}", body_style))
    elements.append(Paragraph(f"<b>Status:</b> {issue_data.get('status', 'Pending')}", body_style))
    elements.append(Paragraph(f"<b>Model:</b> {issue_data.get('model_name') or 'Belum tersedia'}", body_style))
    elements.append(Paragraph(f"<b>Sumber:</b> {issue_data.get('source_videos', 0)} video, {issue_data.get('source_comments', 0)} komentar", body_style))
    if issue_data.get('generated_at'):
        elements.append(Paragraph(f"<b>Terakhir dijalankan:</b> {issue_data['generated_at']}", body_style))
    if issue_data.get('error_message'):
        elements.append(Paragraph(f"<b>Error:</b> {issue_data['error_message']}", body_style))
    elements.append(Spacer(1, 8))

    issue_blocks = [
        ("Isu Dominan", _safe_lines(issue_data.get('dominant_issues'), "Belum ada isu dominan.")),
        ("Narasi Publik", _safe_lines(issue_data.get('public_response'), "Belum ada narasi publik.")),
        ("Narasi Kontra Isu", _safe_lines(issue_data.get('counter_issue'), "Belum ada narasi kontra isu.")),
        ("Narasi Penguatan", _safe_lines(issue_data.get('support_issue'), "Belum ada narasi penguatan.")),
        ("Analisis Buzzer", _safe_lines(issue_data.get('buzzer_analysis'), "Belum ada analisis buzzer.")),
        ("Rekomendasi", _safe_lines(issue_data.get('recommended_actions'), "Belum ada rekomendasi.")),
    ]
    for title, lines in issue_blocks:
        elements.append(Paragraph(title, section_style))
        for idx, line in enumerate(lines, start=1):
            elements.append(Paragraph(f"{idx}. {line}", body_style))
        elements.append(Spacer(1, 6))

    elements.append(PageBreak())
    elements.append(Paragraph("2. Konten Harian", section_style))
    if videos:
        video_rows = [[
            Paragraph("<b>Keyword</b>", small_style),
            Paragraph("<b>Judul</b>", small_style),
            Paragraph("<b>Tgl Upload</b>", small_style),
            Paragraph("<b>Views</b>", small_style),
            Paragraph("<b>Likes</b>", small_style),
            Paragraph("<b>Komentar</b>", small_style),
        ]]
        for video in videos:
            video_rows.append([
                Paragraph(video.task.query if video.task else "-", small_style),
                Paragraph(video.judul or "-", small_style),
                Paragraph(video.tanggal_upload or "-", small_style),
                Paragraph(f"{video.view_count or 0:,}", small_style),
                Paragraph(f"{video.like_count or 0:,}", small_style),
                Paragraph(f"{video.total_comms or 0:,}", small_style),
            ])
        video_table = Table(video_rows, colWidths=[2.2*cm, 7.4*cm, 2.4*cm, 2.1*cm, 2.1*cm, 2.1*cm], repeatRows=1)
        video_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f8fafc')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#0f172a')),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cbd5e1')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('PADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(video_table)
    else:
        elements.append(Paragraph("Belum ada data konten harian.", body_style))

    elements.append(PageBreak())
    elements.append(Paragraph("3. Lampiran Komen Harian", section_style))
    if comments:
        for idx, comment in enumerate(comments, start=1):
            meta = (
                f"<b>{idx}.</b> "
                f"{comment.task.query if comment.task else '-'} | "
                f"{comment.author or 'Anonim'} | "
                f"{comment.sentimen or 'Pending'} | "
                f"{comment.timestamp_komen.isoformat() if comment.timestamp_komen else '-'}"
            )
            elements.append(Paragraph(meta, small_style))
            elements.append(Paragraph(f"<b>Video:</b> {(comment.video.judul if comment.video else '-')}", small_style))
            elements.append(Paragraph(comment.isi_komentar or '-', body_style))
            elements.append(Spacer(1, 6))
    else:
        elements.append(Paragraph("Belum ada lampiran komentar harian.", body_style))

    doc.build(elements)
    return response
