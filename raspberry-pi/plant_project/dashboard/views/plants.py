# ==========================================
# 育成植物管理ビュー
# ==========================================

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.db import transaction
from django.views.decorators.http import require_POST

from dashboard.models import Device, Plant
from dashboard.forms import PlantForm


# ==========================================
# 1. 一覧
# ==========================================

# 通常
@login_required
def plant_list(request):

    plants = Plant.objects.filter(is_archived=False)
    archived_count = Plant.objects.filter(is_archived=True).count()

    return render(
        request,
        "plants/plant_list.html",
        {
            "plants": plants,
            "is_archived_list": False,
            "archived_count": archived_count,
        },
    )

# アーカイブ済みのみ
@login_required
def plant_archived_list(request):

    plants = Plant.objects.filter(is_archived=True)

    return render(
        request,
        "plants/plant_list.html",
        {
            "plants": plants,
            "is_archived_list": True,
        },
    )


# ==========================================
# 2. 詳細
# ==========================================
@login_required
def plant_detail(request, plant_id):

    plant = get_object_or_404(
        Plant,
        pk=plant_id,
    )

    context = {
        "plant": plant,
    }

    return render(
        request,
        "plants/plant_detail.html",
        context,
    )


# ==========================================
# 3. 作成
# ==========================================
@login_required
def plant_create(request):

    if request.method == "POST":

        form = PlantForm(request.POST)

        if form.is_valid():
            form.save()
            return redirect("plant_list")

    else:
        form = PlantForm()

    context = {
        "title": "育成植物登録",
        "button": "登録",
        "form": form,
    }

    return render(
        request,
        "plants/plant_form.html",
        context,
    )


# ==========================================
# 4. 編集
# ==========================================
@login_required
def plant_edit(request, plant_id):

    plant = get_object_or_404(
        Plant,
        pk=plant_id,
    )

    if request.method == "POST":

        form = PlantForm(
            request.POST,
            instance=plant,
        )

        if form.is_valid():
            form.save()
            return redirect("plant_list")

    else:

        form = PlantForm(
            instance=plant,
        )

    context = {
        "title": "育成植物編集",
        "button": "更新",
        "form": form,
    }

    return render(
        request,
        "plants/plant_form.html",
        context,
    )


# ==========================================
# 5. アーカイブ化処理
# ==========================================
@login_required
@require_POST
@transaction.atomic
def plant_archive(request, plant_id):

    plant = get_object_or_404(
        Plant,
        pk=plant_id,
        is_archived=False,
    )

    Device.objects.filter(plant=plant).update(plant=None)
    plant.is_archived = True
    plant.save(update_fields=["is_archived"])

    return redirect("plant_list")


# ==========================================
# 6. 復元処理
# ==========================================
@login_required
@require_POST
def plant_restore(request, plant_id):

    plant = get_object_or_404(
        Plant,
        pk=plant_id,
        is_archived=True,
    )
    plant.is_archived = False
    plant.save(update_fields=["is_archived"])

    return redirect("plant_archived_list")