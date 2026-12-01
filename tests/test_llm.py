import pytest

from app.llm import parse_analysis
from app.schemas import Category, Priority


def test_parses_plain_json():
    a = parse_analysis('{"category": "Billing", "priority": "High", "summary": "Charged twice.", '
                       '"suggested_response": "Sorry, we will review the duplicate charge."}')
    assert a.category == Category.BILLING
    assert a.priority == Priority.HIGH


def test_parses_json_in_code_fence_with_lowercase_labels():
    text = ('Here you go:\n```json\n{"category": "feature request", "priority": "low", '
            '"summary": "Wants dark mode.", "suggested_response": "Thanks, we will pass this on."}\n```')
    a = parse_analysis(text)
    assert a.category == Category.FEATURE_REQUEST
    assert a.priority == Priority.LOW


def test_rejects_unknown_category():
    with pytest.raises(ValueError):
        parse_analysis('{"category": "Sales", "priority": "High", "summary": "Charged twice.", '
                       '"suggested_response": "We will review this."}')


def test_rejects_reply_without_json():
    with pytest.raises(ValueError):
        parse_analysis("I am sorry, I cannot help with that.")
