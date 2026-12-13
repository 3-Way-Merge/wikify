"""실제 LLM 출력을 검증한 뒤 `seeds/llm_recordings/`에 녹화한다 (Mock 모드 시연용).

녹화는 DB를 바꾸지 않는다. 출처 검증을 통과한 출력만 저장하며, Mock 모드는 모든 인용문을
입력 청크에서 찾을 수 있을 때 이 녹화를 재생한다(`wiki/compiler/mock.py`).
"""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from collector.models import SourceChunk, SourceVersion
from wiki import credentials, llm
from wiki.compiler import mock, prompt
from wiki.compiler.output import LlmCompileResult, LlmDreamingResult
from wiki.compiler.service import check_pages, load_sources
from wiki.errors import LlmKeyInvalid
from wiki.models import WikiPage, WikiSchema
from wiki.services import _check_dreaming, new_page_schema
from wiki.versions import current_version


class Command(BaseCommand):
    help = "실제 LLM 출력을 검증해 녹화한다 (USE_MOCK_LLM=false, LLM 키 필요, 유료 호출 1회)."

    def add_arguments(self, parser):
        parser.add_argument("kind", choices=["compile", "dreaming"])
        parser.add_argument("--name", required=True, help="파일 이름 뒷부분 (예: initial)")
        parser.add_argument("--documents", nargs="*", default=[], help="compile: 원문 문서 ID")
        parser.add_argument("--schema", help="compile: 스키마 ID")
        parser.add_argument("--source-version", help="dreaming: 원문 버전 ID")
        parser.add_argument("--candidates", nargs="*", default=[], help="dreaming: 후보 slug")

    def handle(self, *args, kind, name, **options):
        # 등록 키(BYOK)가 있으면 그 키로, 없으면 LLM_API_KEY로 호출한다(wiki.credentials)
        try:
            config = credentials.chat_config()
            # 구독 CLI는 키가 없다(로그인은 CLI가 가진다)
            ready = not settings.USE_MOCK_LLM and (
                config.api_key or config.provider in credentials.CLI_PROVIDERS
            )
        except LlmKeyInvalid:
            ready = False
        if not ready:
            raise CommandError(
                "USE_MOCK_LLM=false와 LLM 키(등록 키 또는 LLM_API_KEY)가 있어야 녹화할 수 있습니다."
            )
        pages = list(WikiPage.objects.order_by("title", "id"))
        if kind == "compile":
            sources = load_sources(options["documents"])
            input_chunks = [c for _, chunks in sources for c in chunks]
            chunk_texts = {str(c.id): c.body_text for c in input_chunks}
            rules = WikiSchema.objects.get(pk=options["schema"]).rules_json
            output = llm.invoke_structured(
                prompt.build_messages(rules, sources, pages, {}), LlmCompileResult
            )
            failed = check_pages(output, chunk_texts, {})
            errors = [f"{slug}: {e}" for slug, _, errs, _ in failed for e in errs]
        else:
            version = SourceVersion.objects.select_related("document").get(
                pk=options["source_version"]
            )
            chunks = list(SourceChunk.objects.filter(source_version=version).order_by("ordinal"))
            input_chunks = chunks
            chunk_texts = {str(c.id): c.body_text for c in chunks}
            candidates = [
                (page, current_version(page))
                for page in WikiPage.objects.filter(slug__in=options["candidates"])
            ]
            rules = new_page_schema().rules_json
            messages = prompt.build_dreaming_messages(
                rules, version.document, chunks, candidates, pages
            )
            output = llm.invoke_structured(messages, LlmDreamingResult)
            errors, _ = _check_dreaming(output, candidates, chunk_texts)
        if errors:
            raise CommandError("검증을 통과하지 못해 녹화하지 않았습니다: " + " / ".join(errors))
        mock.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        path = mock.RECORDINGS_DIR / f"{kind}-{name}.json"
        exclude = {"invalid_pages"} if kind == "compile" else None
        data = output.model_dump(mode="json", exclude=exclude)
        data["input_quote"] = mock.input_quote(input_chunks)  # 인용 없는 녹화도 재생되게
        data["rules_hash"] = mock.rules_hash(rules)  # 다른 프리셋으로 돌리면 재생하지 않게
        if kind == "dreaming":
            data["target_texts"] = mock.target_texts(output, candidates)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.stdout.write(f"녹화 저장: {path.name}")
