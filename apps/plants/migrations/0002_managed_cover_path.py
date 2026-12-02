import csv
import hashlib
import random
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import migrations, models
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont


# Keep the original renderer available for byte-for-byte recognition of legacy seed covers.
PALETTES = {
    "TREE": ((231, 241, 229), (55, 111, 70)),
    "FRUIT": ((253, 238, 222), (208, 112, 58)),
    "VEGETABLE": ((234, 243, 221), (91, 145, 64)),
    "FLOWER": ((251, 234, 240), (196, 91, 132)),
    "HERB": ((229, 243, 233), (51, 131, 91)),
    "SUCCULENT": ((224, 241, 238), (64, 139, 135)),
}


def generate_plant_image(name, category):
    seed = int(
        hashlib.sha256(name.encode("utf-8")).hexdigest()[:12],
        16,
    )
    rng = random.Random(seed)

    width, height = 900, 650
    background, accent = PALETTES[category]

    image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)

    # Soft decorative background shapes
    for _ in range(18):
        x = rng.randint(-100, width)
        y = rng.randint(-100, height)
        radius = rng.randint(30, 125)

        color = tuple(
            min(255, channel + rng.randint(0, 18))
            for channel in background
        )

        draw.ellipse(
            (x, y, x + radius, y + radius),
            fill=color,
        )

    # Ground
    draw.ellipse(
        (220, 555, 680, 605),
        fill=(195, 209, 190),
    )

    # Pot
    draw.polygon(
        [(320, 440), (580, 440), (545, 575), (355, 575)],
        fill=(191, 132, 95),
    )
    draw.rounded_rectangle(
        (307, 425, 593, 452),
        radius=12,
        fill=(159, 99, 71),
    )

    # Stems
    for index in range(7):
        x_end = 450 + (index - 3) * rng.randint(32, 55)
        y_end = rng.randint(150, 320)

        draw.line(
            (450, 432, x_end, y_end),
            fill=(69, 111, 65),
            width=8,
        )

        # Leaves / petals
        for side in (-1, 1):
            cx = x_end + side * rng.randint(15, 65)
            cy = y_end + rng.randint(-25, 35)

            leaf_width = rng.randint(45, 85)
            leaf_height = rng.randint(75, 130)

            color = tuple(
                max(0, min(255, c + rng.randint(-18, 22)))
                for c in accent
            )

            draw.ellipse(
                (
                    cx - leaf_width // 2,
                    cy - leaf_height // 2,
                    cx + leaf_width // 2,
                    cy + leaf_height // 2,
                ),
                fill=color,
            )

    # Plant title
    try:
        font = ImageFont.truetype("arial.ttf", 38)
        small_font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
        small_font = ImageFont.load_default()

    draw.text(
        (35, 35),
        name,
        fill=(35, 55, 39),
        font=font,
    )

    draw.text(
        (36, 85),
        category.title(),
        fill=accent,
        font=small_font,
    )

    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=88)

    return ContentFile(buffer.getvalue())


def identify_managed_covers(apps, schema_editor):
    plant_model = apps.get_model("plants", "Plant")
    plants = plant_model.objects.using(schema_editor.connection.alias)
    credits_path = Path(settings.BASE_DIR) / "photo_review" / "credits.csv"
    credited_covers = set()
    if credits_path.is_file():
        with credits_path.open(encoding="utf-8-sig", newline="") as handle:
            credited_covers = {
                (row["plant_id"], row["image_file"])
                for row in csv.DictReader(handle)
                if row.get("role") == "cover" and row.get("source")
            }

    for plant in plants.exclude(image="").iterator():
        path = plant.image.name
        verified = (str(plant.pk), path) in credited_covers
        seed_path = f"plants/covers/seed-{slugify(plant.name)}.jpg"
        if not verified and path == seed_path and plant.category in PALETTES:
            expected = generate_plant_image(plant.name, plant.category).read()
            try:
                with plant.image.open("rb") as image:
                    verified = image.read(len(expected) + 1) == expected
            except OSError:
                pass
        if verified:
            plants.filter(pk=plant.pk, image=path).update(managed_cover_path=path)


class Migration(migrations.Migration):
    dependencies = [("plants", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="plant",
            name="managed_cover_path",
            field=models.CharField(blank=True, editable=False, max_length=100),
        ),
        migrations.RunPython(identify_managed_covers, migrations.RunPython.noop),
    ]
