# Desktop model parity release gate

The old SR contract is the baseline: the user can refresh the actual usable
model catalog, select a model for each ticket, confirm the selected model and
destination, and view the returned work in the original ticket. Existing
Codex choices, history, and approvals must remain intact. agy staying disabled
is an explicit user decision.

The current public desktop MCP Apps API can open a conversation but does not
document setting the model for that conversation. Do not disguise inherited
models as SR selections. On an exact-model request, an MCP App sends only an
opaque ticket marker; the workspace-local PreInvocation hook checks the actual
modelName, conversation and dedicated project before adding the order body.
Any missing proof, wrong project or model leaves the body undisclosed and must
be a visible rejection, never an automatic retry or switch to agy.

Before releasing a new build:
1. Verify actual desktop catalog refresh, including one unavailable option.
2. In two real desktop sessions, select distinct supported models through SR
   and verify the host's actual model, not the model's self-report.
3. Try a wrong model and a different project; verify neither receives the order
   body and no result is accepted. Check replay and stale approval.
4. Reopen the original native SR shortcut on an isolated clone first, confirm
   ordinary Codex/SR paths still work, then preserve or back up the original
   store before switching. Synthetic tests never replay a live ticket.

Workflow preference: after a user authorizes an engineering improvement,
continue through implementation and verification without waiting for repeated
"continue" messages. Only pause for a real blocker or specific authorization.
Inventory existing functionality and regression-test it instead of silently
removing it during a replacement. State exactly which entry point was verified.

## Foreground acceptance, 2026-12-14
Two isolated SR approvals selected exact models. The supervised foreground
driver chose the matching native model and checked the test conversation
before sending a marker. Both Hydrogen Medium and Neon Medium returned
authenticated OK receipts to the isolated SR database. The desktop hook
verified the actual model. The prior model was restored and the temporary
plugin and synthetic queue were removed.

The foreground option in qa/desktop_private_acceptance.py is an isolated
test harness, not an automatic driver in the installed SR. Full native
catalog refresh and packaged production dispatch were not tested.
