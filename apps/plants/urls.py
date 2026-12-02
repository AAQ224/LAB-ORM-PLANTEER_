from django.urls import path
from . import views


urlpatterns = [
    path("", views.plant_list, name="plant_list"),

    path("countries/<int:pk>/", views.country_plants, name="country_plants"),

    path("search/", views.plant_search, name="plant_search"),

    path("add/", views.plant_create, name="plant_create"),

    path("<int:pk>/", views.plant_detail, name="plant_detail"),

    path("<int:pk>/edit/", views.plant_update, name="plant_update"),

    path("<int:pk>/delete/", views.plant_delete, name="plant_delete"),

    path("<int:pk>/comments/add/", views.add_comment, name="add_comment"),
]