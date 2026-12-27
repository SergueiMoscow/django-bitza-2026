# your_app/admin.py

from django.contrib import admin
from .models import MeterReading, Room, ElectricityTariff, ElectricityFreeLimit

@admin.register(MeterReading)
class MeterReadingAdmin(admin.ModelAdmin):
    list_display = ('room', 'date', 'kwt_count', 'user', 'created_at', 'updated_at')
    list_filter = ('date', 'room')
    search_fields = ('room__name', 'user__username')
    ordering = ('-date',)
    date_hierarchy = 'date'
    fields = ('room', 'date', 'kwt_count', 'user')
    readonly_fields = ('created_at', 'updated_at')
    list_per_page = 20

# @admin.register(Room)
# class RoomAdmin(admin.ModelAdmin):
#     list_display = ('name', 'location')  # Замените на актуальные поля вашей модели
#     search_fields = ('name',)
#     ordering = ('name',)


@admin.register(ElectricityTariff)
class ElectricityTariffAdmin(admin.ModelAdmin):
    list_display = ('date_begin', 'price')
    ordering = ('-date_begin',)


@admin.register(ElectricityFreeLimit)
class ElectricityFreeLimitAdmin(admin.ModelAdmin):
    list_display = ('date_begin', 'limit_with_washing_machine', 'limit_without_washing_machine')
    ordering = ('-date_begin',)