from ggskills.catalog.licenses import effective_license, is_open

APACHE_HEADER = (
    b"                                 Apache License\n                           Version 2.0, January 2004\n"
)


def test_effective_license_prefers_skill_file():
    assert effective_license({"LICENSE.txt": APACHE_HEADER}, None) == "Apache-2.0"


def test_unrecognised_skill_license_excludes():
    assert effective_license({"LICENSE.txt": b"Proprietary. All rights reserved."}, "MIT") is None


def test_repo_license_used_when_no_skill_file():
    assert effective_license({}, "MIT") == "MIT"


def test_is_open():
    assert is_open("MIT") and is_open("CC0-1.0")
    assert not is_open(None)
    assert not is_open("NOASSERTION")
    assert not is_open("GPL-3.0-only")
