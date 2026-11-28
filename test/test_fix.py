import pathlib

import pytest

from cl_keeper.check import check
from cl_keeper.config import Config, LinkTemplates
from cl_keeper.context import Context
from cl_keeper.fix import fix
from cl_keeper.parse import parse
from cl_keeper.render import render

EMOJI_ITEM_CATEGORIES_CONFIG = Config(
    use_default_item_categories=True,
    add_release_date=False,
    add_release_link=False,
    item_categories={
        "breaking": "💥 ",
        "security": "🔒 ",
        "added": "✨ ",
        "changed": "🔧 ",
        "deprecated": "⚠️ ",
        "removed": "🗑️ ",
        "performance": "⚡ ",
        "fixed": "🐛 ",
    },
)

DEFAULT_ITEM_CATEGORIES_CONFIG = Config(
    use_default_item_categories=True,
    add_release_date=False,
    add_release_link=False,
)


def _make_context(input: str, config: Config):
    return Context(
        pathlib.Path("__test__"),
        pathlib.Path("__test__"),
        input,
        config.process_config(),
        False,
        LinkTemplates("", "", "", {}),
        False,
    )


def _fix(input: str, config: Config):
    ctx = _make_context(input, config)
    changelog = parse(ctx)
    fix(changelog, ctx, None)
    result = render(changelog, ctx)

    ctx = _make_context(result, config)
    check(parse(ctx), ctx, None)
    codes = [code.value for _, _, _, code, _, _ in ctx._messages]  # type: ignore

    return result, codes


def _changelog(config: Config, item: str):
    # A list is checked only if it has at least one item with a known category.
    anchor = (
        "💥 Anchor." if config is EMOJI_ITEM_CATEGORIES_CONFIG else "[breaking] Anchor."
    )
    return f"# Changelog\n\n## Unreleased\n\n- {anchor}\n- {item}\n"


@pytest.mark.parametrize(
    ("config", "input", "expected", "expected_codes"),
    [
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "✨ `foo` function.",
            "✨ `foo` function.",
            [],
            id="emoji_code_span_then_word",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "✨ `foo`: description.",
            "✨ `foo`: description.",
            [],
            id="emoji_code_span_then_punctuation",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "✨ `foo`",
            "✨ `foo`",
            [],
            id="emoji_code_span_only",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "🐛 `foo`, `bar` fixed.",
            "🐛 `foo`, `bar` fixed.",
            [],
            id="emoji_multiple_code_spans",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "✨ (experimental) `foo`.",
            "✨ (experimental) `foo`.",
            [],
            id="emoji_then_parenthesis",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "(fix) `bar` is fixed.",
            "🐛 `bar` is fixed.",
            [],
            id="braced_prefix_then_code_span",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "[added]`bar` thing.",
            "✨ `bar` thing.",
            [],
            id="braced_prefix_glued_to_code_span",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "`bar` (added) thing.",
            "`bar` (added) thing.",
            ["UnknownItemCategory"],
            id="code_span_before_braced_category",
        ),
        pytest.param(
            EMOJI_ITEM_CATEGORIES_CONFIG,
            "`fix` thing.",
            "`fix` thing.",
            ["UnknownItemCategory"],
            id="category_word_inside_code_span",
        ),
        pytest.param(
            DEFAULT_ITEM_CATEGORIES_CONFIG,
            "Fixed `foo` crash.",
            "Fixed `foo` crash.",
            ["ChangeListItemFormat"],
            id="word_category_then_code_span",
        ),
        pytest.param(
            DEFAULT_ITEM_CATEGORIES_CONFIG,
            "Fixture `foo` added.",
            "Fixture `foo` added.",
            ["UnknownItemCategory"],
            id="word_category_is_part_of_another_word",
        ),
    ],
)
def test_fix_item_categories(config, input, expected, expected_codes):
    result, codes = _fix(_changelog(config, input), config)
    assert result == _changelog(config, expected)
    assert codes == expected_codes
