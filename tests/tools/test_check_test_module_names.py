from tools.check_test_module_names import duplicate_modules, module_name


def test_module_name_stops_at_first_directory_without_init() -> None:
    files = {"tests/sentry/a/__init__.py", "tests/sentry/a/b/__init__.py"}
    assert module_name("tests/sentry/a/b/test_x.py", files) == "a.b.test_x"
    assert module_name("tests/sentry/c/test_x.py", files) == "test_x"


def test_same_basename_in_directories_without_init_collides() -> None:
    paths = [
        "tests/sentry/scm/unit/test_errors.py",
        "tests/sentry/search/events/builder/test_errors.py",
        "tests/sentry/snuba/__init__.py",
        "tests/sentry/snuba/test_errors.py",
    ]
    assert duplicate_modules(paths) == {
        "test_errors": [
            "tests/sentry/scm/unit/test_errors.py",
            "tests/sentry/search/events/builder/test_errors.py",
        ]
    }


def test_packages_and_non_test_files_do_not_collide() -> None:
    paths = [
        "tests/sentry/a/__init__.py",
        "tests/sentry/a/test_errors.py",
        "tests/sentry/b/__init__.py",
        "tests/sentry/b/test_errors.py",
        "tests/sentry/c/helpers.py",
        "tests/sentry/d/helpers.py",
    ]
    assert duplicate_modules(paths) == {}
