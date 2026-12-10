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
- `?model=simple` 或精模加载失败时，使用 HD2 重建的程序化塔楼。
- v1.67 的 `cityFabric`、远山系统与街道家具通过桥接字段 `preserveBaseWorld: true` 保留，避免 HD2 重复覆盖。
- HD2 负责程序化 PBR 材质、云层天空、树冠、地面、水面、后期参数与夜间自发光循环。
- 调试状态：`window.__READY`、`window.__HD2_READY`、`window.__HD2`、`window.__BRIDGE`。

## 目录结构

```text
.
├── index.html                 # 场景、交互、UI、编辑器与启动入口
├── hd2.js                     # v2.0 HD2 渲染层
├── campus_v150.glb            # 默认 Blender 精模（内嵌贴图）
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

## 包体积策略

清理前压缩包内容约 **84.8 MiB**；移除预览图、重复 GLB、测试产物、日志和缓存后，当前工作区约 **35.5 MiB**。

- 运行包只保留根目录的 `campus_v150.glb`。
- `blender_tools/output/*.glb` 是重建产物，不纳入版本控制；重建后复制到根目录。
- `preview/`、`blender_tools/preview/`、`_test/`、日志、缓存和临时 GLB 均由 `.gitignore` 排除。
- `textures/` 与 `textures_pbr/` 保留为 Blender 构建输入，避免重建时依赖额外下载。
