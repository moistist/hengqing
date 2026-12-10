# 澳琴大学城三维沙盘 · v1.67 + HD2

以 **v1.67** 为运行时底座，接入 **v2.0 的 HD2 渲染层**。保留 v1.67 的 Blender 精模、城市肌理、道路断面、天沐河、标注、编辑器和故事模式，同时增强程序化材质、天空、树冠、水面、后期与夜景灯光。

项目是纯前端 Three.js r169 应用，无后端、无构建步骤。`vendor/` 已包含全部运行依赖，默认精模已内嵌为单文件 GLB。

## 启动

```bash
python3 -m http.server 8000
```

浏览器打开 <http://localhost:8000/>。

请通过 HTTP/HTTPS 访问，不要直接双击 `index.html` 使用 `file://`；ES Modules、GLB 和本地模块加载会被浏览器安全策略阻止。浏览器需支持 WebGL2。

## 常用 URL 参数

| 参数 | 作用 |
|---|---|
| `?view=campus` | 跳过「横琴·故事」开场，直接进入沙盘 |
| `?nostory=1` | 与 `view=campus` 相同 |
| `?model=simple` | 强制使用程序化体量；塔楼由 HD2 重建 |
| `?model=reconstructed` | 优先使用实拍重建模型；缺失或加载失败时回退精模 |
| `?pause=1` | 暂停自动渲染，配合 `window.__renderOnce()` 做稳定截图与 QA |
| `?cam=aerial` | 指定初始机位 |
| `?edit=1` | 启动后直接进入编辑模式 |
| `?seed=20240601` | 指定程序化场景随机种子 |
| `?qa=1` | 将阴影贴图降至 1024，用于无 GPU 环境核对 |
| `?qr=<encoded-url>` | 指定海报分享二维码目标 |

可用机位：`bird`、`model`、`west`、`low`、`south`、`river`、`top`、`photo`、`aerial`、`block`。

示例：

```text
http://localhost:8000/?view=campus&cam=aerial
http://localhost:8000/?view=campus&model=simple&cam=bird
```

## HD2 集成方式

- `hd2.js` 从 v2.0 移植，在首帧编译前通过 `initHD2(window.__BRIDGE)` 初始化。
- 默认模式仍加载 `campus_v150.glb`，保留 Blender 导出的 17 栋建筑与嵌入式 PBR 材质。
- 左下角「模型」按钮可在 **Blender 精模 / 简约体量 / 实拍重建** 三模式间切换。
- `?model=simple` 或精模加载失败时，使用 HD2 重建的程序化塔楼。
- 实拍重建模式切换为独立展台，隐藏数字校园环境与图例，并自动框选重建模型；暂时关闭单栋标注、编辑、逐层展开和室内漫游。
- 重建模型缺失时自动保留当前可用模式，不影响网站访问。
- v1.67 的 `cityFabric`、远山系统与街道家具通过桥接字段 `preserveBaseWorld: true` 保留，避免 HD2 重复覆盖。
- HD2 负责程序化 PBR 材质、云层天空、树冠、地面、水面、后期参数与夜间自发光循环。
- 调试状态：`window.__READY`、`window.__HD2_READY`、`window.__HD2`、`window.__BRIDGE`。

## 目录结构

```text
.
├── index.html                 # 场景、交互、UI、编辑器与启动入口
├── hd2.js                     # v2.0 HD2 渲染层
├── campus_v150.glb            # 默认 Blender 精模（内嵌贴图）
├── campus_reconstructed.glb   # 实拍重建模型（生成后）
├── reconstruction_report.json # 重建指标、对齐与校验报告（生成后）
├── campus_preview.png         # 重建模型预览图（生成后）
├── validation.json            # 最终 GLB 结构与网格校验报告
├── reconstruction/            # 视频抽帧、COLMAP、网格化与导出脚本
├── reconstruction_work/       # 已提交的重建阶段检查点（GLB/模型使用 Git LFS）
├── source_videos/             # 原始实拍视频（大文件使用 Git LFS）
├── vendor/                    # Three.js r169 与本地 addons
├── game/                      # 角色、生活、故事、降雨与启动模块
├── blender_tools/             # Blender 建模、贴图生成与测试脚本
│   ├── build_campus.py
│   ├── campus_builders.py
│   ├── bpylib.py
│   ├── gen_textures.py
│   ├── gen_textures_pbr.py
│   ├── textures/              # 幕墙等构建贴图
│   ├── textures_pbr/          # PBR 构建贴图
│   ├── output/build_report.json
│   ├── smoke_test.py
│   ├── pipeline_test.py
│   └── negative_test.py
└── v1.67-周边城市肌理与街道断面说明.md
```

## 重新生成 Blender 精模

运行网站不需要 Blender。只有修改建模或材质时才需要重建。

依赖：Blender 4.x；如需重新生成贴图，安装 Python 包 `numpy`、`Pillow`。

```bash
# 可选：重新生成贴图
python3 blender_tools/gen_textures.py
python3 blender_tools/gen_textures_pbr.py

# 建模、自检并导出 GLB
blender --background --factory-startup --python blender_tools/build_campus.py

# 将构建产物复制为网站运行时使用的唯一 GLB
cp blender_tools/output/hengqin_campus_v150.glb campus_v150.glb
```

构建报告位于 `blender_tools/output/build_report.json`。当前精模包含 17 栋建筑、134 个网格、30 个材质与 52 张内嵌图像。

可选 Blender 测试：

```bash
blender --background --factory-startup --python blender_tools/smoke_test.py
blender --background --factory-startup --python blender_tools/pipeline_test.py
blender --background --factory-startup --python blender_tools/negative_test.py
```

原始视频保存在 `source_videos/`，其中超过 GitHub 普通文件大小限制的视频通过 **Git LFS** 跟踪。克隆仓库后如有需要可执行：

```bash
git lfs install
git lfs pull
```

## 重新生成实拍重建模型

重建脚本位于 `reconstruction/`，默认将两段视频的抽帧合并为一个联合 COLMAP 工程，执行跨视频 exhaustive matching、一次稀疏重建、一次 Poisson 网格化、坐标转正、接地与参考尺度对齐、语义校验和 CPU 四视图预览。`--mesh-source dense` 可启用 Depth Anything V2 相对深度与稀疏几何引导的稠密回退流程。依赖版本见 `reconstruction/requirements.txt`。

```bash
python3 -m pip install -r reconstruction/requirements.txt
python3 reconstruction/run_pipeline.py --work-root /workspace/reconstruction_work --threads 2
# 结构和视觉检查通过后，原子替换正式模型与报告
python3 reconstruction/run_pipeline.py --work-root /workspace/reconstruction_work --threads 2 --publish
```

正式输出：

- `campus_reconstructed.glb`：网站「实拍重建」模式加载的模型
- `reconstruction_report.json`：联合 SfM、跨源匹配、网格、对齐、SHA256 与校验信息
- `campus_preview.png`：1280×800 的确定性 CPU 等轴预览图
- `validation.json`：GLB 结构、主连通组件、悬浮碎块、退化面、接地与参考尺度校验

`reconstruction_work/joint/` 保存联合抽帧清单、稀疏模型、COLMAP 数据库、网格、对齐报告和四视图预览；关键二进制文件由 Git LFS 跟踪，抽帧图片、点云和日志可重新生成。候选模型默认只写入 `reconstruction_work/joint/final/`，必须显式加 `--publish` 才会替换网站正式文件。每个阶段完成后应提交并推送检查点，避免容器失效导致重复计算。重建仅提供相对尺度，未做物理标定；稀疏 Poisson 表面仍可能保留噪声、孔洞和细节损失。

## 包体积策略

网站运行包只需 `index.html`、`hd2.js`、`vendor/`、`game/` 与所需 GLB。`source_videos/` 和 `reconstruction/` 是重建开发资产，不属于网站部署依赖。

- 默认运行包只保留根目录的 `campus_v150.glb`。
- `campus_reconstructed.glb` 为可选实拍模型；缺失时网站自动回退。
- `reconstruction_work/` 是重建开发检查点，不属于网站部署依赖；其中 GLB 和 COLMAP 二进制模型由 Git LFS 管理。
- 原始视频保存在 `source_videos/`，超过 GitHub 普通文件限制的文件由 Git LFS 管理。
- `blender_tools/output/*.glb` 是重建产物，不纳入版本控制；重建后复制到根目录。
- `preview/`、`blender_tools/preview/`、`_test/`、日志、缓存和临时 GLB 均由 `.gitignore` 排除。
- `textures/` 与 `textures_pbr/` 保留为 Blender 构建输入，避免重建时依赖额外下载。
