---
name: cn-landing-rules
description: 中文网页的补充规则，配合 design-taste-frontend（taste-skill）使用：中文字体与排版、界面状态配色，以及 taste-skill 做中文页面时的已知坑和修法。凡是做、改或评审中文（zh-CN）落地页、官网、产品页或任何中文网页时都要用，即使用户没提这个技能；用 taste-skill 做中文页面时尤其必须同时加载。
---

# cn-landing-rules：中文网页补充规则

这是 taste-skill（`design-taste-frontend`）的补充，不是替代。规则来自一次三版对比测试（只用 ui-ux-pro-max / 只用 taste-skill / taste-skill 加查询参考），只留下被证明有用的部分。

**优先级**：版式、配色、动效、页面结构以 taste-skill 为准，它的随机分配（deal）结果照用，不按个人喜好改。本文件和 taste-skill 冲突时以 taste-skill 为准。

## 1. 中文排版

taste-skill 分配的字体（Funnel、DM Sans 之类）没有中文字形，中文会落到系统字体，各平台显示不一。

- **字体**：在分配的拉丁字体后面加思源黑体（Noto Sans SC），拉丁字体保留在前面，数字和英文仍用它。在 `<link>` 里加载 `family=Noto+Sans+SC:wght@400;500;700`，再加一段覆盖，不改 taste-skill 打印出来的 `:root` 原块：

  ```css
  :root {
    --font-display: "<分配的标题字体>", "Noto Sans SC", system-ui, sans-serif;
    --font-text: "<分配的正文字体>", "Noto Sans SC", system-ui, sans-serif;
    --display-tracking: -0.01em;     /* 拉丁的 -0.03em 会让汉字挤在一起 */
    --display-tracking-xl: -0.015em;
  }
  body, .card > p, .faq :is(.faq__item, details) p { line-height: 1.7; }
  ```

- **正文行高** 1.6–1.75，正文行长不超过约 35 个汉字（`60ch` 左右）。
- **标题换行**：中文没有空格，标题会在词中间断开（"小团队的报销和发票 / 软件"）。把标题拆成词组，用 `display: inline-block` 的 span 包起来，只在词组之间换行，两行字数尽量接近：

  ```html
  <h1><span class="h1-ph">小团队的报销</span><span class="h1-ph">和发票软件</span></h1>
  ```

  居中标题不要用 `<br>` 断成一短一长的两行，taste-skill 的 `stagger` 检查会判失败。
- 繁体页面用 Noto Sans TC，日文用 Noto Sans JP，规则同上。

## 2. 界面里的状态配色

在产品界面示意内部（不是页面本身的强调色）：

- 通过、已完成：绿色
- 重复、异常、被拦下：红色，例如 `#d4675f`，标记底色用 `color-mix(in oklab, #d4675f 28%, transparent)`
- 待处理：保持中性

这些只用在 UI 片段内，写成页面 CSS 并限定在对应区块里（如 `#check .ui-doc__dot`），不改 taste-skill 的套件文件。

## 3. taste-skill 做中文页面的已知坑

| 现象 | 原因 | 修法 |
|---|---|---|
| 居中首屏（hero-centred）的产品窗口完全没样式，文字散在背景上 | 它依赖 `assets/layout/demo.css` 和 `hero-centred.html` 里的内联样式，说明没提，检查也查不出 | 加载 `assets/layout/demo.css`，并把 `hero-centred.html` 里 `.d-win--dark`、`.inbox`、`.convo`、`.acts` 等内联规则复制到页面 CSS |
| 手机上卡片网格和下一段文字重叠（`collide`） | 在卡片网格上加了 `.fill`，它在手机上让网格不占高度 | `.fill` 只给图框或照片用（split 的图框用 `frame--fill`），不要加在卡片网格上 |
| 手机上一段只比一屏高一点，下一段的标题露出来（`neighbour`） | 段高要正好 1 或 2 屏 | 内容在 1–2 屏之间就设 `style="--hm: 2"`；只差几十像素时，加高这一段的面板 `--p-h` |
| 加了 `frame--lit` 后，框里界面的文字几乎看不见 | `frame--lit` 把框内的 `--ink` 等颜色换成亮底上的深色，界面片段跟着变深 | 在框里的 `.stage` 上把 `--bg --surface --ink --muted --line` 设回页面的 `--p-*` 值 |
| 首屏标题的换行检查（`hero-lines`）误报 | 检查按拉丁字符宽度把标题填到约 35 个字符 | 实际中文标题两行以内时，写进 `.taste-skill/waivers.json`，说明原因 |
| 文案检查对中文基本无效 | `copy-lint` 按空格数词，整页中文被算成一两百个"词" | 自己通读文案：句子平实、按钮是动词加宾语、没有广告腔 |
| 图标库里没有企业微信、飞书、金蝶、用友等国内产品 | 图标库只收录海外产品 | 不画仿冒 logo，用文字写出名字 |
| 同一条命令里跑两次 `gate.mjs` 会吃掉两轮 | 每次页面有变化的运行都算一轮，一共 3 轮 | 每轮只跑一次，改完再跑 |
| 豁免写了但仍然 FAIL，提示 "waiver ignored" | `target` 匹配到多个问题，或一个都没匹配上 | 用该问题独有的文字作 `target`，例如一段界面文字 |

## 4. 交付前自己看

taste-skill 的检查通过，不等于页面没问题。测试里两次严重问题（首屏窗口没样式、框内文字看不见）它都没发现。

1. 用 `shoot.mjs` 截 1440 整页和 390 手机，**亲眼看每一屏**。
2. 中文字形是否统一（没有系统字体混排），标题有没有在词中间断开。
3. 每个界面示意里的文字是否看得清。
4. 报告里写明：闸门结果、豁免及原因、你看截图后另外修了什么。
