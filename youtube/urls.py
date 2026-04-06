from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard, name='dashboard'), # Halaman Dashboard Baru
    path('youtube/', views.index, name='index'), # Halaman Youtube Engine
    path('start_scrape/', views.start_scrape, name='start_scrape'),
    path('status/', views.status_api, name='status_api'),
    path('view_data/<int:task_id>/', views.view_data_api, name='view_data_api'),
    path('delete_task/<int:task_id>/', views.delete_task, name='delete_task'),
    path('export_excel/<int:task_id>/', views.export_excel, name='export_excel'),
    path('run_sentiment/<int:task_id>/', views.run_sentiment, name='run_sentiment'),
    path('update_sentiment/', views.update_sentiment, name='update_sentiment'),
    path('youtube_detail/<int:task_id>/', views.youtube_detail, name='youtube_detail'),
    path('delete_comment/<int:comment_id>/', views.delete_comment, name='delete_comment'),
]
