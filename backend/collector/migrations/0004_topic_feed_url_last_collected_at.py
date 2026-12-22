from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("collector", "0003_source_document_archived_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="topic",
            name="feed_url",
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="topic",
            name="last_collected_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
