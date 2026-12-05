"""URL routes of the plugin's API."""

from django.urls import path

from . import views

urlpatterns = [
    path('status/', views.StatusView.as_view(), name='status'),
    path('uploads/', views.UploadView.as_view(), name='upload'),
    path('jobs/', views.JobListView.as_view(), name='job-list'),
    path('jobs/<int:pk>/', views.JobDetailView.as_view(), name='job-detail'),
    path('proposals/', views.ProposalListView.as_view(), name='proposal-list'),
    path(
        'proposals/<int:pk>/approve/', views.ProposalApproveView.as_view(), name='proposal-approve'
    ),
    path('proposals/<int:pk>/reject/', views.ProposalRejectView.as_view(), name='proposal-reject'),
    path('usage/', views.UsageView.as_view(), name='usage'),
    path('chat/', views.ChatListView.as_view(), name='chat-list'),
    path('chat/<int:pk>/', views.ChatDetailView.as_view(), name='chat-detail'),
]
