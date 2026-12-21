import json

from django.conf import settings
from django.db import migrations


def seed_presets(apps, schema_editor):
    """새 설치는 migrate만 실행하므로 프리셋 3종을 여기서 넣는다. pk는 seeds/demo.json과 같다."""
    WikiSchema = apps.get_model("wiki", "WikiSchema")
    path = settings.BASE_DIR / "seeds" / "schemas.json"
    for preset in json.loads(path.read_text(encoding="utf-8")):
        WikiSchema.objects.get_or_create(
            pk=f"00000005-0000-4000-8000-{preset['order']:012d}",
            defaults={
                "name": preset["name"],
                "mode": "preset",
                "revision": 1,
                "rules_json": preset["rules_json"],
            },
        )


class Migration(migrations.Migration):
    dependencies = [("wiki", "0008_remove_wikirelation_and_llmcredential")]

    operations = [migrations.RunPython(seed_presets, migrations.RunPython.noop)]
