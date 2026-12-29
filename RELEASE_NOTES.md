# Next release

## Compatibility

Core now exports `sqrt`. A module that declares `sqrt` at its top level
or uses it as an import alias rejects with `name.duplicate` (UNIT-12).
Rename the declaration or import alias to use that module with this release.
