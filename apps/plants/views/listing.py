from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render, get_object_or_404

from ..models import Plant, Country


def plant_list(request, country_pk=None):
    plants = Plant.objects.select_related(
        "created_by"
    ).order_by("-created_at", "-id")

    country = (
        get_object_or_404(Country, pk=country_pk)
        if country_pk is not None
        else None
    )

    selected_country = (
        str(country.pk)
        if country
        else request.GET.get("country", "")
    )

    if selected_country:
        if selected_country.isdecimal():
            plants = plants.filter(
                countries__pk=selected_country
            ).distinct()
        else:
            plants = plants.none()

    category = request.GET.get("category", "")
    edible = request.GET.get("edible", "")

    if category:
        plants = plants.filter(category=category)

    if edible in ("yes", "no"):
        plants = plants.filter(
            is_edible=(edible == "yes")
        )

    paginator = Paginator(plants, 12)

    page_number = request.GET.get("page")

    page_obj = paginator.get_page(page_number)

    return render(request, "plants/all.html", {
        "plants": page_obj,
        "page_obj": page_obj,
        "categories": Plant.Category.choices,
        "countries": Country.objects.filter(plants__isnull=False).distinct(),
        "selected_country": selected_country,
        "country": country,
        "selected_category": category,
        "selected_edible": edible,
    })


def country_plants(request, pk):
    return plant_list(request, country_pk=pk)


def plant_search(request):
    query = request.GET.get("q", "").strip()

    plants = Plant.objects.none()

    if query:
        plants = Plant.objects.filter(
            Q(name__icontains=query)
            | Q(about__icontains=query)
            | Q(used_for__icontains=query)
        ).order_by("-created_at", "-id")

    paginator = Paginator(plants, 12)

    page_number = request.GET.get("page")

    page_obj = paginator.get_page(page_number)

    return render(request, "plants/search.html", {
        "plants": page_obj,
        "page_obj": page_obj,
        "query": query,
    })
