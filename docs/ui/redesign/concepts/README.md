# DvrMangerTool UI 重设计概念稿

这一组稿子只用于确定视觉方向，**不涉及程序代码改动**。示例设备、时间、录像和视频画面均为演示数据，不代表真实产品功能范围；最终页面结构仍以实际功能为准。

> **可交互版本已就绪**：方向 D「液态玻璃」已做成带动态效果的 HTML 原型，可以直接开合弹窗、切分格、勾选录像、播放、拖动时间轴和模拟导出。**交互原型默认使用「星夜玻璃 / Nocturne Glass」主题（星点、月银色强调与暗夜示例画面），右上角可切换回下面的亮色 D 方向。** 直接打开 [`../liquid-glass-demo.html`](../liquid-glass-demo.html) 即可体验；使用说明见 [`../interactive/README.md`](../interactive/README.md)。

## 先看哪张

- 总览对比：[`png/overview.png`](png/overview.png)
- 每套方向各有三张 1440×900 效果图：`live`（实时预览）、`query`（回放查询）、`player`（播放器）。

| 方向 | 气质 | 实时预览 | 回放查询 | 播放器 |
|---|---|---|---|---|
| A 石墨蓝 · 专业控制台 | 中性石墨、低饱和蓝、细边框、紧凑密度；最接近现有工具的克制气质 | [A-live](png/concept-a-live.png) | [A-query](png/concept-a-query.png) | [A-player](png/concept-a-player.png) |
| B 深空青 · 沉浸视频 | 深蓝黑底、青绿强调、胶囊导航、更大圆角；品牌感更强 | [B-live](png/concept-b-live.png) | [B-query](png/concept-b-query.png) | [B-player](png/concept-b-player.png) |
| C 日间灰 · 明亮办公 | 浅灰白主界面配深色视频墙；适合明亮办公环境，习惯变化最大 | [C-live](png/concept-c-live.png) | [C-query](png/concept-c-query.png) | [C-player](png/concept-c-player.png) |
| D 液态玻璃 · Liquid Glass | 半透明磨砂、流动光晕、高光描边、悬浮胶囊控件；亮色 Apple 液态玻璃方向 | [D-live](png/concept-d-live.png) | [D-query](png/concept-d-query.png) | [D-player](png/concept-d-player.png) |

## 四套稿共同表达的改动

- 顶部固定三个一级页签（实时预览 / 在线回放 / 本地回放），取代藏在按钮里的下拉导航。
- 实时预览页改成“可折叠设备栏 + 视频舞台”，去掉底部与回放区重复的录像查询、设备信息、本地文件三块 Tab。
- 回放区使用独立的工作区栏，明确显示“选择录像 → 播放定位 → 导出任务”。
- 播放器页面：视频舞台 + 底部播放控制；地图与通道收进右侧面板，传感器与 IO 作为可折叠条。
- 统一线性图标、按钮、标签、状态点、时间轴、日历、空状态和焦点样式。

## 初步建议

- 想稳妥、低风险地替换现有界面：先看 **A 石墨蓝**。
- 想让界面有明显的焕新感，同时保持深色长时间盯屏：先看 **B 深空青**。
- 主要在明亮办公室使用，愿意接受整体明暗关系的变化：先看 **C 日间灰**。
- 想要苹果液态玻璃风格、让界面最跳出现有观感：先看 **D 液态玻璃**（亮色玻璃方向）。

四套方向可以组合，例如采用 A 的布局密度和 B 的青绿强调色，或采用 C/D 的浅色外壳配 A 的控制台式播放器。请以选定方向后的进一步细化稿为准。

## 文件说明

- `png/`：全部交付图片；总览为 2400×620，其余均为 1440×900。
- `concept-a.html` / `concept-b.html` / `concept-c.html` / `concept-d.html`：自包含样稿源，可用浏览器打开；地址后加 `?view=live`、`?view=query`、`?view=player` 查看对应页面。
- `overview.html`：总览页合成源。
- `src/`：生成样稿用的图标、示意画面、样式和构建脚本，仅作设计资料保留，不接入项目运行。
