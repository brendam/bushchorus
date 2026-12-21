"""Tests for config.classifier_file_missing, the check run_all.py and step02 share."""
from __future__ import annotations

import config


def test_builtin_and_in_process_classifiers_need_no_file():
    assert config.classifier_file_missing({"classifier": None}) is False
    assert config.classifier_file_missing({"classifier": "perch"}) is False


def test_a_custom_head_is_checked_on_disk(tmp_path):
    head = tmp_path / "head.tflite"
    assert config.classifier_file_missing({"classifier": str(head)}) is True
    head.write_bytes(b"x")
    assert config.classifier_file_missing({"classifier": str(head)}) is False


def test_the_shipped_profiles_all_pass_except_a_missing_frog_head():
    for name, prof in config.PROFILES.items():
        missing = config.classifier_file_missing(prof)
        if name == "frogs":
            continue                      # depends on whether VicFrogNET is downloaded
        assert missing is False, name
