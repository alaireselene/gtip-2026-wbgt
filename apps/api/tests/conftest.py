import os


def pytest_configure() -> None:
    os.environ.setdefault("SUPERVISOR_USERNAME", "test-supervisor")
    os.environ.setdefault("SUPERVISOR_PASSWORD", "test-only-password-not-for-deployment")
