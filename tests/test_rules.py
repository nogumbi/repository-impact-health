import pytest

from conftest import make_record
from repo_health.models import Severity
from repo_health.rules import RuleSet, RulesEngine, RulesError, summarise
from repo_health.rules.checks import CHECKS, CheckResult, check


@pytest.fixture
def engine(config_dir):
    return RulesEngine(RuleSet.from_file(config_dir / "metadata_rules.toml"))


def failed(health):
    return {o.rule_id for o in health.failures}


def test_default_rules_cover_the_mandatory_fields_from_the_procedures_page(engine):
    mandatory = {r.id for r in engine.rules.rules if r.severity == Severity.MANDATORY}
    assert mandatory == {
        "title", "creator", "date_issued", "subject", "language_code",
        "publisher", "description", "contact_name", "contact_email",
    }


def test_complete_record_scores_100(engine):
    health = engine.evaluate(make_record())
    assert health.score == 100.0
    assert failed(health) == set()


def test_missing_licence_language_description_and_files_are_flagged(engine):
    record = make_record(
        fields={"dc.rights.license": None, "dc.language.iso": None, "dc.description": ["Short."]},
        downloadable_files=0,
    )
    health = engine.evaluate(record)
    assert failed(health) == {"licence", "language_code", "description", "downloadable"}
    messages = {o.rule_id: o.message for o in health.failures}
    assert "Too short" in messages["description"]
    assert messages["downloadable"] == "No downloadable file and no external link"


def test_score_is_weighted_by_severity(engine):
    # 9 mandatory rules (weight 2) and 4 recommended (weight 1): total 22.
    only_recommended_missing = make_record(fields={"dc.rights.license": None})
    only_mandatory_missing = make_record(fields={"dc.subject": None})
    assert engine.evaluate(only_recommended_missing).score == pytest.approx(100 * 21 / 22, abs=0.1)
    assert engine.evaluate(only_mandatory_missing).score == pytest.approx(100 * 20 / 22, abs=0.1)


def test_invalid_values_fail_pattern_rules(engine):
    record = make_record(fields={"dc.language.iso": ["isiZulu"], "dc.date.issued": ["March 2014"]})
    assert {"language_code", "date_issued"} <= failed(engine.evaluate(record))


def test_external_link_counts_as_downloadable(engine):
    record = make_record(downloadable_files=0, fields={"local.url": ["https://example.org/tool"]})
    assert "downloadable" not in failed(engine.evaluate(record))


def test_rules_can_be_changed_without_code():
    rules = RuleSet.from_dict(
        {
            "scoring": {"mandatory_weight": 1},
            "rules": [
                {"id": "version", "label": "Version", "check": "present", "fields": ["dc.version"]},
            ],
        }
    )
    engine = RulesEngine(rules)
    assert engine.evaluate(make_record()).score == 0.0
    assert engine.evaluate(make_record(fields={"dc.version": ["1.0"]})).score == 100.0


@pytest.mark.parametrize(
    "rules, message",
    [
        ([{"id": "x", "check": "spellcheck", "fields": []}], "unknown check 'spellcheck'"),
        ([{"id": "x", "check": "present", "fields": []}] * 2, "Duplicate rule id 'x'"),
        ([{"id": "x", "check": "present", "severity": "nice", "fields": []}], "unknown severity"),
        ([], "no rules"),
    ],
)
def test_invalid_rule_files_give_clear_errors(rules, message):
    with pytest.raises(RulesError, match=message):
        RuleSet.from_dict({"rules": rules})


def test_new_check_types_plug_in_without_changing_the_engine():
    @check("test_has_islrn_prefix_553")
    def has_prefix(record, params):
        return CheckResult(record.islrn.startswith("553"))

    try:
        rules = RuleSet.from_dict(
            {"rules": [{"id": "islrn553", "check": "test_has_islrn_prefix_553"}]}
        )
        assert RulesEngine(rules).evaluate(make_record()).score == 100.0
    finally:
        del CHECKS["test_has_islrn_prefix_553"]


def test_summary_counts_the_most_common_gaps(engine):
    records = [
        make_record("h/1"),
        make_record("h/2", fields={"dc.subject": None}),
        make_record("h/3", fields={"dc.subject": None, "dc.rights.license": None}),
    ]
    summary = summarise(engine.evaluate_all(records), engine.rules)
    assert summary.records == 3
    assert summary.mandatory_complete == 1
    assert [(f.rule_id, f.count) for f in summary.failures] == [("subject", 2), ("licence", 1)]
    assert summary.failures[0].percent == pytest.approx(66.7)
    assert sum(summary.score_bands.values()) == 3
