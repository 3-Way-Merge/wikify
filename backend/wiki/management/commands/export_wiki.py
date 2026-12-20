import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from django.core.management.base import BaseCommand

from wiki.export import export_wiki


class Command(BaseCommand):
    help = "현재 승인 위키와 검증된 인용을 Markdown 또는 Vault로 저장한다."

    def add_arguments(self, parser):
        parser.add_argument("output", type=Path)
        parser.add_argument("--page-id", type=UUID)

    def handle(self, *args, **options):
        target = options["output"]
        with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            try:
                export_wiki(temp, options["page_id"])
                temp.close()
                os.replace(temp.name, target)
            finally:
                temp.close()
                Path(temp.name).unlink(missing_ok=True)
