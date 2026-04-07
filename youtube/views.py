from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.contrib.auth.decorators import login_required
from .models import RisetTask, YouTubeVideo, YouTubeComment, DailyIssueAnalysis
from .engine_gemini import run_issue_analysis_worker, serialize_issue_analysis
import yt_dlp
import pandas as pd
import threading
import json
import io
from django.utils import timezone
from django.db.models import Count, Sum, Case, When, IntegerField, F
from django.db.models.functions import TruncDate
import datetime

# --- AI SENTIMENT ENGINE (INDOBERT) ---
# Diimpor hanya saat dibutuhkan biar server awal gak keberatan
def get_sentiment_classifier():
    try:
        from transformers import pipeline
        # w11wo/indonesian-roberta-base-sentiment-classifier (public and stable)
        return pipeline("sentiment-analysis", model="w11wo/indonesian-roberta-base-sentiment-classifier")
    except Exception as e:
        print(f"--- AI ERROR: {e} ---")
        return None


def _video_upload_sort_key(video):
    raw_date = (video.tanggal_upload or "").strip()
    try:
        parsed_date = datetime.datetime.strptime(raw_date, "%Y-%m-%d").date()
        return (0, -parsed_date.toordinal(), (video.judul or "").lower())
    except (TypeError, ValueError):
        return (1, 0, (video.judul or "").lower())


# --- WORKER SCRAPING (ASINKRON) ---
def scraping_worker(task_id, query, v_limit, c_limit):
    try:
        task = RisetTask.objects.get(id=task_id)
        task.status = 'Running'
        task.save()

        ydl_opts = {
            'quiet': True, 'no_warnings': True, 'skip_download': True, 'nocheckcertificate': True,
            'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
        }

        # 1. CARI VIDEO
        with yt_dlp.YoutubeDL({**ydl_opts, 'extract_flat': False, 'playlist_items': f"1-{v_limit}"}) as ydl:
            search_results = ydl.extract_info(f"ytsearch{v_limit}:{query}", download=False)
            
            if 'entries' in search_results:
                for entry in search_results['entries']:
                    if not entry: continue
                    
                    raw_date = entry.get('upload_date', 'N/A')
                    if raw_date != 'N/A' and len(raw_date) == 8 and raw_date.isdigit():
                        raw_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
                    
                    # SIMPAN STATISTIK VIDEO KE TABEL YouTubeVideo (DATABASE MURNI)
                    video_obj = YouTubeVideo.objects.create(
                        task=task,
                        judul=entry.get('title', 'N/A'),
                        video_id=entry.get('id', 'N/A'),
                        view_count=entry.get('view_count') or 0,
                        like_count=entry.get('like_count') or 0,
                        total_comms=entry.get('comment_count') or 0,
                        tanggal_upload=raw_date
                    )

                    # 2. SEDOT KOMENTAR PER VIDEO (ISOLASI ERROR PER VIDEO)
                    try:
                        v_url = f"https://www.youtube.com/watch?v={video_obj.video_id}"
                        with yt_dlp.YoutubeDL({**ydl_opts, 'getcomments': True, 'max_comments': c_limit, 'retries': 3}) as ydl_c:
                            v_info = ydl_c.extract_info(v_url, download=False)
                            raw_comments = v_info.get('comments', [])
                            for c in raw_comments[:c_limit]:
                                isi = c.get('text', '')
                                if not isi: continue
                                raw_ts = c.get('timestamp')
                                comment_timestamp = None
                                if raw_ts:
                                    try:
                                        # Epoch timestamp is absolute time; store as aware UTC datetime.
                                        comment_timestamp = datetime.datetime.fromtimestamp(
                                            raw_ts, tz=datetime.timezone.utc
                                        )
                                    except (TypeError, ValueError, OSError):
                                        comment_timestamp = None
                                
                                # FILTER ANTI-DUPLIKAT (UNIQUE PER COMMENT ID)
                                c_id = c.get('id', None)
                                if c_id and not YouTubeComment.objects.filter(comment_id=c_id).exists():
                                    YouTubeComment.objects.create(
                                        task=task,
                                        video=video_obj,
                                        comment_id=c_id,
                                        author=c.get('author', 'Anonim'),
                                        isi_komentar=isi,
                                        like_komen=c.get('like_count', 0),
                                        url_video=v_url,
                                        timestamp_komen=comment_timestamp,
                                        reply_count=c.get('reply_count', 0)
                                    )
                    except Exception as ve:
                        # Video ini bermasalah, lewati saja demi keamanan riset lainnya!
                        print(f"--- SKIPPING VIDEO {video_obj.video_id}: {ve} ---")
                        continue

        # UPDATE STATUS AKHIR
        task.total_count = task.comments.count()
        task.status = 'Completed'
        task.save()

    except Exception as e:
        try:
            task = RisetTask.objects.get(id=task_id)
            task.status = f"Error: {str(e)[:50]}"
            task.save()
        except: pass

# --- ROUTES DASHBOARD ---

@login_required
def dashboard(request):
    total_tasks = RisetTask.objects.count()
    target_issue_date = timezone.localdate()
    
    # Agregasi Video per hari (Berdasarkan jadwal task)
    v_agg = YouTubeVideo.objects.annotate(date=TruncDate('task__timestamp')).values('date').annotate(
        total_konten=Count('id'),
        total_views=Sum('view_count'),
        total_komentar_asli=Sum('total_comms')
    ).order_by('date')
    
    # Agregasi Komentar per hari
    c_agg = YouTubeComment.objects.annotate(date=TruncDate('task__timestamp')).values('date').annotate(
        total_samples=Count('id'),
        total_pos=Count(Case(When(sentimen='Positive', then=1), output_field=IntegerField())),
        total_neu=Count(Case(When(sentimen='Neutral', then=1), output_field=IntegerField())),
        total_neg=Count(Case(When(sentimen='Negative', then=1), output_field=IntegerField()))
    ).order_by('date')
    
    # Merge into dictionary
    daily_map = {}
    for v in v_agg:
        d_str = v['date'].strftime("%Y-%m-%d") if v['date'] else "Unknown"
        daily_map[d_str] = {
            "date": d_str,
            "konten": v['total_konten'] or 0,
            "views": v['total_views'] or 0,
            "komens": v['total_komentar_asli'] or 0,
            "samples": 0, "pos": 0, "neu": 0, "neg": 0
        }
    
    for c in c_agg:
        d_str = c['date'].strftime("%Y-%m-%d") if c['date'] else "Unknown"
        if d_str not in daily_map:
            daily_map[d_str] = {"date": d_str, "konten": 0, "views": 0, "komens": 0, "samples": 0, "pos": 0, "neu": 0, "neg": 0}
        daily_map[d_str]["samples"] = c['total_samples'] or 0
        daily_map[d_str]["pos"] = c['total_pos'] or 0
        daily_map[d_str]["neu"] = c['total_neu'] or 0
        daily_map[d_str]["neg"] = c['total_neg'] or 0

    sorted_daily = sorted(list(daily_map.values()), key=lambda x: x['date'])
    
    import datetime
    filter_harian = request.GET.get('filter_harian', '')
    filter_bulanan = request.GET.get('filter_bulanan', '')
    
    v_qs = YouTubeVideo.objects.all()
    c_qs = YouTubeComment.objects.all()
    today_date = datetime.date.today().strftime("%Y-%m-%d")
    
    # Ambil Statistik Hari Ini (Default)
    v_today = v_qs.filter(task__timestamp__date=today_date)
    c_today = c_qs.filter(task__timestamp__date=today_date)
    
    custom_stats = {
        "mode": "AKTIVITAS",
        "label": today_date,
        "konten": v_today.count(),
        "views": v_today.aggregate(t=Sum('view_count'))['t'] or 0,
        "komens": c_today.count(),
        "pos": c_today.filter(sentimen='Positive').count(),
        "neg": c_today.filter(sentimen='Negative').count()
    }

    # Ambil Log Aktivitas Terkini (Rangkuman Per Hari) - VERSI AUDIT JUJUR
    
    # Ambil daftar tanggal unik dari RisetTask
    date_list = RisetTask.objects.annotate(date=TruncDate('timestamp')).values('date').distinct().order_by('-date')[:10]
    
    summary_list = []
    for d in date_list:
        target_date = d['date']
        # Hitung murni dari RisetTask di tanggal tersebut
        tasks_on_date = RisetTask.objects.filter(timestamp__date=target_date)
        
        v_count = YouTubeVideo.objects.filter(task__in=tasks_on_date).count()
        v_views = YouTubeVideo.objects.filter(task__in=tasks_on_date).aggregate(Sum('view_count'))['view_count__sum'] or 0
        
        comms_on_date = YouTubeComment.objects.filter(task__in=tasks_on_date)
        c_count = comms_on_date.count()
        p_count = comms_on_date.filter(sentimen='Positive').count()
        n_count = comms_on_date.filter(sentimen='Negative').count()
        
        # Grouping by Query on specific date
        query_map = {}
        for t in tasks_on_date:
            q_name = t.query.upper().strip()
            if q_name not in query_map:
                query_map[q_name] = {"query": q_name, "v_count": 0, "c_sample": 0, "pos": 0, "neg": 0, "video_titles": []}
            
            query_map[q_name]["v_count"] += t.vids.count()
            
            # Hitung Sentimen per Isu
            c_qs = t.comments.all()
            query_map[q_name]["c_sample"] += c_qs.count()
            query_map[q_name]["pos"] += c_qs.filter(sentimen='Positive').count()
            query_map[q_name]["neg"] += c_qs.filter(sentimen='Negative').count()
            
            # Ambil Judul Video Unik dari Task ini
            sorted_videos = sorted(t.vids.all(), key=_video_upload_sort_key)
            for v in sorted_videos:
                query_map[q_name]["video_titles"].append({
                    "judul": v.judul, 
                    "id": v.video_id,
                    "t_upload": v.tanggal_upload or "N/A"
                })
            
        summary_list.append({
            "date": target_date,
            "total_konten": v_count,
            "total_views": v_views,
            "total_comms": c_count,
            "pos_count": p_count,
            "neg_count": n_count,
            "tasks": list(query_map.values())
        })
    
    context = {
        "total_tasks": total_tasks,
        "recent_tasks": summary_list,
        "today_stats": custom_stats,
        "summary_list": summary_list,
        "now": datetime.date.today()
    }

    issue_analysis = DailyIssueAnalysis.objects.filter(analysis_date=target_issue_date).first()
    context["issue_date"] = target_issue_date.isoformat()
    context["issue_analysis_json"] = json.dumps(serialize_issue_analysis(issue_analysis), ensure_ascii=False)
    return render(request, "content/dashboard.html", context)

@login_required
def index(request):
    return render(request, "content/youtube_main.html")

@login_required
def start_scrape(request):
    if request.method == "POST":
        query = request.POST.get("query")
        v_limit = int(request.POST.get("video_limit", 5))
        c_limit = int(request.POST.get("comment_limit", 10))
        
        task = RisetTask.objects.create(query=query, video_limit=v_limit, comment_limit=c_limit)
        threading.Thread(target=scraping_worker, args=(task.id, query, v_limit, c_limit)).start()
        
        return JsonResponse({"success": True})
    return JsonResponse({"success": False})

@login_required
def status_api(request):
    all_tasks = RisetTask.objects.all().order_by('-timestamp')
    
    tasks_list = []
    for t in all_tasks:
        vids_data = []
        total_v = 0; total_l = 0
        sorted_videos = sorted(t.vids.all(), key=_video_upload_sort_key)
        for v in sorted_videos:
            vids_data.append({
                "judul": v.judul, 
                "video_id": v.video_id,
                "views": v.view_count, 
                "likes": v.like_count,
                "comments": v.total_comms,
                "tanggal_upload": v.tanggal_upload or "Unknown"
            })
            total_v += v.view_count; total_l += v.like_count
            
        # AGREGASI SENTIMEN
        comms = t.comments.all()
        s_counts = {"Positive": 0, "Neutral": 0, "Negative": 0}
        for c in comms:
            if c.sentimen in s_counts: s_counts[c.sentimen] += 1

        total_s = sum(s_counts.values())
        s_stats = {k: f"{(v/total_s*100):.1f}%" if total_s > 0 else "0%" for k, v in s_counts.items()}

        bulan_indo = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
        ts_str = f"{t.timestamp.strftime('%d')} {bulan_indo[t.timestamp.month]} {t.timestamp.strftime('%Y')} Jam {t.timestamp.strftime('%H:%M')} WIB"

        tasks_list.append({
            "task_id": t.id, "query": t.query, "status": t.status,
            "count": comms.count(), 
            "is_analyzed": t.is_analyzed,
            "timestamp": ts_str,
            "videos": vids_data, "total_v": total_v, "total_l": total_l,
            "s_stats": s_stats
        })
        
    return JsonResponse({"history": tasks_list})

@login_required
def view_data_api(request, task_id):
    # DUKUNGAN FILTER TANGGAL HARIAN (DASHBOARD MODE)
    target_date = request.GET.get('date')
    
    if target_date:
        # Tarik SEMUA komentar dari semua task di tanggal tersebut
        comments_qs = YouTubeComment.objects.filter(task__timestamp__date=target_date)
    else:
        # Default: Filter per Task ID (YouTube Engine Mode)
        comments_qs = YouTubeComment.objects.filter(task_id=task_id)
        
    comments = comments_qs.select_related('video', 'task').order_by(
        F('timestamp_komen').desc(nulls_last=True), '-id'
    ).values(
        'id', 'author', 'isi_komentar', 'like_komen', 'url_video', 'sentimen', 'task__query',
        'video__judul', 'video__view_count', 'video__like_count', 'video__total_comms',
        'video__tanggal_upload', 'timestamp_komen', 'reply_count'
    )
    return JsonResponse({
        "success": True, 
        "data": list(comments), 
        "total": comments_qs.count()
    })

@login_required
def delete_task(request, task_id):
    RisetTask.objects.filter(id=task_id).delete()
    return JsonResponse({"success": True})

@login_required
def export_excel(request, task_id):
    task = get_object_or_404(RisetTask, id=task_id)
    
    # 1. SHEET DATA KOMENTAR
    comments = YouTubeComment.objects.filter(task=task)
    data_list = []
    for c in comments:
        data_list.append({
            "JUDUL_VIDEO": c.video.judul if c.video else "N/A",
            "AUTHOR": c.author,
            "KOMENTAR": c.isi_komentar,
            "SENTIMEN_AI": c.sentimen if c.sentimen else "Pending",
            "LIKE_KOMEN": c.like_komen,
            "LINK_YT": c.url_video
        })
    df_main = pd.DataFrame(data_list)
    
    # 2. SHEET REKAPITULASI VIDEO (SQLITE MURNI)
    vids = task.vids.all()
    recap_list = []
    for v in vids:
        recap_list.append({
            "JUDUL": v.judul, "VIEWS": v.view_count, "LIKES": v.like_count, "KOMENTAR_TERDETEKSI": v.total_comms
        })
    df_recap = pd.DataFrame(recap_list)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df_main.to_excel(writer, sheet_name='Dataset_Komentar', index=False)
        df_recap.to_excel(writer, sheet_name='Rekap_Statistik_Video', index=False)
    
    output.seek(0)
    response = HttpResponse(output, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="riset_{task.id}_{task.query}.xlsx"'
    return response

# --- ENGINE ANALISIS SENTIMEN AI ---
def sentiment_worker(task_id):
    try:
        task = RisetTask.objects.get(id=task_id)
        task.status = 'Analyzing'
        task.save()

        clf = get_sentiment_classifier()
        if not clf:
            task.status = 'Error: AI Library Missing'
            task.save()
            return

        comments = task.comments.all()
        # Willy/indobert-sentiment-analysis menggunakan label text: negative, neutral, positive
        for idx, c in enumerate(comments):
            try:
                if not c.isi_komentar: continue
                # IndoBERT (Willy) limit input max 512 tokens
                result = clf(c.isi_komentar[:512])[0]
                # Normalisasi label: 'negative' jadi 'Negative', dst.
                label_raw = result['label'].lower()
                if label_raw == 'negative': c.sentimen = 'Negative'
                elif label_raw == 'positive': c.sentimen = 'Positive'
                elif label_raw == 'neutral': c.sentimen = 'Neutral'
                else: c.sentimen = result['label'].capitalize()
                
                c.save()
                
                # Update progress di status biar Bos John gak bosen nunggu (Update tiap 5 baris)
                if idx % 5 == 0:
                    task.status = f"Analyzing: {idx}/{comments.count()}"
                    task.save()
            except Exception as item_error:
                print(f"--- FAILED ANALYZING ROW {idx}: {item_error} ---")
                continue

        task.status = 'Completed'
        task.is_analyzed = True
        task.save()
    except Exception as e:
        task = RisetTask.objects.get(id=task_id)
        task.status = f"AI Error: {str(e)[:50]}"
        task.save()

@login_required
def run_sentiment(request, task_id):
    task = get_object_or_404(RisetTask, id=task_id)
    if task.status != 'Completed':
        return JsonResponse({
            "success": False,
            "error": "Scraping belum selesai. IndoBERT hanya bisa dijalankan setelah status COMPLETE."
        }, status=400)
    if task.is_analyzed:
        return JsonResponse({
            "success": False,
            "error": "Sentiment Analysis sudah dijalankan untuk dataset ini dan tidak bisa diulang."
        }, status=400)
    threading.Thread(target=sentiment_worker, args=(task_id,)).start()
    return JsonResponse({"success": True})

@login_required
def update_sentiment(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            c_id = data.get('comment_id')
            new_label = data.get('label')
            if c_id and new_label:
                c = YouTubeComment.objects.get(id=c_id)
                c.sentimen = new_label
                c.save()
                return JsonResponse({"success": True})
        except Exception as e:
            return JsonResponse({"success": False, "error": str(e)})
    return JsonResponse({"success": False})

@login_required
def youtube_detail(request, task_id):
    task = get_object_or_404(RisetTask, id=task_id)
    vids = task.vids.all()
    total_v = sum(v.view_count for v in vids)
    total_l = sum(v.like_count for v in vids)
    
    context = {
        'task': task,
        'total_v': f"{total_v:,}",
        'total_l': f"{total_l:,}",
        'total_vids': vids.count()
    }
    return render(request, 'content/youtube_detail.html', context)

@login_required
def delete_comment(request, comment_id):
    try:
        YouTubeComment.objects.filter(id=comment_id).delete()
        return JsonResponse({"success": True})
    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)})
