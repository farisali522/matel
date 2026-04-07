import json
import os

from django.utils import timezone

from .gemini_prompt import build_issue_prompt
from .models import DailyIssueAnalysis, RisetTask, YouTubeComment, YouTubeVideo


def get_gemini_model():
    api_key = os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
    if not api_key:
        try:
            from decouple import config as env_config
            api_key = env_config('GEMINI_API_KEY', default=env_config('GOOGLE_API_KEY', default=''))
        except Exception:
            api_key = ''
    if not api_key:
        raise RuntimeError('GEMINI_API_KEY not found in environment')

    try:
        import google.generativeai as genai
    except Exception as exc:
        raise RuntimeError(f'Gemini library missing: {exc}') from exc

    genai.configure(api_key=api_key)


def parse_bullets(text):
    if not text:
        return []
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip('-*0123456789. ').strip()
        if line:
            lines.append(line)
    return lines


def strip_code_fence(text):
    cleaned = text.strip()
    if cleaned.startswith('```'):
        cleaned = cleaned.split('\n', 1)[1] if '\n' in cleaned else cleaned
        if cleaned.endswith('```'):
            cleaned = cleaned[:-3]
    return cleaned.strip()


def build_issue_payload(target_date):
    tasks_on_date = RisetTask.objects.filter(timestamp__date=target_date).order_by('-timestamp')
    videos_qs = YouTubeVideo.objects.filter(task__in=tasks_on_date).select_related('task')
    comments_qs = (
        YouTubeComment.objects.filter(task__in=tasks_on_date)
        .select_related('video', 'task')
        .order_by('-like_komen', '-reply_count', '-id')
    )
    comments = list(comments_qs[:120])
    videos = list(videos_qs[:40])

    payload = {
        "date": target_date.isoformat(),
        "scrape_keywords": list(tasks_on_date.values_list('query', flat=True).distinct()),
        "videos": [],
        "source_videos": videos_qs.count(),
        "source_comments": comments_qs.count(),
        "sentiment_breakdown": {
            "positive": comments_qs.filter(sentimen='Positive').count(),
            "neutral": comments_qs.filter(sentimen='Neutral').count(),
            "negative": comments_qs.filter(sentimen='Negative').count(),
            "pending": comments_qs.filter(sentimen__isnull=True).count() + comments_qs.filter(sentimen='Pending').count(),
        },
        "comment_samples": [],
    }

    for idx, video in enumerate(videos, start=1):
        payload["videos"].append({
            "no": idx,
            "keyword": video.task.query if video.task else "",
            "title": video.judul or "",
            "video_id": video.video_id or "",
            "upload_date": video.tanggal_upload or "",
            "views": video.view_count or 0,
            "likes": video.like_count or 0,
            "comments_detected": video.total_comms or 0,
        })

    for idx, comment in enumerate(comments, start=1):
        payload["comment_samples"].append({
            "no": idx,
            "keyword": comment.task.query if comment.task else "",
            "author": comment.author or "Anonim",
            "video": comment.video.judul if comment.video else "N/A",
            "video_upload_date": comment.video.tanggal_upload if comment.video and comment.video.tanggal_upload else "",
            "comment_timestamp": comment.timestamp_komen.isoformat() if comment.timestamp_komen else "",
            "sentiment": comment.sentimen or "Pending",
            "likes": comment.like_komen or 0,
            "replies": comment.reply_count or 0,
            "text": (comment.isi_komentar or "")[:320],
        })

    return payload


def save_issue_analysis_result(analysis, payload, parsed, model_name):
    dominant_issues = parsed.get('dominant_issues', [])
    public_response = parsed.get('public_response', [])
    counter_issue = parsed.get('counter_issue', [])
    support_issue = parsed.get('support_issue', [])
    buzzer_analysis = parsed.get('buzzer_analysis', [])
    recommended_actions = parsed.get('recommended_actions', [])

    if isinstance(dominant_issues, str):
        dominant_issues = [dominant_issues]
    if isinstance(public_response, str):
        public_response = [public_response]
    if isinstance(counter_issue, str):
        counter_issue = [counter_issue]
    if isinstance(support_issue, str):
        support_issue = [support_issue]
    if isinstance(buzzer_analysis, str):
        buzzer_analysis = [buzzer_analysis]
    if isinstance(recommended_actions, str):
        recommended_actions = [recommended_actions]

    analysis.status = 'Completed'
    analysis.headline = parsed.get('headline', '')[:255]
    analysis.summary = parsed.get('summary', '')
    analysis.dominant_issues = '\n'.join(dominant_issues)
    analysis.public_response = '\n'.join(public_response)
    analysis.counter_issue = '\n'.join(counter_issue)
    analysis.support_issue = '\n'.join(support_issue)
    analysis.buzzer_analysis = '\n'.join(buzzer_analysis)
    analysis.recommended_actions = '\n'.join(recommended_actions)
    analysis.source_videos = payload['source_videos']
    analysis.source_comments = payload['source_comments']
    analysis.model_name = model_name
    analysis.stop_requested = False
    analysis.error_message = ''
    analysis.generated_at = timezone.now()
    analysis.save()


def generate_issue_analysis_with_retry(prompt):
    try:
        import google.generativeai as genai
    except Exception as exc:
        raise RuntimeError(f'Gemini library missing: {exc}') from exc

    configured_model = os.getenv('GEMINI_MODEL')
    try:
        from decouple import config as env_config
        configured_model = configured_model or env_config('GEMINI_MODEL', default='')
    except Exception:
        configured_model = configured_model or ''

    candidate_models = [configured_model, 'gemini-2.5-flash', 'gemini-2.5-flash-lite']
    last_error = None
    for model_name in [name for name in candidate_models if name]:
        try:
            model = genai.GenerativeModel(model_name)
            response = model.generate_content(prompt)
            return response, model_name
        except Exception as exc:
            last_error = exc

    raise RuntimeError(str(last_error) if last_error else 'No usable Gemini model found')


def run_issue_analysis_worker(target_date):
    analysis, _ = DailyIssueAnalysis.objects.get_or_create(analysis_date=target_date)
    payload = build_issue_payload(target_date)

    analysis.refresh_from_db()
    if analysis.stop_requested:
        analysis.status = 'Stopped'
        analysis.error_message = 'Analisis dihentikan oleh pengguna.'
        analysis.generated_at = timezone.now()
        analysis.save()
        return

    analysis.status = 'Running'
    analysis.stop_requested = False
    analysis.source_videos = payload['source_videos']
    analysis.source_comments = payload['source_comments']
    analysis.error_message = ''
    analysis.save()

    if not payload['source_comments']:
        analysis.status = 'Empty'
        analysis.stop_requested = False
        analysis.headline = 'Belum ada komentar untuk dianalisis'
        analysis.summary = 'Scraping hari ini belum menghasilkan komentar, jadi Gemini belum punya bahan analisis isu.'
        analysis.dominant_issues = ''
        analysis.public_response = ''
        analysis.counter_issue = ''
        analysis.support_issue = ''
        analysis.buzzer_analysis = ''
        analysis.recommended_actions = ''
        analysis.generated_at = timezone.now()
        analysis.save()
        return

    try:
        get_gemini_model()
        prompt = build_issue_prompt(target_date, payload)
        response, model_name = generate_issue_analysis_with_retry(prompt)
        analysis.refresh_from_db()
        if analysis.stop_requested:
            analysis.status = 'Stopped'
            analysis.error_message = 'Analisis dihentikan oleh pengguna.'
            analysis.generated_at = timezone.now()
            analysis.save()
            return
        raw_text = strip_code_fence(getattr(response, 'text', '') or '')
        parsed = json.loads(raw_text)
        save_issue_analysis_result(analysis, payload, parsed, model_name)
    except Exception as exc:
        analysis.refresh_from_db()
        if analysis.stop_requested:
            analysis.status = 'Stopped'
            analysis.error_message = 'Analisis dihentikan oleh pengguna.'
            analysis.generated_at = timezone.now()
            analysis.save()
            return
        analysis.status = 'Error'
        analysis.stop_requested = False
        analysis.error_message = str(exc)[:255]
        analysis.generated_at = timezone.now()
        analysis.save()


def serialize_issue_analysis(analysis):
    if not analysis:
        return {
            "exists": False,
            "status": "Pending",
            "stop_requested": False,
            "headline": "",
            "summary": "",
            "dominant_issues": [],
            "public_response": [],
            "counter_issue": [],
            "support_issue": [],
            "buzzer_analysis": [],
            "recommended_actions": [],
            "source_videos": 0,
            "source_comments": 0,
            "generated_at": "",
            "model_name": "",
            "error_message": "",
        }

    generated_at = ""
    if analysis.generated_at:
        local_dt = timezone.localtime(analysis.generated_at)
        generated_at = local_dt.strftime("%d %b %Y %H:%M")

    return {
        "exists": True,
        "status": analysis.status,
        "stop_requested": analysis.stop_requested,
        "headline": analysis.headline,
        "summary": analysis.summary,
        "dominant_issues": parse_bullets(analysis.dominant_issues),
        "public_response": parse_bullets(analysis.public_response),
        "counter_issue": parse_bullets(analysis.counter_issue),
        "support_issue": parse_bullets(analysis.support_issue),
        "buzzer_analysis": parse_bullets(analysis.buzzer_analysis),
        "recommended_actions": parse_bullets(analysis.recommended_actions),
        "source_videos": analysis.source_videos,
        "source_comments": analysis.source_comments,
        "generated_at": generated_at,
        "model_name": analysis.model_name,
        "error_message": analysis.error_message,
    }
