from django.urls import path
from . import views
from . import gemini_view

urlpatterns = [
    path('', views.dashboard, name='dashboard'), # Halaman Dashboard Baru
    path('youtube/', views.index, name='index'), # Halaman Youtube Engine
    path('start_scrape/', views.start_scrape, name='start_scrape'),
    path('status/', views.status_api, name='status_api'),
    path('view_data/<int:task_id>/', views.view_data_api, name='view_data_api'),
    path('delete_task/<int:task_id>/', views.delete_task, name='delete_task'),
    path('export_excel/<int:task_id>/', views.export_excel, name='export_excel'),
    path('run_sentiment/<int:task_id>/', views.run_sentiment, name='run_sentiment'),
    path('issue_analysis/', gemini_view.issue_analysis_api, name='issue_analysis_api'),
    path('run_issue_analysis/', gemini_view.run_issue_analysis, name='run_issue_analysis'),
    path('stop_issue_analysis/', gemini_view.stop_issue_analysis, name='stop_issue_analysis'),
    path('export_issue_report_pdf/', gemini_view.export_issue_report_pdf, name='export_issue_report_pdf'),
    path('update_sentiment/', views.update_sentiment, name='update_sentiment'),
    path('youtube_detail/<int:task_id>/', views.youtube_detail, name='youtube_detail'),
    path('delete_comment/<int:comment_id>/', views.delete_comment, name='delete_comment'),
]
