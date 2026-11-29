# Change log

## [Unreleased]

## [1.1.0] - 2026-11-29

- Fixed `clk fix` inserting item category prefix after a code span, and emoji item
  categories not being detected when followed by a code span or punctuation.
- Fixed `clk fix` removing or moving content of release and change category headings.
  Correct headings are no longer rewritten, and headings that can't be rewritten without
  losing content are left as they are. Headings with formatting around version or category
  names are now reported instead of being silently rewritten.
- Fixed `clk fix` printing nothing when reading an already formatted changelog from stdin.
- Fixed `clk bump` placing new sections above the changelog title when there was no
  unreleased section.
- Fixed `clk bump` crashing on pre-releases without a number (like `1.0.0-rc`).
- Fixed `clk bump` crashing on tags with less than three version components (like `v2.0`).
- Fixed `clk bump post` crashing instead of refusing to create a post-release for a
  pre-release.
- `clk bump` now ignores tags that don't follow the version format, such as floating `v1`
  tags.
- Issues disabled with `severity: none` no longer reappear with `--strict`.
- Fixed color markup in machine-readable diagnostics.
- `--cfg-*` command line flags now override values from config files.
- Fixed a crash when running outside of a git repository with `check_repo_tags` enabled.
- `clk fix` now exits with code 3 when errors remain after fixing, same as `clk check`.
- Fixed false warnings for list items that wrap onto the next line.
- Fixed wrong order of values in the message about duplicate change categories.
- Incorrect release links are now reported as `IncorrectReleaseLink` instead of
  `MissingReleaseLink`.
- Fixed `clk check-tag` rejecting all tags when `version_format` is `none`.
- Fixed a byte-order mark at the start of the changelog causing a second title.
- Fixed a comma after release version being parsed as part of the version.
- Fixed shell injection through GitHub Action inputs. Config and changelog paths with
  spaces now work.
- Fixed `clk bump` removing comments and anchors from the unreleased heading.
- Stopped publishing pre-compiled binaries with releases.
- Added support for Python 3.15.

## [1.0.1] - 2026-05-12

- Bumped dependencies.
- Hardened build and publishing process to lower risk of supply-chain attacks.

## [1.0.0] - 2026-03-11

Initial release 🎉

## [0.0.1] - 2026-03-11

Initial beta release 🎉

[0.0.1]: https://github.com/taminomara/cl-keeper/releases/tag/v0.0.1
[1.0.0]: https://github.com/taminomara/cl-keeper/compare/v0.0.1...v1.0.0
[1.0.1]: https://github.com/taminomara/cl-keeper/compare/v1.0.0...v1.0.1
[1.1.0]: https://github.com/taminomara/cl-keeper/compare/v1.0.1...v1.1.0
[unreleased]: https://github.com/taminomara/cl-keeper/compare/v1.1.0...HEAD
