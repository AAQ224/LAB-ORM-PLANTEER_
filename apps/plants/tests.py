import json
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, CommandError
from django.core.files.storage import storages
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import Comment, Country, Plant, PlantImage


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class CountryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="gardener")
        self.plant = Plant.objects.create(
            name="Example plant", about="Original description", used_for="Gardens",
            image="plants/covers/keep.png", category=Plant.Category.FLOWER, created_by=self.user,
        )
        self.country = Country.objects.create(name="Mexico", code="MX", flag="countries/flags/mx.png")

    def test_seed_converts_and_reuses_cached_flags(self):
        legacy = Country.objects.create(name="Canada")
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"><rect width="4" height="3" fill="red"/></svg>'
        with (
            patch("apps.plants.management.commands.seed_countries.iso_countries", return_value={"CA": "Canada"}),
            patch("apps.plants.management.commands.seed_countries.requests.Session.get") as get,
        ):
            get.return_value.text = svg
            call_command("seed_countries", stdout=StringIO())
            call_command("seed_countries", stdout=StringIO())
            get.assert_called_once()

        legacy.refresh_from_db()
        self.assertEqual(legacy.code, "CA")
        self.assertEqual(legacy.flag.name, "countries/flags/ca.png")
        with storages["default"].open(legacy.flag.name) as flag:
            with Image.open(flag) as image:
                self.assertEqual((image.format, image.size), ("PNG", (160, 120)))
        self.assertEqual(Country.objects.count(), 2)

    def test_failed_flag_download_can_be_retried(self):
        with (
            patch("apps.plants.management.commands.seed_countries.iso_countries", return_value={"CA": "Canada"}),
            patch("apps.plants.management.commands.seed_countries.requests.Session.get", side_effect=requests.ConnectionError("offline")),
        ):
            with self.assertRaisesMessage(CommandError, "Countries to retry: CA"):
                call_command("seed_countries", stdout=StringIO(), stderr=StringIO())
        self.assertFalse(Country.objects.filter(code="CA").exists())

    def test_preview_and_apply_keep_existing_relationships_and_plant_data(self):
        existing = Country.objects.create(name="Manual country")
        self.plant.countries.add(existing)
        image = PlantImage.objects.create(plant=self.plant, image="plants/gallery/keep.png")
        comment = Comment.objects.create(plant=self.plant, user=self.user, content="Keep this")
        path = self.make_dataset()
        preview = self.run_assignment(path, dry_run=True)
        self.assertEqual(preview["verified_plants"], 1)
        self.assertEqual(preview["proposed_relationships"], 1)
        self.assertEqual(preview["assigned_relationships"], 0)
        self.assertEqual(preview["plants"][0]["current_countries"][0]["id"], existing.pk)
        self.assertQuerySetEqual(self.plant.countries.all(), [existing])
        with patch("apps.plants.management.commands.assign_plant_countries.backup_database", return_value="backup.sqlite3") as backup:
            applied = self.run_assignment(path, apply=preview["preview_sha256"])
            backup.assert_called_once()
        self.assertEqual(applied["assigned_relationships"], 1)
        self.assertEqual(self.run_assignment(path)["proposed_relationships"], 0)
        self.assertCountEqual(self.plant.countries.all(), [existing, self.country])
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.image.name, "plants/covers/keep.png")
        self.assertEqual(self.plant.created_by, self.user)
        self.assertEqual(self.plant.category, Plant.Category.FLOWER)
        self.assertQuerySetEqual(self.plant.images.all(), [image])
        self.assertQuerySetEqual(self.plant.comments.all(), [comment])

    def test_uncertain_missing_and_stale_entries(self):
        other = Plant.objects.create(name="Another", about="Another description")
        preview = self.run_assignment(self.make_dataset(confidence="low"))
        self.assertEqual(preview["uncertain_plants"], 1)
        self.assertEqual(preview["unmatched_plants"], 1)
        self.assertEqual(preview["proposed_relationships"], 0)
        path = self.make_dataset(native_country_codes=["BR"])
        preview = self.run_assignment(path)
        self.assertEqual(preview["missing_country_codes"], ["BR"])
        with self.assertRaisesMessage(CommandError, "seed_countries"):
            self.run_assignment(path, apply=preview["preview_sha256"])
        Plant.objects.filter(pk=other.pk).update(name="Changed")
        with self.assertRaisesMessage(CommandError, "preview changed"):
            self.run_assignment(path, apply=preview["preview_sha256"])
        self.assertEqual(self.run_assignment(self.make_dataset(plant_name="Former name"))["unmatched_plants"], 2)

    def test_country_selection_filter_flag_and_link(self):
        self.client.force_login(self.user)
        create_url = reverse("plant_create")
        edit_url = reverse("plant_update", args=[self.plant.pk])
        for url in (create_url, edit_url):
            self.assertContains(self.client.get(url), self.country.name)

        content = BytesIO()
        Image.new("RGB", (2, 2)).save(content, format="PNG")
        form = {
            "name": "Created through form", "about": "About", "used_for": "Uses",
            "category": Plant.Category.FLOWER, "countries": [self.country.pk],
            "images-TOTAL_FORMS": 0, "images-INITIAL_FORMS": 0,
        }
        response = self.client.post(create_url, {
            **form, "image": SimpleUploadedFile("cover.png", content.getvalue(), "image/png"),
        })
        self.assertEqual(response.status_code, 302)
        created = Plant.objects.get(name=form["name"])
        self.assertQuerySetEqual(created.countries.all(), [self.country])
        response = self.client.post(edit_url, {**form, "name": self.plant.name})
        self.assertEqual(response.status_code, 302)
        self.assertQuerySetEqual(self.plant.countries.all(), [self.country])
        unlinked = Plant.objects.create(name="Unlinked")
        unused_country = Country.objects.create(name="Canada", code="CA")
        country_url = reverse("country_plants", args=[self.country.pk])
        detail = self.client.get(reverse("plant_detail", args=[self.plant.pk]))
        self.assertContains(detail, self.country.flag.url)
        self.assertContains(detail, f'href="{country_url}"')
        self.assertTemplateUsed(detail, "components/plant_card.html")
        for response in (
            self.client.get(country_url),
            self.client.get(reverse("plant_list"), {"country": self.country.pk}),
        ):
            self.assertCountEqual(response.context["plants"], [self.plant, created])
            self.assertEqual(list(response.context["countries"]), [self.country])
            self.assertNotContains(response, unused_country.name)
            self.assertNotContains(response, unlinked.name)
            self.assertTemplateUsed(response, "components/plant_card.html")

    def test_documented_approximation_can_be_applied(self):
        path = self.make_dataset(confidence="approximate")
        with self.assertRaisesMessage(CommandError, "requires an assignment basis"):
            self.run_assignment(path, dry_run=True)
        path = self.make_dataset(confidence="approximate", assignment_basis="Representative taxon")
        preview = self.run_assignment(path, dry_run=True)
        self.assertEqual(preview["approximate_plants"], 1)
        self.assertEqual(preview["verified_plants"], 0)
        self.assertEqual(preview["plants"][0]["add"], ["MX"])
        with patch("apps.plants.management.commands.assign_plant_countries.backup_database"):
            self.run_assignment(path, apply=preview["preview_sha256"])
        self.assertQuerySetEqual(self.plant.countries.all(), [self.country])

    def make_dataset(self, **overrides):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "dataset.json"
        path.write_text(json.dumps([{
            "plant_id": self.plant.pk, "plant_name": self.plant.name,
            "description": self.plant.about, "scientific_name": "Example species",
            "native_country_codes": ["MX"], "source_urls": ["https://example.org/taxon"],
            "confidence": "high", **overrides,
        }]), encoding="utf-8")
        return path

    def run_assignment(self, path, **options):
        output = StringIO()
        call_command("assign_plant_countries", dataset=path, stdout=output, **options)
        return json.loads(output.getvalue()[output.getvalue().index("{"):])
