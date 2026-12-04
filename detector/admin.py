from django.contrib import admin
from .models import Analysis


@admin.register(Analysis)
class AnalysisAdmin(admin.ModelAdmin):
    list_display = ('username', 'score', 'user', 'followers', 'following', 'posts', 'photo_points', 'created_at')
    list_filter = ('created_at',)
    readonly_fields = ('created_at', 'updated_at', 'photo_hash', 'photo_findings', 'photo_points')
    search_fields = ('username', 'user__username')

