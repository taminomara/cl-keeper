from __future__ import annotations

import datetime
import re
import typing as _t

import mdformat.plugins
import mdformat_footnote  # type: ignore
import mdformat_gfm._mdformat_plugin  # type: ignore
import mdformat_gfm_alerts
import packaging.version
import semver
from markdown_it import MarkdownIt
from markdown_it.token import Token
from markdown_it.tree import SyntaxTreeNode
from mdformat.renderer import MDRenderer

from cl_keeper.config import Config, VersionFormat
from cl_keeper.context import Context, IssueCode
from cl_keeper.fix import format_section_heading_text, item_text_parts
from cl_keeper.model import (
    Changelog,
    ReleaseSection,
    Section,
    SubSection,
    SubSectionCategoryKind,
    SubSectionType,
    UnreleasedSection,
    Version,
)

_VERSION_RE = re.compile(
    r"""
        (?:
            (?:\d+!)?
            \d+\.\d+\.\d+
            (?:[-+._]?[0-9a-zA-Z-+.]*)?
        )
    """,
    re.VERBOSE | re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"""
        (?P<year>\d\d\d\d)
        -
        (?P<month>\d\d)
        -
        (?P<day>\d\d)
    """,
    re.VERBOSE,
)


def _make_release_date(
    year: int, month: int, day: int
) -> tuple[datetime.date | None, str | None]:
    if not 1 <= month <= 12:
        return None, f"month must be in 1..12 (got {month})"
    if not 1 <= day <= 31:
        return None, f"day must be in 1..31 (got {day})"
    try:
        return datetime.date(year, month, day), None
    except ValueError:
        return None, "invalid date"


def parse(ctx: Context) -> Changelog:
    """
    Parse a changelog.

    """

    parser = build_parser()
    parser_env = {"references": {}}

    tokens = parser.parse(ctx.src, parser_env)
    root = SyntaxTreeNode(tokens)

    sections = build_changelog(root, ctx)

    return Changelog(
        sections=sections,
        parser=parser,
        parser_env=parser_env,
    )


def build_parser() -> MarkdownIt:
    parser = MarkdownIt(renderer_cls=MDRenderer)  # pyright: ignore[reportArgumentType]
    parser.options["store_labels"] = True
    parser.options["parser_extension"] = []
    parser.options["mdformat"] = {}

    # Note: entrypoint discovery system doesn't work in standalone nuitka builds.
    # We load all plugins manually.
    plugins = [
        ("footnote", mdformat_footnote),
        ("gfm_alerts", mdformat_gfm_alerts),
        ("gfm", mdformat_gfm._mdformat_plugin),
    ]

    for name, plugin in plugins:
        mdformat.plugins.PARSER_EXTENSIONS.setdefault(name, plugin)  # type: ignore
        if plugin not in parser.options["parser_extension"]:
            parser.options["parser_extension"].append(plugin)
            plugin.update_mdit(parser)

    return parser


def build_changelog(root: SyntaxTreeNode, ctx: Context) -> list[Section]:
    """
    Build changelog sections from content.

    """

    sections: list[Section] = []
    for heading, content in split_into_sections(root.children, 2):
        section = create_section(heading, [], ctx)
        if not heading:
            section.subsections.append(SubSection(content=content))
        else:
            for subheading, content in split_into_sections(content, 3):
                subsection = SubSection(heading=subheading, content=content)
                if section.is_release() or section.is_unreleased():
                    detect_subsection_metadata(subsection, ctx)
                section.subsections.append(subsection)
        sections.append(section)
    return sections


def split_into_sections(nodes: _t.Iterable[SyntaxTreeNode], target_heading_level: int):
    """
    Group nodes into sections, splitting them at heading of the given level.

    """

    sections: list[tuple[SyntaxTreeNode | None, list[SyntaxTreeNode]]] = []

    current_heading: SyntaxTreeNode | None = None
    current_section: list[SyntaxTreeNode] = []

    for node in nodes:
        if node.type != "heading":
            current_section.append(node)
            continue
        level = int(node.tag[1:])
        if level > target_heading_level:
            current_section.append(node)
            continue
        else:
            if current_heading or current_section:
                sections.append((current_heading, current_section))
            if level == target_heading_level:
                current_heading = node
                current_section = []
            else:
                current_heading = None
                current_section = [node]
    if current_heading or current_section:
        sections.append((current_heading, current_section))
    return sections


def create_section(
    heading: SyntaxTreeNode | None, subsections: list[SubSection], ctx: Context
) -> Section:
    """
    Scan section heading and set its type, version, release date, and so on.

    """

    heading_text = _node_to_text(heading)

    if heading is None or heading.tag != "h2" or heading_text is None:
        return Section(
            heading=heading,
            subsections=subsections,
        )

    parts = _heading_parts(heading)
    # Offsets in `heading_text` are shifted by the stripped leading whitespace.
    raw_text = "".join(text for _, text in parts)
    lead = len(raw_text) - len(raw_text.lstrip())

    if unreleased_match := re.search(ctx.config.unreleased_pattern, heading_text):
        link_tokens = _find_link(
            parts, lead + unreleased_match.start(), lead + unreleased_match.end()
        )
        link, label = _link_target(link_tokens)
        heading_html = _leading_html(parts)
        heading_comments = _trailing_comments(parts)
        section = UnreleasedSection(
            heading=heading,
            subsections=subsections,
            version_link=link,
            version_label=label,
            heading_text=heading_text,
            heading_html=heading_html,
            heading_comments=heading_comments,
            can_rebuild_heading=_can_rebuild_heading(
                parts, heading_html + link_tokens + heading_comments
            ),
        )

        canonical_heading = format_section_heading_text(section, ctx)
        if heading_text != canonical_heading:
            ctx.issue(
                IssueCode.UNRELEASED_HEADING_FORMAT,
                "Heading for unreleased changes isn't properly formatted, should be `%s`",
                canonical_heading,
                pos=section.heading,
            )

        return section

    version_match = _VERSION_RE.search(heading_text)
    if not version_match:
        section = Section(
            heading=heading,
            subsections=subsections,
        )

        ctx.issue(
            IssueCode.GENERAL_FORMATTING_ERROR,
            "Changelog section doesn't contain a release version",
            pos=section.heading,
        )

        return section

    version = version_match.group(0)
    link_tokens = _find_link(
        parts, lead + version_match.start(), lead + version_match.end()
    )
    link, label = _link_target(link_tokens)

    parsed_version = parse_version(version, ctx.config)
    if parsed_version is None and ctx.config.version_format is not VersionFormat.NONE:
        ctx.issue(
            IssueCode.INVALID_VERSION,
            "Version `%s` doesn't follow %s specification",
            version,
            ctx.config.version_format.value,
            pos=heading,
        )
    canonized_version = canonize_version(parsed_version, ctx.config) or version

    date_match = _DATE_RE.search(heading_text)
    if date_match is None:
        release_date = None
        release_date_fmt = None
    else:
        release_date_fmt = date_match.group()
        year = int(date_match.group("year"))
        month = int(date_match.group("month"))
        day = int(date_match.group("day"))
        release_date, reason = _make_release_date(year, month, day)
        if reason is not None:
            ctx.issue(
                IssueCode.INVALID_RELEASE_DATE,
                "Incorrect release date `%s`: %s",
                release_date_fmt,
                reason,
                pos=heading,
            )

    found_unresolved_link = False
    if date_match is None:
        prefix = heading_text[: version_match.start()]
        suffix = heading_text[version_match.end() :]

        prefix = prefix.removesuffix(ctx.config.version_decorations[0])
        suffix = suffix.removeprefix(ctx.config.version_decorations[1])

        if check_broken_link(prefix, suffix):
            ctx.issue(
                IssueCode.RELEASE_HEADING_FORMAT,
                "Can't resolve version's link",
                pos=heading,
            )
            suffix = suffix.lstrip().removeprefix("]")
            found_unresolved_link = True
    elif version_match.end() <= date_match.start():
        prefix = heading_text[: version_match.start()]
        middle = heading_text[version_match.end() : date_match.start()]
        suffix = heading_text[date_match.end() :]

        prefix = prefix.removesuffix(ctx.config.version_decorations[0])
        middle = middle.removeprefix(ctx.config.version_decorations[1])
        suffix = suffix.removeprefix(ctx.config.release_date_decorations[1])

        if check_broken_link(prefix, middle):
            ctx.issue(
                IssueCode.RELEASE_HEADING_FORMAT,
                "Can't resolve version's link",
                pos=heading,
            )
            found_unresolved_link = True

        if middle.endswith(("(", "[", "<", "{")) and suffix.startswith(
            (")", "]", ">", "}")
        ):
            suffix = suffix[1:]
    else:
        prefix = heading_text[: date_match.start()]
        middle = heading_text[date_match.end() : version_match.start()]
        suffix = heading_text[version_match.end() :]

        middle = middle.removesuffix(ctx.config.version_decorations[0])
        suffix = suffix.removeprefix(ctx.config.version_decorations[1])

        if check_broken_link(middle, suffix):
            ctx.issue(
                IssueCode.RELEASE_HEADING_FORMAT,
                "Can't resolve version's link",
                pos=heading,
            )
            suffix = suffix.lstrip().removeprefix("]")
            found_unresolved_link = True

        if middle.endswith(("(", "[", "<", "{")) and suffix.startswith(
            (")", "]", ">", "}")
        ):
            suffix = suffix[1:]

    # `suffix` is always a tail of `heading_text`.
    comment_suffix = suffix.removeprefix(ctx.config.release_comment_decorations[0])
    comment_text = comment_suffix.removesuffix(
        ctx.config.release_comment_decorations[1]
    )
    release_comment = comment_text.strip()
    comment_start = (
        lead
        + len(heading_text)
        - len(comment_suffix)
        + len(comment_text)
        - len(comment_text.lstrip())
    )
    release_comment_tokens = (
        _slice_inline(parts, comment_start, comment_start + len(release_comment))
        if release_comment
        else None
    )

    heading_html = _leading_html(parts)
    comment_tokens = release_comment_tokens or []
    heading_comments = [
        token
        for token in _trailing_comments(parts)
        if not any(token is t for t in comment_tokens)
    ]
    can_rebuild_heading = _can_rebuild_heading(
        parts, heading_html + link_tokens + comment_tokens + heading_comments
    ) and (
        # Comment tokens are incomplete if formatting starts before the comment.
        "".join(map(_token_text, comment_tokens)) == release_comment
    )

    section = ReleaseSection(
        heading=heading,
        subsections=subsections,
        version=version,
        parsed_version=parsed_version,
        canonized_version=canonized_version,
        version_link=link,
        version_label=label,
        release_date=release_date,
        release_date_fmt=release_date_fmt,
        release_comment=release_comment,
        release_comment_tokens=release_comment_tokens,
        heading_text=heading_text,
        heading_html=heading_html,
        heading_comments=heading_comments,
        can_rebuild_heading=can_rebuild_heading,
    )

    if not ctx.config.add_release_date and section.release_date_fmt is not None:
        # Note: this is not a heading that's not properly formatted,
        # it just has release date when it shouldn't.
        # This case will be handled in check_dates.
        pass
    elif not found_unresolved_link:
        canonical_heading = format_section_heading_text(section, ctx)
        if canonical_heading != heading_text:
            ctx.issue(
                IssueCode.RELEASE_HEADING_FORMAT,
                "Heading for release `%s` isn't properly formatted, should be `%s`",
                section.version,
                canonical_heading,
                pos=section.heading,
            )

    return section


def check_broken_link(prefix: str, suffix: str):
    return prefix.rstrip().endswith("[") and suffix.lstrip().startswith("]")


def detect_subsection_metadata(subsection: SubSection, ctx: Context):
    """
    Scan subsection heading and set its type, category, and sort key.

    """

    heading = _node_to_text(subsection.heading)
    if subsection.heading is not None:
        subsection.heading_text = heading
        subsection.can_rebuild_heading = _can_rebuild_heading(
            _heading_parts(subsection.heading), []
        )

    if subsection.heading is None or subsection.heading.tag != "h3" or heading is None:
        subsection.type = SubSectionType.TRIVIA
        subsection.category_kind = SubSectionCategoryKind.UNKNOWN
        subsection.category = ""
        subsection.sort_key = None
        if subsection.heading is None and ctx.config.item_categories:
            # This is a trivia section at the start of a section --
            # search for items in it as well.
            detect_items_metadata(subsection.content, ctx)
        return

    for regex, category in ctx.config.change_categories_map.items():
        if category not in ctx.config.change_categories:
            # This category was removed from config, there's still a mapping for it
            # inherited from default values.
            continue
        if re.search(regex, heading):
            subsection.type = SubSectionType.CHANGES
            subsection.category_kind = SubSectionCategoryKind.KNOWN
            subsection.category = category
            subsection.sort_key = ctx.config.change_categories_sort_keys.get(category)

            canonical_heading = ctx.config.change_categories.get(category)
            if canonical_heading and canonical_heading != heading:
                ctx.issue(
                    IssueCode.CHANGE_CATEGORY_HEADING_FORMAT,
                    "Heading for change group isn't properly formatted, should be `%s`",
                    canonical_heading,
                    pos=subsection.heading,
                )

            if ctx.config.item_categories:
                detect_items_metadata(subsection.content, ctx)

            return

    # A group with h3-level heading is always a change category,
    # albeit not a recognized one.
    subsection.type = SubSectionType.CHANGES
    subsection.category_kind = SubSectionCategoryKind.UNKNOWN
    subsection.category = heading.casefold()
    subsection.sort_key = None

    ctx.issue(
        IssueCode.UNKNOWN_CHANGE_CATEGORY,
        "Unknown change group `%s`",
        heading,
        pos=subsection.heading,
    )


def detect_items_metadata(nodes: list[SyntaxTreeNode], ctx: Context):
    seen_changelist = False
    for node in nodes:
        is_changelist = False
        if node.type == "bullet_list":
            for child in node.children:
                detect_item_metadata(child, ctx)
                is_changelist = is_changelist or child.meta["cl_category"] is not None
            if is_changelist:
                if seen_changelist:
                    ctx.issue(
                        IssueCode.MULTIPLE_CHANGE_LISTS,
                        "Found multiple change lists in the same change category",
                        pos=node,
                    )
                seen_changelist = True
        node.meta["cl_is_changelist"] = is_changelist


def detect_item_metadata(node: SyntaxTreeNode, ctx: Context):
    text = "".join(part for _, part in item_text_parts(node)).strip()
    for regex, category in ctx.config.item_categories_map.items():
        if category not in ctx.config.item_categories:
            # This category was removed from config, there's still a mapping for it
            # inherited from default values.
            continue
        if re.search(regex, text):
            node.meta["cl_category"] = category
            node.meta["cl_sort_key"] = ctx.config.item_categories_sort_keys.get(
                category
            )
            node.meta["cl_text"] = text
            return
    node.meta["cl_category"] = None


def _node_to_text(heading: SyntaxTreeNode | None):
    if heading is None:
        return None
    return "".join(text for _, text in _heading_parts(heading)).strip()


_MARKUP_TOKENS = {
    "em_open",
    "em_close",
    "strong_open",
    "strong_close",
    "s_open",
    "s_close",
}


def _heading_parts(heading: SyntaxTreeNode) -> list[tuple[Token, str]]:
    return [
        (token, _token_text(token))
        for child in heading.children
        for token in (child.token.children if child.token else None) or []
    ]


def _token_text(token: Token) -> str:
    # Formatting markup is a part of heading text, so that formatted headings
    # are not considered canonical. Links and HTML are not.
    if token.type == "text":
        return token.content
    elif token.type == "code_inline":
        return token.markup + token.content + token.markup
    elif token.type in _MARKUP_TOKENS:
        return token.markup
    else:
        return ""


def _leading_html(parts: list[tuple[Token, str]]) -> list[Token]:
    html: list[Token] = []
    for token, text in parts:
        if token.type == "html_inline":
            html.append(token)
        elif token.type != "text" or text:
            break
    return html


def _trailing_comments(parts: list[tuple[Token, str]]) -> list[Token]:
    # Unlike other HTML, comments don't wrap anything, so they can be safely
    # put back at the end of a rebuilt heading.
    comments: list[Token] = []
    for token, text in reversed(parts):
        if token.type == "html_inline" and token.content.startswith("<!--"):
            comments.append(token)
        elif token.type != "text" or text.strip():
            break
    return comments[::-1]


def _can_rebuild_heading(parts: list[tuple[Token, str]], kept: list[Token]) -> bool:
    # Tokens without text don't affect whether a heading is canonical, and are lost
    # when it is rebuilt, unless they are explicitly kept.
    return all(
        text or token.type == "text" or any(token is t for t in kept)
        for token, text in parts
    )


def _find_link(parts: list[tuple[Token, str]], start: int, end: int) -> list[Token]:
    """
    Find opening and closing tokens of a link that contains text between `start`
    and `end`.

    """

    pos = 0
    opened: list[tuple[Token, int]] = []
    for token, text in parts:
        if token.type == "link_open":
            opened.append((token, pos))
        elif token.type == "link_close" and opened:
            link, link_start = opened.pop()
            if link_start <= start and end <= pos:
                return [link, token]
        pos += len(text)
    return []


def _link_target(link: list[Token]) -> tuple[str | None, str | None]:
    if not link:
        return None, None
    return str(link[0].attrs.get("href", "")) or None, link[0].meta.get("label")


def _slice_inline(parts: list[tuple[Token, str]], start: int, end: int) -> list[Token]:
    """
    Get inline tokens that make up text between `start` and `end`.

    """

    tokens: list[Token] = []
    pos = 0
    for token, text in parts:
        token_start, token_end = pos, pos + len(text)
        pos = token_end
        if not text:
            if (
                start < token_start < end
                or (token_start == start and token.nesting >= 0)
                or (token_start == end and token.nesting <= 0)
            ):
                tokens.append(token)
        elif token_end <= start or token_start >= end:
            continue
        elif token.type == "text":
            content = text[max(start - token_start, 0) : end - token_start]
            tokens.append(Token("text", "", 0, content=content))
        elif start <= token_start and token_end <= end:
            tokens.append(token)

    # Drop formatting that was opened or closed outside of the slice.
    keep = [True] * len(tokens)
    stack: list[int] = []
    for i, token in enumerate(tokens):
        if token.nesting == 1:
            stack.append(i)
        elif token.nesting == -1:
            if stack and tokens[stack[-1]].tag == token.tag:
                stack.pop()
            else:
                keep[i] = False
    for i in stack:
        keep[i] = False
    return [token for token, k in zip(tokens, keep) if k]


_STRICT_SEMVER_TEMPLATE = re.compile(
    r"""
        ^
        (?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)
        (?:-(?:alpha|beta|rc)(?:0|[1-9]\d*))?
        $
    """,
    re.VERBOSE,
)

_PYTHON_SEMVER_TEMPLATE = re.compile(
    r"""
        ^
        (?:(?:[1-9]\d*)!)?
        (?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)
        (?:
            -(?:
                (?:alpha|beta|rc)(?:0|[1-9]\d*)(?:\.post(?:0|[1-9]\d*))?
                | (?:post(?:0|[1-9]\d*))
            )
        )?
        $
    """,
    re.VERBOSE,
)

_STRICT_PYTHON_TEMPLATE = re.compile(
    r"""
        ^
        (?:(?:[1-9]\d*)!)?
        (?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)
        (?:(?:a|b|rc)(?:0|[1-9]\d*))?
        (?:\.post(?:0|[1-9]\d*))?
        $
    """,
    re.VERBOSE,
)


def parse_version(version: str | None, config: Config) -> Version | None:
    if version is None:
        return None
    try:
        match config.version_format:
            case VersionFormat.SEMVER:
                return _t.cast(Version, semver.Version.parse(version))
            case VersionFormat.SEMVER_STRICT:
                if not _STRICT_SEMVER_TEMPLATE.match(version):
                    return None
                return _t.cast(Version, semver.Version.parse(version))
            case VersionFormat.PYTHON:
                return _t.cast(Version, packaging.version.Version(version))
            case VersionFormat.PYTHON_STRICT:
                if not _STRICT_PYTHON_TEMPLATE.match(version):
                    return None
                return _t.cast(Version, packaging.version.Version(version))
            case VersionFormat.PYTHON_SEMVER:
                if not _PYTHON_SEMVER_TEMPLATE.match(version):
                    return None
                return _t.cast(Version, packaging.version.Version(version))
            case VersionFormat.NONE:
                return None
    except ValueError:
        return None


def canonize_version(version: Version | None, config: Config) -> str | None:
    if version is None:
        return None
    match config.version_format:
        case VersionFormat.SEMVER:
            assert isinstance(version, semver.Version)
            return str(version)
        case VersionFormat.SEMVER_STRICT:
            assert isinstance(version, semver.Version)
            return str(version)
        case VersionFormat.PYTHON:
            assert isinstance(version, packaging.version.Version)
            return str(version)
        case VersionFormat.PYTHON_STRICT:
            assert isinstance(version, packaging.version.Version)
            return str(version)
        case VersionFormat.PYTHON_SEMVER:
            assert isinstance(version, packaging.version.Version)

            parts = []

            # Epoch
            if version.epoch != 0:
                parts.append(f"{version.epoch}!")

            # Release segment
            assert len(version.release) <= 3
            parts.append(
                ".".join(
                    str(version.release[i] if len(version.release) >= i else 0)
                    for i in range(3)
                )
            )

            # Pre-release
            if version.pre is not None:
                match version.pre[0]:
                    case "a":
                        parts.append("-alpha")
                        parts.append(str(version.pre[1]))
                    case "b":
                        parts.append("-beta")
                        parts.append(str(version.pre[1]))
                    case "rc":
                        parts.append("-rc")
                        parts.append(str(version.pre[1]))
                    case _:
                        assert False

            # Post-release
            if version.post is not None:
                if version.pre is not None:
                    parts.append(".post")
                else:
                    parts.append("-post")
                parts.append(str(version.post))

            # Development release
            assert version.dev is None

            # Local version segment
            assert version.local is None

            return "".join(parts)
        case VersionFormat.NONE:
            return None
