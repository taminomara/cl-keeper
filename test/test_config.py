import pytest
import yuio.parse

from cl_keeper.config import Config, VersionFormat


@pytest.mark.parametrize(
    ("config", "key"),
    [
        pytest.param(
            Config(release_link_template_vars={"tag": "x"}),
            "release_link_template_vars",
            id="reserved_template_var",
        ),
        pytest.param(
            Config(change_categories_map={"(?i)foo": "foo"}),
            "change_categories_map",
            id="unknown_change_category",
        ),
        pytest.param(
            Config(item_categories_map={"(?i)foo": "foo"}),
            "item_categories_map",
            id="unknown_item_category",
        ),
        pytest.param(
            Config(bump_patch_categories={"foo"}),
            "bump_patch_categories",
            id="unknown_bump_category",
        ),
        pytest.param(
            Config(ignore_missing_releases_before="not a version"),
            "ignore_missing_releases_before",
            id="invalid_ignore_before",
        ),
        pytest.param(
            Config(
                version_format=VersionFormat.NONE,
                ignore_missing_releases_before="1.0.0",
            ),
            "ignore_missing_releases_before",
            id="ignore_before_without_version_format",
        ),
    ],
)
def test_process_config_errors(config, key):
    with pytest.raises(yuio.parse.ParsingError, match=key):
        config.process_config()
