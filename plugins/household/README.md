# household — an example site plugin

Household automation for one specific family: chore tracking with per-child
schedules (`pds-chores-mcp`), a shared consumables inventory + shopping list
(`pds-inventory-mcp`), a kitchen-camera checker (`pds-kitchen-mcp`), and the
nudge timers that drive an assistant bot through the day.

**This is not part of the core framework.** It ships as an example of how a
site-specific plugin looks: MCP servers a bot mounts via its `.mcp.json`,
plus systemd units that nudge bots on a schedule. The people, chores, and
mealtimes inside are one household's — yours will differ. Copy the shape,
replace the contents.

Install (optional): symlink the `libexec/` tools into your `PDS_PREFIX/libexec`
and `systemctl enable` the units you want, after editing names/schedules.
