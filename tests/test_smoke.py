import inbox_triage


def test_package_imports() -> None:
    assert inbox_triage.__name__ == "inbox_triage"
    assert inbox_triage.__doc__
