# ego-browser 调用要点

SKILL.md 第 1 步选中 ego-browser 时读取本文件。具体接口以 `ego-browser skill` 打印的说明为准；它和本文件不一致时，以它为准，并在报告里写明。

## 它是什么

- **ego lite**：Citrolabs 出的免费浏览器 App，基于 Chromium，有 macOS 和 Windows 版。
- **ego-browser**：ego lite 自带的命令行工具和同名 Skill。Agent 写一段 JavaScript 交给 `ego-browser nodejs` 运行，在 ego lite 里给 Agent 单独开的空间（Space）中打开网页、读取、点击、输入。
- 用户的标签页留在自己的空间，Agent 的操作不碰它们，也不移动鼠标。

## 开工前检查

1. 运行 `ego-browser skill`，按输出的说明写脚本。输出末尾没有 `[ego-browser:skill] end of guide` 这一行，说明被截断了，存成文件分段读。
2. 找不到命令：ego lite 没装，或首次启动的引导没走完（引导结束才会注册命令）。没装就按 [setup.md](setup.md) 推荐安装。
3. 报 `Unknown command: skill`：ego lite 版本太旧，经用户同意后运行 `ego-browser upgrade`。
4. 输出里出现 `[ego-browser:notice]`：做完当前任务后告诉用户有更新，同意后再升级。

## 选对个人资料（最容易踩的坑）

首次启动导入其他浏览器的数据时，每个选中的浏览器会单独导入成一个个人资料。新建空间默认用的那个个人资料，**不一定是用户平时用的浏览器**，在默认个人资料里打开网站会显示没登录。

做需要登录的任务前：

```bash
ego-browser nodejs -e 'console.log(JSON.stringify(await profiles(), null, 1))'
```

按名字选出用户平时用的浏览器那一份（例如用户用 Dia，就选名字里带「Dia」的），新建空间时传进去：

```js
const task = await taskSpace("任务名", { profileId: "Profile 2" });
```

`ego-browser skill` 的说明里写着「用户没明确要求某个个人资料时不要查、不要选」。用户说出自己平时用哪个浏览器、或者任务需要用户的登录状态，就算明确要求了对应的个人资料，按本节查和选，不受开头「以它为准」那句的约束。用户什么都没说、任务也不需要登录时，按它的说明用默认个人资料。

`profileId` 只在新建空间时生效。已经在错误的个人资料里开了空间，就先 `finish` 关掉，再按正确的个人资料新建。

## 基本流程

```bash
ego-browser nodejs <<'EOF'
const task = await taskSpace("读取后台首页", { profileId: "Profile 2" });
const page = task.page("p1");
await page.goto("https://example.com/");
console.log({ taskSpaceId: task.spaceId, title: await page.title(), url: await page.url() });
console.log(await page.snapshot());
EOF
```

- 每次调用都是新的 Node.js 进程，JavaScript 变量不保留；空间和页面标签（`p1`、`p2`）保留。把打印出来的 `taskSpaceId` 记下来，后续用 `taskSpace(编号)` 接着用。
- 读页面优先用 `snapshot()`，再用里面的 `@编号` 或 `loc=role:...` 点击、输入；画布、表格这类页面才用截图加坐标。
- 页面加载慢时 `goto` 会超时报错，但报错里写了已经跳到的网址。不要换新空间重来，在同一个页面上接着读。
- 一件事做完，在单独的最后一段脚本里关掉空间：`await (await taskSpace(编号)).finish({ keep: [] })`。用户要在浏览器里继续看结果时，才保留对应页面。`finish` 返回后，`listTaskSpaces()` 可能还会短暂列出这个空间，过几秒再查一次，确认已经消失，再报告「已关闭」。

## 交给用户的情况

遇到登录、验证码、两步验证或其他要用户本人做的步骤：调用 `await task.handOff()`，结束这一轮，告诉用户在 ego lite 里做什么。用户说做完后，用 `takeOverTaskSpace(编号)` 接着用同一个空间。不猜密码，不绕过。

## 安全边界

- ego-browser 不允许脚本直接读取 cookie（调用会报「Reading cookies is not allowed」），不要尝试绕过。
- 清 cookie、缓存、存储前，先读 ego-browser Skill 里的 `references/clearing-state.md`，有些清理会影响整个浏览器的个人资料。
- 用的是用户的真实账号：社交平台上点击、输入、发送前，按 SKILL.md 第 6 步提醒封号风险。
- 导入的个人资料包含用户在原浏览器里登录过的所有网站。用户担心范围太大时，建议在 ego lite 里另建一个个人资料，只登录允许 Agent 用的账号。
