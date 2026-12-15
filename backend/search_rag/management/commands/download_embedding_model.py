"""로컬 Qwen3 임베딩 모델 파일을 내려받는다."""

from django.core.management.base import BaseCommand

from search_rag import local_embedding


class Command(BaseCommand):
    help = "로컬 임베딩 모델(ONNX INT8 + tokenizer)을 내려받는다."

    def handle(self, *args, **options):
        path = local_embedding.prepare()
        self.stdout.write(str(path))
