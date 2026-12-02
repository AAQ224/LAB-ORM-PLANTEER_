import json
from hashlib import sha256
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.plants.management.backup import backup_database
from apps.plants.management.iso_countries import iso_countries
from apps.plants.models import Country, Plant


DATASET = Path(__file__).resolve().parents[2] / "data" / "plant_native_countries.json"


def load_dataset(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise CommandError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, list):
        raise CommandError("The dataset must be a JSON list.")

    entries = {}
    iso_codes = iso_countries()
    for row in data:
        if not isinstance(row, dict):
            raise CommandError("Every dataset entry must be an object.")
        pk = row.get("plant_id")
        if type(pk) is not int or pk <= 0 or pk in entries:
            raise CommandError(f"Invalid or duplicate plant ID: {pk!r}")
        codes = row.get("native_country_codes")
        sources = row.get("source_urls")
        confidence = row.get("confidence")
        if (
            not isinstance(row.get("plant_name"), str)
            or not isinstance(row.get("description"), str)
            or confidence not in ("high", "approximate", "low", "unmatched")
            or not isinstance(codes, list)
            or any(not isinstance(code, str) or code not in iso_codes for code in codes)
            or len(set(codes)) != len(codes)
            or not isinstance(sources, list)
            or any(not isinstance(url, str) or not url.startswith("https://") for url in sources)
        ):
            raise CommandError(f"Invalid dataset entry for plant {pk}.")
        if confidence in ("high", "approximate") and (
            not codes or not sources or not isinstance(row.get("scientific_name"), str)
            or not row["scientific_name"].strip()
        ):
            raise CommandError(f"Assignable plant {pk} requires a scientific name, countries and sources.")
        basis = row.get("assignment_basis")
        if confidence == "approximate" and (not isinstance(basis, str) or not basis.strip()):
            raise CommandError(f"Approximate plant {pk} requires an assignment basis.")
        entries[pk] = row
    return entries


def build_plan(entries):
    countries = dict(Country.objects.exclude(code=None).values_list("code", "pk"))
    plants = Plant.objects.order_by("pk").prefetch_related("countries")
    rows = []
    for plant in plants:
        entry = entries.get(plant.pk)
        confidence = entry["confidence"] if entry else "unmatched"
        reason = entry.get("review_reason", "") if entry else "Plant absent from dataset."
        if entry and (entry["plant_name"], entry["description"]) != (plant.name, plant.about):
            confidence = "unmatched"
            reason = "Plant name or description changed since research."
        codes = entry["native_country_codes"] if confidence in ("high", "approximate") else []
        current = [
            {"id": country.pk, "code": country.code, "name": country.name}
            for country in sorted(plant.countries.all(), key=lambda item: item.pk)
        ]
        current_codes = {country["code"] for country in current}
        rows.append({
            "plant_id": plant.pk,
            "plant_name": plant.name,
            "scientific_name": entry.get("scientific_name") if entry else None,
            "source_urls": entry["source_urls"] if entry else [],
            "identification_urls": entry.get("identification_urls", []) if entry else [],
            "coverage_note": entry.get("coverage_note", "") if entry else "",
            "confidence": confidence,
            **({"assignment_basis": entry["assignment_basis"]} if confidence == "approximate" else {}),
            "review_reason": reason,
            "current_countries": current,
            "add": sorted(set(codes) - current_codes),
        })
    missing = sorted({code for row in rows for code in row["add"] if code not in countries})
    return countries, {
        "total_plants": len(rows),
        "verified_plants": sum(row["confidence"] == "high" for row in rows),
        "verified_plants_with_coverage_notes": sum(
            row["confidence"] == "high" and bool(row["coverage_note"]) for row in rows
        ),
        "uncertain_plants": sum(row["confidence"] == "low" for row in rows),
        "approximate_plants": sum(row["confidence"] == "approximate" for row in rows),
        "unmatched_plants": sum(row["confidence"] == "unmatched" for row in rows),
        "proposed_relationships": sum(len(row["add"]) for row in rows),
        "missing_country_codes": missing,
        "dataset_ids_absent_from_database": sorted(entries.keys() - {row["plant_id"] for row in rows}),
        "plants": rows,
    }


class Command(BaseCommand):
    help = "Preview or apply documented country-of-origin additions to existing plants."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", type=Path, default=DATASET)
        parser.add_argument("--report", type=Path, help="Write the JSON report to a new file.")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="Preview changes (the default).")
        mode.add_argument("--apply", metavar="PREVIEW_SHA256", help="Apply a reviewed preview.")

    def handle(self, *args, **options):
        entries = load_dataset(options["dataset"])
        apply_digest = options["apply"]
        report_path = options["report"]
        if report_path and report_path.exists():
            raise CommandError(f"Report already exists: {report_path}")

        with transaction.atomic():
            countries, report = build_plan(entries)
            digest = sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
            report.update(preview_sha256=digest, assigned_relationships=0)
            if apply_digest is not None:
                if apply_digest != digest:
                    raise CommandError("The preview changed. Generate and review a new dry-run report.")
                if report["missing_country_codes"]:
                    raise CommandError("Run seed_countries to install the missing country codes.")
                if report["proposed_relationships"]:
                    self.stdout.write(f"Backup: {backup_database()}")
                    for row in report["plants"]:
                        if row["add"]:
                            plant = Plant(pk=row["plant_id"])
                            plant.countries.add(*(countries[code] for code in row["add"]))
                    report["assigned_relationships"] = report["proposed_relationships"]

        output = json.dumps(report, indent=2, ensure_ascii=False)
        if report_path:
            try:
                with report_path.open("x", encoding="utf-8") as file:
                    file.write(output + "\n")
            except OSError as exc:
                raise CommandError(f"Cannot save report: {exc}") from exc
            self.stdout.write(str(report_path))
        else:
            self.stdout.write(output)
