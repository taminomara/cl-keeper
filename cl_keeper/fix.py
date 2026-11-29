from __future__ import annotations

import re

from markdown_it.common.utils import normalizeReference
from markdown_it.token import Token
from markdown_it.tree import SyntaxTreeNode

from cl_keeper.context import Context
from cl_keeper.model import (
    Changelog,
    ReleaseSection,
    RepoVersion,
    Section,
    SubSection,
    SubSectionCategoryKind,
    SubSectionType,
    UnreleasedSection,
)
from cl_keeper.sort import sorted_items, sorted_sections, sorted_subsections


def fix(
    changelog: Changelog, ctx: Context, repo_versions: dict[str, RepoVersion] | None
):
    changelog.sections = sorted_sections(changelog.sections)

    if (
        not changelog.sections
        or not changelog.sections[0].is_trivia()
        or not changelog.sections[0].subsections
        or not changelog.sections[0].subsections[0].content
        or changelog.sections[0].subsections[0].content[0].tag != "h1"
    ):
        changelog.sections.insert(
            0,
            Section(
                heading=None,
                subsections=[
                    SubSection(
                        type=SubSectionType.TRIVIA,
                        content=[format_heading("Changelog")],
                    )
                ],
            ),
        )

    prev_tag: str | None = None
    for section in reversed(changelog.sections):
        if not isinstance(section, (ReleaseSection, UnreleasedSection)):
            continue

        if (
            ctx.config.add_release_date
            and (release := section.as_release())
            and not release.release_date
            and repo_versions is not None
            and (data := repo_versions.get(release.canonized_version))
        ):
            release.release_date = data.author_date

        prev_tag, _ = update_section_heading(
            changelog, section, prev_tag, repo_versions, ctx
        )

        section.subsections = sorted_subsections(section.subsections)
        for subsection in reversed(section.subsections):
            if (
                subsection.category_kind is SubSectionCategoryKind.KNOWN
                and (heading := ctx.config.change_categories[subsection.category])
                and subsection.can_rebuild_heading
                and subsection.heading_text != heading
            ):
                subsection.heading = format_heading(heading, 3)
            if ctx.config.item_categories:
                merge_changelists_in_subsection(subsection.content)
                for changelist in subsection.content:
                    if not changelist.meta.get("cl_is_changelist"):
                        continue
                    changelist.children = sorted_items(changelist.children)
                fix_headings_in_changelists(subsection.content, ctx)


def update_section_heading(
    changelog: Changelog,
    section: ReleaseSection | UnreleasedSection,
    prev_tag: str | None,
    repo_versions: dict[str, RepoVersion] | None,
    ctx: Context,
) -> tuple[str | None, bool]:
    """
    Update release link and heading of a section.

    Returns a tag that the next section should be compared to, and whether
    the heading is up to date.

    """

    old_link, old_label = section.version_link, section.version_label
    if ctx.config.add_release_link:
        section.version_link, prev_tag = make_link_for_section(
            section, prev_tag, repo_versions, ctx
        )
        section.version_label = format_section_label(section, ctx)
        if section.version_label and section.version_link:
            reference = {"title": "", "href": section.version_link, "map": None}
            changelog.parser_env["references"][section.version_label] = reference
            if old_label == normalizeReference(section.version_label):
                # Updates the link even if heading is not rebuilt.
                changelog.parser_env["references"][old_label] = reference

    if section.heading is not None:
        if _is_heading_up_to_date(section, old_link, old_label, ctx):
            return prev_tag, True
        if not section.can_rebuild_heading:
            return prev_tag, False
    section.heading = format_section_heading(section, ctx)
    return prev_tag, True


def _is_heading_up_to_date(
    section: ReleaseSection | UnreleasedSection,
    old_link: str | None,
    old_label: str | None,
    ctx: Context,
) -> bool:
    if section.heading_text != format_section_heading_text(section, ctx):
        return False
    if ctx.config.add_release_link and section.version_link:
        # Reference links are updated through their definitions, but inline links
        # are a part of the heading, and are converted to reference links.
        label = section.version_label
        return label is not None and old_label == normalizeReference(label)
    return old_link is None


def merge_changelists_in_subsection(content: list[SyntaxTreeNode]):
    first_list = None
    for changelist in content:
        if not changelist.meta.get("cl_is_changelist"):
            continue
        if first_list is not None:
            first_list.children += changelist.children
            changelist.children.clear()
        else:
            first_list = changelist
    if first_list:
        content = [
            changelist
            for changelist in content
            if (not changelist.meta.get("cl_is_changelist") or changelist is first_list)
        ]


def fix_headings_in_changelists(content: list[SyntaxTreeNode], ctx: Context):
    for changelist in content:
        if not changelist.meta.get("cl_is_changelist"):
            continue
        for item in changelist.children:
            fix_item_heading(item, ctx)


def fix_item_heading(item: SyntaxTreeNode, ctx: Context):
    category = item.meta.get("cl_category")
    if not category:
        return
    text: str = item.meta["cl_text"]
    prefix = ctx.config.item_categories.get(category)
    if not prefix:
        return
    if text.startswith(prefix):
        return  # Already formatted
    # Try searching for prefix that detected the category
    for regex, target_category in ctx.config.item_categories_map.items():
        if target_category != category:
            continue
        match = re.search(regex, text)
        if not match:
            continue
        before_prefix = text[: match.start()]
        if before_prefix and not before_prefix.isspace():
            # Can't fix this: not a prefix.
            return
        actual_prefix = match.group().strip()
        if not (
            actual_prefix.startswith(("(", "{", "["))
            and actual_prefix.endswith((")", "}", "]"))
        ):
            # Can't fix this: prefix is not parenthesized,
            # can be a word in a sentence.
            return
        break
    else:
        # Can't fix this: didn't find a parenthesized prefix.
        return

    # Now we need to remove all text up until end of match, and replace it with prefix.
    to_clear: list[Token] = []
    end_index = match.end()
    for node, node_text in item_text_parts(item):
        if node.type != "text" or not node.token:
            # Can't fix this: prefix overlaps with a code span or a line break.
            return
        if len(node_text) < end_index:
            to_clear.append(node.token)
            end_index -= len(node_text)
        else:
            break
    else:
        return
    for token in to_clear:
        token.content = ""
    node.token.content = prefix + node_text[end_index:]


def item_text_parts(item: SyntaxTreeNode) -> list[tuple[SyntaxTreeNode, str]]:
    """
    Inline nodes that make up text of a list item, and their text.

    """

    parts: list[tuple[SyntaxTreeNode, str]] = []
    for node in item.walk(include_self=False):
        if node.type == "text":
            parts.append((node, node.content))
        elif node.type == "code_inline":
            parts.append((node, node.markup + node.content + node.markup))
        elif node.type in ("softbreak", "hardbreak"):
            parts.append((node, " "))
    return parts


def format_heading(text: str, level: int = 1):
    return SyntaxTreeNode(
        [
            Token("heading_open", f"h{level}", 1, block=True, markup="#" * level),
            Token(
                "inline",
                "",
                0,
                children=[Token("text", "", 0, content=text)],
            ),
            Token("heading_close", f"h{level}", -1, block=True),
        ],
        create_root=False,
    )


def format_section_heading_text(section: Section, ctx: Context) -> str:
    version_pre, version_post = ctx.config.version_decorations
    release_date_pre, release_date_post = ctx.config.release_date_decorations
    release_comment_pre, release_comment_post = ctx.config.release_comment_decorations

    heading = ""

    if section.is_unreleased():
        heading += ctx.config.unreleased_decorations[0]
        heading += ctx.config.unreleased_name
        heading += ctx.config.unreleased_decorations[1]
    elif release := section.as_release():
        heading += ctx.config.release_decorations[0]
        heading += f"{version_pre}{release.version}{version_post}"
        if ctx.config.add_release_date:
            if release.release_date:
                release_date = release.release_date.isoformat()
            else:
                release_date = release.release_date_fmt
            if release_date is not None:
                heading += f"{release_date_pre}{release_date}{release_date_post}"
        if release.release_comment:
            heading += (
                f"{release_comment_pre}{release.release_comment}{release_comment_post}"
            )
        heading += ctx.config.release_decorations[1]

    return heading


def format_section_heading(section: Section, ctx: Context) -> SyntaxTreeNode:
    version_pre, version_post = ctx.config.version_decorations
    release_date_pre, release_date_post = ctx.config.release_date_decorations
    release_comment_pre, release_comment_post = ctx.config.release_comment_decorations

    inline: list[Token] = list(section.heading_html)

    if unreleased := section.as_unreleased():
        if ctx.config.unreleased_decorations[0]:
            inline.append(
                Token("text", "", 0, content=ctx.config.unreleased_decorations[0])
            )
        if unreleased.version_link and ctx.config.add_release_link:
            inline.append(
                Token(
                    "link_open",
                    "a",
                    1,
                    attrs={"href": unreleased.version_link},
                    meta={"label": unreleased.version_label},
                )
            )
        inline.append(Token("text", "", 0, content=ctx.config.unreleased_name))
        if unreleased.version_link and ctx.config.add_release_link:
            inline.append(Token("link_close", "a", -1))
        if ctx.config.unreleased_decorations[1]:
            inline.append(
                Token("text", "", 0, content=ctx.config.unreleased_decorations[1])
            )
    elif release := section.as_release():
        if ctx.config.release_decorations[0]:
            inline.append(
                Token("text", "", 0, content=ctx.config.release_decorations[0])
            )

        if release.version_link and ctx.config.add_release_link:
            inline.append(
                Token(
                    "link_open",
                    "a",
                    1,
                    attrs={"href": release.version_link},
                    meta={"label": release.version_label},
                )
            )
        inline.append(
            Token(
                "text", "", 0, content=f"{version_pre}{release.version}{version_post}"
            )
        )
        if release.version_link and ctx.config.add_release_link:
            inline.append(Token("link_close", "a", -1))

        if ctx.config.add_release_date:
            if release.release_date:
                release_date = release.release_date.isoformat()
            else:
                release_date = release.release_date_fmt
            if release_date is not None:
                inline.append(
                    Token(
                        "text",
                        "",
                        0,
                        content=f"{release_date_pre}{release_date}{release_date_post}",
                    )
                )
        if release.release_comment:
            inline.append(Token("text", "", 0, content=release_comment_pre))
            if release.release_comment_tokens is not None:
                inline.extend(release.release_comment_tokens)
            else:
                inline.append(Token("text", "", 0, content=release.release_comment))
            inline.append(Token("text", "", 0, content=release_comment_post))

        if ctx.config.release_decorations[1]:
            inline.append(
                Token("text", "", 0, content=ctx.config.release_decorations[1])
            )

    for comment in section.heading_comments:
        inline.append(Token("text", "", 0, content=" "))
        inline.append(comment)

    return SyntaxTreeNode(
        [
            Token("heading_open", "h2", 1, block=True, markup="##"),
            Token("inline", "", 0, children=inline),
            Token("heading_close", "h2", -1, block=True),
        ],
        create_root=False,
    )


def format_section_label(section: Section, ctx: Context):
    if section.is_unreleased():
        return ctx.config.unreleased_name
    elif release := section.as_release():
        pre, post = ctx.config.version_decorations
        return f"{pre}{release.version}{post}"
    else:
        return None


def make_link_for_section(
    section: Section,
    prev_tag: str | None,
    repo_versions: dict[str, RepoVersion] | None,
    ctx: Context,
):
    if section.is_unreleased():
        if prev_tag is not None:
            return (
                ctx.link_templates.template_last.format(
                    **ctx.link_templates.vars,
                    prev_tag=prev_tag,
                ),
                prev_tag,
            )
        else:
            return None, None
    elif release := section.as_release():
        if repo_versions is not None and (
            data := repo_versions.get(release.canonized_version)
        ):
            tag = f"{ctx.config.tag_prefix}{data.version}"
        else:
            tag = f"{ctx.config.tag_prefix}{release.version}"
        if prev_tag:
            return (
                ctx.link_templates.template.format(
                    **ctx.link_templates.vars,
                    tag=tag,
                    prev_tag=prev_tag,
                ),
                tag,
            )
        else:
            return (
                ctx.link_templates.template_first.format(
                    **ctx.link_templates.vars, tag=tag
                ),
                tag,
            )
    else:
        return None, None
