from io import BytesIO

import requests
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image
from resvg_py import svg_to_bytes

from apps.plants.management.iso_countries import iso_countries
from apps.plants.models import Country


FLAG_URL = "https://raw.githubusercontent.com/lipis/flag-icons/main/flags/4x3/{code}.svg"


def download_flag(session, code):
    response = session.get(FLAG_URL.format(code=code.lower()), timeout=(5, 20))
    response.raise_for_status()
    png = svg_to_bytes(svg_string=response.text, width=160, height=120)
    with Image.open(BytesIO(png)) as image:
        if image.format != "PNG":
            raise ValueError("Expected a PNG flag")
        image.verify()
    return ContentFile(png)


class Command(BaseCommand):
    help = "Seed ISO 3166-1 alpha-2 countries and cache their PNG flags in Django storage."

    def handle(self, *args, **options):
        created = downloaded = 0
        failures = []
        with requests.Session() as session:
            for code, name in sorted(iso_countries().items()):
                try:
                    new, fetched = self.seed_country(session, code, name)
                except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
                    failures.append(code)
                    self.stderr.write(f"{code}: {exc}")
                else:
                    created += new
                    downloaded += fetched

        self.stdout.write(f"Created: {created}. Flags downloaded: {downloaded}.")
        if failures:
            raise CommandError(f"Countries to retry: {', '.join(failures)}")

    @transaction.atomic
    def seed_country(self, session, code, name):
        country = Country.objects.select_for_update().filter(code=code).first()
        created = False
        updated_fields = []
        if country is None:
            country, created = Country.objects.select_for_update().get_or_create(
                name=name, defaults={"code": code}
            )
            if country.code and country.code != code:
                raise ValueError(f"The name {name!r} is already assigned to {country.code}")
            if not country.code:
                country.code = code
                updated_fields.append("code")

        field = Country._meta.get_field("flag")
        storage = field.storage
        downloaded = False
        if not country.flag or not storage.exists(country.flag.name):
            path = field.generate_filename(country, f"{code.lower()}.png")
            if not storage.exists(path):
                path = storage.save(path, download_flag(session, code), max_length=field.max_length)
                downloaded = True
            country.flag.name = path
            updated_fields.append("flag")
        if updated_fields:
            country.save(update_fields=updated_fields)
        return created, downloaded
