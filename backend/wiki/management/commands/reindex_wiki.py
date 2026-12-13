"""모든 위키 문서를 검색 색인에 다시 넣는다.

fixture 적재(`loaddata demo`)는 재색인을 부르지 않고, 저장 직후 재색인이 실패해도 로그만 남는다.
시연 준비와 색인 복구 때 이 명령으로 PostgreSQL(SoT) 기준 색인을 다시 만든다.
"""

from django.core.management.base import BaseCommand, CommandError

from wiki.versions import reindex_all


class Command(BaseCommand):
    help = "모든 위키 문서를 reindex_wiki_page로 다시 색인한다 (시연 준비, 색인 복구)."

    def handle(self, *args, **options):
        try:
            summary = reindex_all()
        except NotImplementedError as exc:
            raise CommandError(
                "reindex_wiki_page가 아직 구현되지 않았습니다 (search_rag Mock·ES 병합 필요)."
            ) from exc
        failed = summary["failed"]
        self.stdout.write(f"재색인 {summary['reindexed']}건, 실패 {len(failed)}건")
        if failed:
            raise CommandError("재색인 실패: " + ", ".join(failed))
