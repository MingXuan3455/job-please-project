from django.urls import path

from job_please import views

urlpatterns = [
    path("api/resume/preview", views.resume_preview),
    path("api/resume", views.resume_clear),
    path("api/searches", views.search_create),
    path("api/searches/latest", views.latest_search),
    path("api/searches/<uuid:search_id>/rankings", views.ranking_create),
    path("api/runs/<uuid:run_id>", views.run_detail),
]
