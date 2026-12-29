# Stage Relay Desktop Probe

只验证官方 MCP Apps 的桌面新会话能力与独立回执。没有读取 SR 或用户工单的代码；不会修改项目或建立远程通道。先在空白测试项目开启插件侧栏，然后点击一次合成测试。桌面验收通过后，才实现 SR 的同意、一次领取和交付回写。严禁把正式工单送到当前开放的工程会话。

## Stage Relay synthetic receipt fixture

Development only. The plugin's stdio server can use an explicitly configured
`SR_DESKTOP_SMOKE_DIR` environment variable containing an absolute path to a
fresh, user-private local directory. With it set, the existing test button only
claims the one synthetic request written by `python -m relay.desktop_smoke
<directory>`. Run the command before pressing the button in the **empty test
project**. The command waits for the single matching OK receipt and then exits.
Use a fresh directory for each run. An absent, expired, or already claimed
request is not resent. This fixture does not establish workspace identity and
must not carry production orders. When the variable is unset, the previous
in-memory probe behavior is unchanged.

The automated test drives the actual Node stdio server, but simulates the
desktop model callback. That is not an Antigravity UI or production SR test.
