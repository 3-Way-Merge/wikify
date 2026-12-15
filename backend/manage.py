#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys
import threading


def main() -> None:
    """Run administrative tasks."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    if os.environ.get("WIKIFY_LOCAL_TOKEN") and "runserver" in sys.argv:
        # 데스크톱 셸이 비정상 종료로 죽어도 stdin 파이프는 닫힌다. 고아 sidecar로 남지 않게 끝낸다
        threading.Thread(target=lambda: (sys.stdin.buffer.read(), os._exit(0)), daemon=True).start()
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
