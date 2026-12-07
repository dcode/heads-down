# Keep bridge dependencies lean and pure Python

The Bridge may run on hosts where installing native binaries or compiled extensions is restricted,
so its runtime dependencies stay minimal: prefer the standard library, and choose a pure-Python
package over one with compiled extensions when both exist. Tooling that isn't needed at runtime,
such as ESPHome for the display simulator, runs through `uvx` in its own environment
(`python -m heads_down.sim`) and is never a project dependency.

## Consequences

- Reading frontmatter from daily notes and Meeting notes needs a YAML parser, which the standard
  library lacks. The one accepted exception is `ruamel.yaml`, which the vault tooling that writes
  these notes already uses.
