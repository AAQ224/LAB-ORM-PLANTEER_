from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("plants", "0004_country_plant_countries")]

    operations = [
        migrations.AddField(
            model_name="country",
            name="code",
            field=models.CharField(blank=True, max_length=2, null=True, unique=True),
        ),
    ]
