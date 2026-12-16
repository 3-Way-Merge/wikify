#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys
import threading


def _exit_with_desktop_shell() -> None:
    """데스크톱 셸이 비정상 종료로 죽어도 고아 sidecar로 남지 않게 끝낸다."""
    if sys.platform == "win32":
        # Windows에서 stdin을 막힌 채로 읽으면 다른 스레드의 DLL 로드(numpy 첫 import 등)가 멈춘다
        import ctypes

        kernel32 = ctypes.windll.kernel32
        shell = kernel32.OpenProcess(0x00100000, False, os.getppid())  # SYNCHRONIZE

        def wait() -> None:
            kernel32.WaitForSingleObject(shell, -1)  # INFINITE

    else:

        def wait() -> None:
            sys.stdin.buffer.read()  # 셸이 죽으면 stdin 파이프가 닫힌다

    threading.Thread(target=lambda: (wait(), os._exit(0)), daemon=True).start()


def main() -> None:
    """Run administrative tasks."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    if os.environ.get("WIKIFY_LOCAL_TOKEN") and "runserver" in sys.argv:
        _exit_with_desktop_shell()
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
