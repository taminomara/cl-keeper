import datetime
import pathlib
import textwrap

import pytest

from cl_keeper.check import check
from cl_keeper.config import Config, LinkTemplates, Wrapping
from cl_keeper.context import Context
from cl_keeper.fix import fix
from cl_keeper.model import RepoVersion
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


NO_LINKS_CONFIG = Config(add_release_link=False)

LINK_TEMPLATES = LinkTemplates(
    "https://example.com/{prev_tag}..{tag}",
    "https://example.com/{prev_tag}..HEAD",
    "https://example.com/{tag}",
    {},
)


def _make_context(
    input: str, config: Config, link_templates: LinkTemplates | None = None
):
    return Context(
        pathlib.Path("__test__"),
        pathlib.Path("__test__"),
        input,
        config.process_config(),
        False,
        link_templates or LinkTemplates("", "", "", {}),
        False,
    )


def _fix(
    input: str,
    config: Config,
    link_templates: LinkTemplates | None = None,
    repo_versions: dict[str, RepoVersion] | None = None,
):
    ctx = _make_context(input, config, link_templates)
    changelog = parse(ctx)
    fix(changelog, ctx, repo_versions)
    result = render(changelog, ctx)

    ctx = _make_context(result, config, link_templates)
    check(parse(ctx), ctx, repo_versions)
    codes = [code.value for _, _, _, code, _, _ in ctx._messages]  # type: ignore

    return result, codes


def _dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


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


def _release(heading: str) -> str:
    return f"# Changelog\n\n## Unreleased\n\n{heading}\n\n### Added\n\n- x\n"


@pytest.mark.parametrize(
    ("input", "expected"),
    [
        pytest.param(
            "## 1.0.0 - 2025-01-01 - drops `py37` **support**",
            "## 1.0.0 - 2025-01-01 - drops `py37` **support**",
            id="formatting_in_comment",
        ),
        pytest.param(
            "## 1.0.0 - 2025-01-01 - see [blog post](https://example.com/post)",
            "## 1.0.0 - 2025-01-01 - see [blog post](https://example.com/post)",
            id="link_in_comment",
        ),
        pytest.param(
            '## <a name="1.0.0"></a>1.0.0 - 2025-01-01',
            '## <a name="1.0.0"></a>1.0.0 - 2025-01-01',
            id="html_anchor",
        ),
        pytest.param(
            "## 1.0.0 (2025-01-01) - drops `py37` **support**",
            "## 1.0.0 - 2025-01-01 - drops `py37` **support**",
            id="formatting_in_comment_kept_when_heading_is_fixed",
        ),
    ],
)
def test_fix_keeps_release_heading_content(input, expected):
    result, codes = _fix(_release(input), NO_LINKS_CONFIG)
    assert result == _release(expected)
    assert codes == []


def test_fix_keeps_link_in_comment_when_adding_version_link():
    input = _release("## 1.0.0 - 2025-01-01 - see [notes](https://example.com/notes)")
    result, codes = _fix(input, Config(), LINK_TEMPLATES)
    assert result == _dedent(
        """
        # Changelog

        ## [Unreleased]

        ## [1.0.0] - 2025-01-01 - see [notes](https://example.com/notes)

        ### Added

        - x

        [1.0.0]: https://example.com/v1.0.0
        [unreleased]: https://example.com/v1.0.0..HEAD
        """
    )
    assert codes == []


def test_fix_normalizes_changelog():
    input = _dedent(
        """
        ## 1.0.0

        ### Fixed

        - Bug.

        ### Added

        - Feature.

        ## 1.1.0 - 2025-02-01

        ### Added

        - Feature.

        ## 0.9.0 - 2024-12-01

        ### Added

        - Feature.

        ## Unreleased
        """
    )
    repo_versions = {
        "1.0.0": RepoVersion(
            version="1.0.0",
            parsed_version=None,
            canonized_version="1.0.0",
            author_date=datetime.date(2025, 1, 1),
            committer_date=datetime.date(2025, 1, 2),
        ),
    }
    result, codes = _fix(input, Config(), LINK_TEMPLATES, repo_versions)
    assert result == _dedent(
        """
        # Changelog

        ## [Unreleased]

        ## [1.1.0] - 2025-02-01

        ### Added

        - Feature.

        ## [1.0.0] - 2025-01-01

        ### Added

        - Feature.

        ### Fixed

        - Bug.

        ## [0.9.0] - 2024-12-01

        ### Added

        - Feature.

        [0.9.0]: https://example.com/v0.9.0
        [1.0.0]: https://example.com/v0.9.0..v1.0.0
        [1.1.0]: https://example.com/v1.0.0..v1.1.0
        [unreleased]: https://example.com/v1.1.0..HEAD
        """
    )
    assert "MissingTagForRelease" in codes


RICH_CHANGELOG = """
# Changelog

Intro with *emphasis*, **bold**, `code`, a [link](https://example.com) and a footnote[^1].

<!-- An HTML comment. -->

> [!NOTE]
> A GFM alert.

## Unreleased

- [added] Item with `code`, *emphasis* and [a link][ref]. Second line.\\
  Hard break.

  - Nested item.

- [fixed] Item with a table below.

  | A   | B   |
  | --- | --- |
  | 1   | 2   |

  ```python
  print("fenced code")
  ```

## 1.0.0 - 2025-01-01

- [added] See [#12].
- [fixed] Another list.

Text after the list.

[^1]: The footnote.

[#12]: https://example.com/12
[ref]: https://example.com/ref
"""


def test_fix_keeps_canonical_changelog_unchanged():
    config = Config(use_default_item_categories=True, add_release_link=False)
    result, codes = _fix(_dedent(RICH_CHANGELOG), config)
    assert result == _dedent(RICH_CHANGELOG)
    assert codes == []


def test_fix_merges_change_lists():
    input = _dedent(
        """
        # Changelog

        ## Unreleased

        - [fixed] Bug.

        Text between lists.

        - [added] Feature.
        """
    )
    result, codes = _fix(input, DEFAULT_ITEM_CATEGORIES_CONFIG)
    assert result == _dedent(
        """
        # Changelog

        ## Unreleased

        - [added] Feature.
        - [fixed] Bug.

        Text between lists.
        """
    )
    assert codes == []


@pytest.mark.parametrize(
    ("wrapping", "expected"),
    [
        pytest.param(
            40,
            "- Some long text that should be wrapped\n  at forty characters.",
            id="int",
        ),
        pytest.param(
            Wrapping.NO,
            "- Some long text that should be wrapped at forty characters.",
            id="no",
        ),
        pytest.param(
            Wrapping.KEEP,
            "- Some long text that should be\n  wrapped at forty characters.",
            id="keep",
        ),
    ],
)
def test_fix_wrapping(wrapping, expected):
    input = (
        "# Changelog\n\n## Unreleased\n\n"
        "- Some long text that should be\n  wrapped at forty characters.\n"
    )
    result, _ = _fix(input, Config(format_wrapping=wrapping))
    assert result == f"# Changelog\n\n## Unreleased\n\n{expected}\n"
