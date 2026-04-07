from django.contrib import admin

from .models import DailyIssueAnalysis, RisetTask, YouTubeComment, YouTubeVideo


@admin.register(RisetTask)
class RisetTaskAdmin(admin.ModelAdmin):
    list_display = ('id', 'query', 'status', 'video_limit', 'comment_limit', 'total_count', 'is_analyzed', 'timestamp')
    list_filter = ('status', 'is_analyzed', 'timestamp')
    search_fields = ('query',)
    ordering = ('-timestamp',)


@admin.register(YouTubeVideo)
class YouTubeVideoAdmin(admin.ModelAdmin):
    list_display = ('id', 'judul_short', 'task', 'video_id', 'view_count', 'like_count', 'total_comms', 'tanggal_upload')
    list_filter = ('tanggal_upload', 'task__timestamp')
    search_fields = ('judul', 'video_id', 'task__query')
    ordering = ('-id',)

    def judul_short(self, obj):
        return obj.judul[:80]
    judul_short.short_description = 'Judul'


@admin.register(YouTubeComment)
class YouTubeCommentAdmin(admin.ModelAdmin):
    list_display = ('id', 'author', 'task', 'video', 'sentimen', 'like_komen', 'reply_count', 'timestamp_komen')
    list_filter = ('sentimen', 'timestamp_komen', 'task__timestamp')
    search_fields = ('author', 'isi_komentar', 'comment_id', 'task__query', 'video__judul')
    ordering = ('-timestamp_komen', '-id')


@admin.register(DailyIssueAnalysis)
class DailyIssueAnalysisAdmin(admin.ModelAdmin):
    list_display = ('analysis_date', 'status', 'headline', 'source_videos', 'source_comments', 'model_name', 'generated_at', 'updated_at')
    list_filter = ('status', 'analysis_date', 'generated_at', 'updated_at')
    search_fields = ('headline', 'summary', 'model_name', 'error_message')
    ordering = ('-analysis_date',)
