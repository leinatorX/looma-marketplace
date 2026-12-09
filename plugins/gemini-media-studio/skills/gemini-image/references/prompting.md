# Nano Banana 3 提示词写法

## 通用原则

- 默认用**简体中文**。技术名词、品牌名、模型名、以及画面里必须出现的英文原文保留英文。
- 先说**主体与动作**，再说**环境与光线**，最后说**风格与画质**。模型对顺序不敏感，
  但结构化的描述比关键词堆砌稳定得多。
- 需要画面出现文字时（海报、信息图、菜单、包装），把文案**原文**写进提示词，
  模型渲染文字的能力很强，模糊描述反而会出错字。
- 图生图时明确"参考图用来做什么"：参考构图、参考配色、参考人物长相、还是只当运动指引。
  示例："turn this into realistic footage, using the drawing only as a guide for movement,
  do not show the drawing in the final video"（这是视频侧的同类技巧，图像同理）。

## 透明背景（`--background transparent`）

这是最容易写坏的场景，提示词冲突会直接毁掉边缘质量。

- **不要**写 "checkerboard"。模型会把灰白格子真的画进 RGB 像素里。
- **不要**写 "white background"、"black background"、"solid background"。混合指令会让
  轮廓出现白边或黑边，浅色主体尤其明显。
- 只描述主体本身，或写 "isolated on a transparent background" 并同时设置
  `--background transparent`。
- 玻璃、烟雾、柔光这类半透明材质，要**同时写清材质与 Alpha 行为**，例如
  "a crystal goblet, semi-transparent in the alpha channel"。Alpha 通道存的是覆盖度
  而不是折射，合成时需要匹配光照。
- 做精灵图或算紧致包围盒时，把 `alpha < 16` 视为空像素。空区域里会残留 1 到 5 的
  微量 alpha。
- 检查透明图时看 alpha 的最小值与最大值，不要只看 PNG 是不是 RGBA 模式，
  全 255 的不透明 PNG 也可能是 RGBA。

## 图层分解

- **显式点名每一层**，不要只说 "split into layers"。例如：
  "Decompose this image into 3 separate full-canvas registered layers:
  (1) the clean, fully inpainted tabletop and backdrop with the mug removed,
  (2) the ceramic coffee mug isolated on a transparent background,
  (3) the foreground eucalyptus sprig isolated on a transparent background."
- **要求保持原始像素坐标与缩放**，明确写 "keeping every element at its EXACT original
  pixel coordinates and scale (do not re-center, enlarge, or crop any layer)"。
- **传入图片的宽高比要和源图一致**，否则层会漂移。
- 密集排版用 `--thinking high`，简单 3 层场景用 `medium` + `2K` 就够。
- 文字要可编辑时，让模型把文字排除在前景层之外，文字层改用 HTML 或矢量渲染。
- 注意第 0 层是**重新生成**的补全背景，未被遮挡区域可能有位移。必须像素级保留时，
  保留原图，只在前景层膨胀掩膜范围内混合第 0 层。

## 物体分割

- 明确写出目标对象，并说明要"原地保留"还是"居中留白"：
  - 原地：`Keep the object at its original canvas position, scale, lighting, and edge detail.`
  - 居中：`Center the isolated object on the canvas with even transparent margins.`
- 一次切多个物体就写清顺序："returning one image per object in order: (1) ... (2) ... (3) ..."。
- 相似物体密集的场景（如一排瓶子），纯文字描述容易选错。用两张图：干净原图 +
  画了红框的标注副本，然后要求 "extract the marked object from Image 1 without the markup"。

## 改图

- 说清**改什么**与**保持什么**。示例：
  "Turn the brass into weathered verdigris copper. Keep the original silhouette and
  transparency intact."
- 涉及 Alpha 的编辑要显式带 `--background transparent`，否则模型可能把背景填实。
- 换背景用 `--background opaque`，并说明保留主体的位置与比例。

## 分辨率与成本

默认不指定 `image_size`，让模型跟随参考图。需要明确档位时：

- 日常交付 1K 或 2K，4K 与 8K 只在确实需要大尺寸时用。
- 8K 单图 $0.3402，是 1K 的十倍。**先出 2K 再用 `--task upscale` 放到 8K** 比一步到位更划算。
- 复杂构图可以先用 `--thinking minimal` 快速试稿，定稿再 `high` 重出。

## 宽高比选择

| 用途 | 宽高比 |
| --- | --- |
| 头像、图标、商品主图 | 1:1 |
| 公众号封面、视频封面 | 16:9 |
| 手机壁纸、短视频封面 | 9:16 |
| 信息图、竖版海报 | 4:5 |
| 电影感宽银幕 | 21:9 |
| 竖版长图海报 | 2:3 |
| 手机竖屏全屏 | 1:4 到 1:8 |

超长宽比（1:4、1:8）适合装饰条幅与手机状态栏素材，不适合主体复杂的画面。
