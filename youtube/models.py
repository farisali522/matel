from django.db import models

class RisetTask(models.Model):
    """Gudang Induk: Menyimpan info query riset utama"""
    query = models.CharField(max_length=255)
    video_limit = models.IntegerField(default=5)
    comment_limit = models.IntegerField(default=10)
    status = models.CharField(max_length=50, default='Pending')
    total_count = models.IntegerField(default=0)
    is_analyzed = models.BooleanField(default=False) # Mark if AI Indobert has run
    timestamp = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"Riset: {self.query} (#{self.id})"

class YouTubeVideo(models.Model):
    """Gudang Statistik: Menyimpan rincian setiap video yang terdeteksi"""
    task = models.ForeignKey(RisetTask, on_delete=models.CASCADE, related_name='vids')
    judul = models.TextField()
    video_id = models.CharField(max_length=50) # Link YT ID
    view_count = models.BigIntegerField(default=0)
    like_count = models.BigIntegerField(default=0)
    total_comms = models.BigIntegerField(default=0)
    tanggal_upload = models.CharField(max_length=50, null=True, blank=True)
    
    def __str__(self):
        return self.judul[:50]

class YouTubeComment(models.Model):
    """Gudang Data: Menyimpan ribuan komentar YouTube secara detail"""
    task = models.ForeignKey(RisetTask, on_delete=models.CASCADE, related_name='comments')
    video = models.ForeignKey(YouTubeVideo, on_delete=models.CASCADE, related_name='video_comments', null=True) 
    comment_id = models.CharField(max_length=100, unique=True, null=True) # UNIQUE ID DARI YOUTUBE (Anti-Duplikat Absolut)
    author = models.CharField(max_length=255, null=True, blank=True)
    isi_komentar = models.TextField()
    like_komen = models.IntegerField(default=0)
    url_video = models.URLField(max_length=500)
    sentimen = models.CharField(max_length=50, null=True, blank=True) 
    timestamp_komen = models.DateTimeField(null=True, blank=True) # WAKTU ASLI KOMENTAR DI YOUTUBE 🏛️🚀
    reply_count = models.IntegerField(default=0) # JUMLAH BALASAN DARI USER LAIN 🚀

    class Meta:
        indexes = [
            models.Index(fields=['task']),
            models.Index(fields=['video']),
            models.Index(fields=['comment_id']),
        ]

    def __str__(self):
        return f"Komentar dari {self.author}"


class DailyIssueAnalysis(models.Model):
    """Ringkasan isu harian yang dihasilkan dari judul video dan komentar."""
    analysis_date = models.DateField(unique=True)
    status = models.CharField(max_length=30, default='Pending')
    stop_requested = models.BooleanField(default=False)
    headline = models.CharField(max_length=255, blank=True)
    summary = models.TextField(blank=True)
    dominant_issues = models.TextField(blank=True)
    public_response = models.TextField(blank=True)
    counter_issue = models.TextField(blank=True)
    support_issue = models.TextField(blank=True)
    buzzer_analysis = models.TextField(blank=True)
    recommended_actions = models.TextField(blank=True)
    source_videos = models.IntegerField(default=0)
    source_comments = models.IntegerField(default=0)
    model_name = models.CharField(max_length=100, blank=True)
    error_message = models.CharField(max_length=255, blank=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-analysis_date']

    def __str__(self):
        return f"Isu Harian {self.analysis_date}"
